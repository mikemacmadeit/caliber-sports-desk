"""Payment state recovery with a deterministic fake provider; never calls Stripe."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import UTC, datetime, timedelta
import threading
from types import SimpleNamespace

import pytest
from sqlalchemy.orm import Session

from app import billing
from spe.accounts.auth import is_subscribed, register_user
from spe.db.base import utcnow
from spe.db.models import AccountUser, BillingCheckout, BillingCursor


class FakeStripe:
    def __init__(self):
        self.customers = {}
        self.checkouts = {}
        self.keys = {}
        self.subscriptions = {}
        self.creates = []
        self.lock = threading.Lock()
        self.lose_response = False
        self.Customer = SimpleNamespace(create=self.create_customer)
        self.Subscription = SimpleNamespace(list=lambda **_: {"data": list(self.subscriptions.values())},
                                            retrieve=lambda key: deepcopy(self.subscriptions[key]))
        self.checkout = SimpleNamespace(Session=SimpleNamespace(create=self.create_checkout,
            retrieve=lambda key: deepcopy(self.checkouts[key]), list=self.list_checkout, expire=self.expire))

    def create_customer(self, **params):
        with self.lock:
            return self.customers.setdefault(params["idempotency_key"], {"id": "cus_fixture"})

    def list_checkout(self, **params):
        return {"data": [deepcopy(row) for row in self.checkouts.values() if row["status"] == params["status"]]}

    def create_checkout(self, **params):
        with self.lock:
            self.creates.append(deepcopy(params))
            key = params.pop("idempotency_key")
            if key in self.keys:
                old_params, session_id = self.keys[key]
                assert params == old_params, "Idempotent retry changed payment parameters"
            else:
                session_id = f"cs_fixture_{len(self.checkouts) + 1}"
                self.checkouts[session_id] = {"id": session_id, "status": "open",
                    "client_reference_id": params["client_reference_id"], "customer": params["customer"],
                    "url": f"https://checkout.stripe.com/{session_id}"}
                self.keys[key] = (deepcopy(params), session_id)
            if self.lose_response:
                self.lose_response = False
                raise TimeoutError("Provider created checkout but response was lost")
            return deepcopy(self.checkouts[session_id])

    def expire(self, key):
        assert self.checkouts[key]["status"] == "open"
        self.checkouts[key]["status"] = "expired"
        return deepcopy(self.checkouts[key])


@pytest.fixture
def provider(monkeypatch):
    fake = FakeStripe()
    monkeypatch.setattr(billing, "_stripe", lambda: fake)
    monkeypatch.setattr(billing, "stripe_ready", lambda: True)
    return fake


def member(db):
    user = register_user(db, "fixture@example.test", "fixture-password")
    user.email_verified_at = utcnow()
    db.commit()
    return user


def sub(key, *, created=100, status="active"):
    return {"id": key, "created": created, "customer": "cus_fixture", "status": status,
            "current_period_end": 4102444800, "cancel_at_period_end": False}


def test_open_checkout_reused_across_clock_boundary_and_independent_sessions(db, provider, monkeypatch):
    user = member(db)
    first = billing.create_checkout(user)
    user_id = user.user_id
    db.commit()
    monkeypatch.setattr(billing, "utcnow", lambda: datetime.now(UTC) + timedelta(hours=2))
    with Session(db.get_bind()) as other:
        assert billing.create_checkout(other.get(AccountUser, user_id)) == first
        other.commit()
    assert len(provider.checkouts) == 1
    assert len(provider.creates) == 1
    assert provider.creates[0]["customer"] == "cus_fixture"


def test_lost_response_survives_rollback_and_reuses_original_price(db, provider, monkeypatch):
    user = member(db)
    user_id = user.user_id
    provider.lose_response = True
    with pytest.raises(billing.BillingError) as error:
        billing.create_checkout(user)
    assert error.value.status == 503
    db.rollback()
    assert db.get(BillingCheckout, user_id).session_id is None
    monkeypatch.setattr(billing.settings, "subscription_price_cents", 9876)
    with Session(db.get_bind()) as other:
        recovered = billing.create_checkout(other.get(AccountUser, user_id))
        other.commit()
    assert recovered == "https://checkout.stripe.com/cs_fixture_1"
    assert len(provider.checkouts) == 1
    assert provider.creates[0] == provider.creates[1]


def test_two_database_clients_share_one_payable_checkout(db, provider):
    user_id = member(db).user_id
    engine = db.get_bind()
    barrier = threading.Barrier(2)
    def request(_):
        with Session(engine) as client:
            user = client.get(AccountUser, user_id)
            barrier.wait(timeout=5)
            result = billing.create_checkout(user)
            client.commit()
            return result
    with ThreadPoolExecutor(max_workers=2) as pool:
        links = list(pool.map(request, range(2)))
    assert links[0] == links[1]
    assert len(provider.checkouts) == 1


def test_unknown_checkout_older_than_idempotency_retention_fails_closed(db, provider):
    user = member(db)
    provider.lose_response = True
    with pytest.raises(billing.BillingError):
        billing.create_checkout(user)
    db.rollback()
    pending = db.get(BillingCheckout, user.user_id)
    pending.created_at = utcnow() - timedelta(hours=25)
    db.commit()
    with pytest.raises(billing.BillingError) as error:
        billing.create_checkout(user)
    assert error.value.status == 409
    assert len(provider.creates) == 1


def test_only_confirmed_expiry_allows_another_checkout(db, provider):
    user = member(db)
    first = billing.create_checkout(user)
    db.commit()
    provider.checkouts["cs_fixture_1"]["status"] = "expired"
    second = billing.create_checkout(user)
    db.commit()
    assert second != first and len(provider.checkouts) == 2


def test_legacy_customer_email_checkout_is_adopted_and_revoked_before_deletion(db, provider):
    user = member(db)
    provider.checkouts["cs_legacy"] = {"id": "cs_legacy", "status": "open", "customer": None,
        "client_reference_id": user.user_id, "url": "https://checkout.stripe.com/cs_legacy"}
    assert billing.create_checkout(user).endswith("cs_legacy")
    db.commit()
    assert billing.create_checkout(user).endswith("cs_legacy")
    assert not provider.creates and not provider.customers
    billing.prepare_account_deletion(db, user)
    assert provider.checkouts["cs_legacy"]["status"] == "expired"


def test_deletion_also_revokes_untracked_legacy_customer_email_checkout(db, provider):
    user = member(db)
    provider.checkouts["cs_legacy"] = {"id": "cs_legacy", "status": "open", "customer": None,
        "client_reference_id": user.user_id, "url": "https://checkout.stripe.com/cs_legacy"}
    billing.prepare_account_deletion(db, user)
    assert provider.checkouts["cs_legacy"]["status"] == "expired"


def test_ended_subscription_can_be_replaced_after_previous_completed_checkout(db, provider):
    user = member(db)
    billing.create_checkout(user)
    db.commit()
    provider.checkouts["cs_fixture_1"].update(status="complete", subscription="sub_old")
    provider.subscriptions["sub_old"] = sub("sub_old", status="canceled")
    assert billing.create_checkout(user).endswith("cs_fixture_2")


def test_old_checkout_cannot_replace_current_paid_subscription(db, provider):
    user = member(db)
    provider.subscriptions.update(sub_old=sub("sub_old", status="canceled"), sub_new=sub("sub_new", created=200))
    billing.apply_subscription(user, provider.subscriptions["sub_new"])
    db.commit()
    provider.checkouts["cs_old"] = {"status": "complete", "client_reference_id": user.user_id,
                                    "customer": "cus_fixture", "subscription": "sub_old"}
    billing.confirm_checkout(db, user, "cs_old")
    assert user.subscription_id == "sub_new" and is_subscribed(user)


def test_new_verified_checkout_can_replace_ended_subscription(db, provider):
    user = member(db)
    provider.subscriptions.update(sub_old=sub("sub_old", status="canceled"), sub_new=sub("sub_new", created=200))
    billing.apply_subscription(user, provider.subscriptions["sub_old"])
    db.add(BillingCursor(user_id=user.user_id, event_created=300, terminal=True))
    db.commit()
    provider.checkouts["cs_new"] = {"status": "complete", "client_reference_id": user.user_id,
                                    "customer": "cus_fixture", "subscription": "sub_new"}
    billing.confirm_checkout(db, user, "cs_new")
    assert user.subscription_id == "sub_new" and is_subscribed(user)
    assert db.get(BillingCursor, user.user_id).terminal is False


def test_old_checkout_reconciles_current_plan_without_reviving_or_switching_it(db, provider):
    user = member(db)
    billing.apply_subscription(user, sub("sub_new", created=200))
    db.commit()
    provider.subscriptions.update(sub_old=sub("sub_old", status="canceled"),
                                  sub_new=sub("sub_new", created=200, status="canceled"))
    provider.checkouts["cs_old"] = {"status": "complete", "client_reference_id": user.user_id,
                                    "customer": "cus_fixture", "subscription": "sub_old"}
    billing.confirm_checkout(db, user, "cs_old")
    assert user.subscription_id == "sub_new" and not is_subscribed(user)


def test_replacement_checkout_event_can_follow_old_cancellation_in_same_second(db, provider):
    user = member(db)
    provider.subscriptions.update(sub_old=sub("sub_old", status="canceled"), sub_new=sub("sub_new", created=200))
    billing.apply_subscription(user, provider.subscriptions["sub_old"])
    db.add(BillingCursor(user_id=user.user_id, event_created=300, terminal=True))
    db.commit()
    billing.apply_stripe_event(db, {"id": "evt_replacement", "created": 300, "type": "checkout.session.completed",
        "data": {"object": {"client_reference_id": user.user_id, "customer": "cus_fixture", "subscription": "sub_new"}}})
    assert user.subscription_id == "sub_new" and is_subscribed(user)


def test_old_subscription_update_does_not_overwrite_new_confirmation(db, provider):
    user = member(db)
    billing.apply_subscription(user, sub("sub_new", created=200))
    db.commit()
    billing.apply_stripe_event(db, {"id": "evt_old", "created": 500, "type": "customer.subscription.updated",
        "data": {"object": {**sub("sub_old", status="past_due"), "metadata": {"user_id": user.user_id}}}})
    assert user.subscription_id == "sub_new" and is_subscribed(user)


def test_delayed_same_subscription_update_reconciles_latest_provider_status(db, provider):
    user = member(db)
    provider.subscriptions["sub_current"] = sub("sub_current", status="active")
    billing.apply_subscription(user, provider.subscriptions["sub_current"])
    db.commit()
    billing.apply_stripe_event(db, {"id": "evt_old_snapshot", "created": 500, "type": "customer.subscription.updated",
        "data": {"object": {**sub("sub_current", status="past_due"), "metadata": {"user_id": user.user_id}}}})
    assert is_subscribed(user)


def test_deletion_expires_open_checkout_but_unknown_creation_blocks_deletion(db, provider):
    user = member(db)
    provider.lose_response = True
    with pytest.raises(billing.BillingError):
        billing.create_checkout(user)
    db.rollback()
    with pytest.raises(billing.BillingError) as error:
        billing.prepare_account_deletion(db, user)
    assert error.value.status == 409
    billing.create_checkout(user)
    db.commit()
    billing.prepare_account_deletion(db, user)
    assert provider.checkouts["cs_fixture_1"]["status"] == "expired"


def test_billing_checkout_migration_preserves_accounts_and_is_repeatable(tmp_path):
    import importlib.util
    from pathlib import Path
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    import sqlalchemy as sa
    path = Path(__file__).parents[1] / "infra/alembic/versions/20261205_06_billing_checkout.py"
    spec = importlib.util.spec_from_file_location("checkout_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'billing.db'}")
    with engine.begin() as connection:
        connection.execute(sa.text("CREATE TABLE account_users (user_id VARCHAR(64) PRIMARY KEY, email TEXT)"))
        connection.execute(sa.text("INSERT INTO account_users VALUES ('existing', 'preserve@example.test')"))
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
            migration.upgrade()
        assert connection.execute(sa.text("SELECT email FROM account_users")).scalar_one() == "preserve@example.test"
        assert "billing_checkouts" in sa.inspect(connection).get_table_names()
    engine.dispose()
