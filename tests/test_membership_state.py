"""Membership pricing, cancellation and confirmation without external billing calls."""
from datetime import UTC, datetime, timedelta
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from app import billing
from spe.accounts.auth import is_subscribed, public_user, register_user


def subscription(**overrides):
    return {"id": "sub_member", "customer": "cus_member", "status": "active",
            "current_period_end": int((datetime.now(UTC) + timedelta(days=30)).timestamp()),
            "cancel_at_period_end": False, "cancel_at": None, **overrides}


def test_scheduled_cancellation_preserves_access_until_verified_end(db):
    user = register_user(db, "cancel@example.test", "membership-password")
    cancellation = datetime.now(UTC) + timedelta(days=10)
    billing.apply_subscription(user, subscription(cancel_at_period_end=True, cancel_at=int(cancellation.timestamp())))
    db.flush()
    exposed = public_user(user)
    assert exposed["subscribed"] is True
    assert exposed["cancel_at_period_end"] is True
    assert datetime.fromisoformat(exposed["access_expires_at"]) == datetime.fromtimestamp(int(cancellation.timestamp()), UTC)
    assert datetime.fromisoformat(exposed["current_period_end"]) > cancellation
    user.cancel_at = datetime.now(UTC) - timedelta(seconds=1)
    assert not is_subscribed(user)


def test_cancellation_removal_and_payment_failure_are_exposed_truthfully(db):
    user = register_user(db, "recover@example.test", "membership-password")
    billing.apply_subscription(user, subscription(cancel_at_period_end=True, cancel_at=4_102_444_800))
    billing.apply_subscription(user, subscription())
    assert public_user(user)["cancel_at_period_end"] is False
    assert public_user(user)["cancel_at"] is None
    billing.apply_subscription(user, subscription(status="past_due"))
    assert public_user(user)["subscribed"] is False
    assert public_user(user)["subscription_status"] == "past_due"
    assert public_user(user)["billing_available"] is True


def test_legacy_membership_does_not_invent_renewal_settings(db):
    user = register_user(db, "legacy@example.test", "membership-password")
    user.subscription_status = "active"
    user.current_period_end = datetime.now(UTC) + timedelta(days=1)
    assert public_user(user)["subscribed"] is True
    assert public_user(user)["cancel_at_period_end"] is None


def test_inline_checkout_and_public_price_share_configuration(monkeypatch):
    monkeypatch.setattr(billing.settings, "stripe_price_id", "")
    monkeypatch.setattr(billing.settings, "subscription_price_cents", 3425)
    assert billing.membership_price() == {"unit_amount": 3425, "currency": "usd", "interval": "month", "interval_count": 1}
    assert billing._line_item()["price_data"]["unit_amount"] == 3425


def test_configured_stripe_price_overrides_fallback_amount_and_interval(monkeypatch):
    monkeypatch.setattr(billing.settings, "stripe_price_id", "price_configured")
    monkeypatch.setattr(billing.settings, "subscription_price_cents", 1999)
    requested = []
    def retrieve(price_id):
        requested.append(price_id)
        return {"active": True, "unit_amount": 7500, "currency": "cad", "billing_scheme": "per_unit",
                "recurring": {"interval": "year", "interval_count": 2}}
    monkeypatch.setattr(billing, "_stripe", lambda: SimpleNamespace(Price=SimpleNamespace(retrieve=retrieve)))
    assert billing.membership_price() == {"unit_amount": 7500, "currency": "cad", "interval": "year", "interval_count": 2}
    assert requested == [billing._line_item()["price"]]


def test_price_lookup_failure_never_advertises_the_fallback_price(monkeypatch):
    monkeypatch.setattr(billing.settings, "stripe_price_id", "price_missing")
    def unavailable(_):
        raise RuntimeError("provider unavailable")
    monkeypatch.setattr(billing, "_stripe", lambda: SimpleNamespace(Price=SimpleNamespace(retrieve=unavailable)))
    with pytest.raises(billing.BillingError) as error:
        billing.membership_price()
    assert error.value.status == 503
    assert "19.99" not in error.value.message


@pytest.mark.parametrize("overrides", [{"unit_amount": None}, {"active": False}, {"billing_scheme": "tiered"},
    {"recurring": {"interval": "month", "usage_type": "metered"}}])
def test_variable_or_unavailable_prices_are_not_presented_as_fixed_membership_prices(monkeypatch, overrides):
    monkeypatch.setattr(billing.settings, "stripe_price_id", "price_variable")
    price = {"active": True, "unit_amount": 1999, "currency": "usd", "recurring": {"interval": "month"}, **overrides}
    monkeypatch.setattr(billing, "_stripe", lambda: SimpleNamespace(Price=SimpleNamespace(retrieve=lambda _: price)))
    with pytest.raises(billing.BillingError):
        billing.membership_price()


def test_confirmation_requires_completed_checkout_and_correct_owner(db, monkeypatch):
    user = register_user(db, "confirm@example.test", "membership-password")
    checkout = {"client_reference_id": user.user_id, "status": "open", "subscription": subscription()}
    monkeypatch.setattr(billing, "_stripe", lambda: SimpleNamespace(checkout=SimpleNamespace(Session=SimpleNamespace(retrieve=lambda _: checkout))))
    with pytest.raises(billing.BillingError) as error:
        billing.confirm_checkout(db, user, "cs_pending")
    assert error.value.status == 409
    assert not is_subscribed(user)
    checkout["status"] = "complete"
    checkout["client_reference_id"] = "another-account"
    with pytest.raises(billing.BillingError) as error:
        billing.confirm_checkout(db, user, "cs_pending")
    assert error.value.status == 403
    assert not is_subscribed(user)
    checkout["client_reference_id"] = user.user_id
    assert billing.confirm_checkout(db, user, "cs_pending") is user
    assert public_user(user)["subscribed"] is True


def test_cancellation_migration_preserves_existing_accounts_and_unknown_state():
    path = Path(__file__).parents[1] / "infra/alembic/versions/20261205_05_membership_state.py"
    spec = importlib.util.spec_from_file_location("membership_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = sa.create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(sa.text("CREATE TABLE account_users (user_id TEXT PRIMARY KEY, email TEXT)"))
        connection.execute(sa.text("INSERT INTO account_users VALUES ('existing', 'preserve@example.test')"))
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
            migration.upgrade()
        row = connection.execute(sa.text("SELECT * FROM account_users")).mappings().one()
        assert dict(row) == {"user_id": "existing", "email": "preserve@example.test", "cancel_at_period_end": None, "cancel_at": None}


def test_local_sqlite_upgrade_adds_unknown_cancellation_fields_without_rebuilding_accounts():
    from spe.db.migrate import ensure_schema
    engine = sa.create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(sa.text("CREATE TABLE account_users (user_id TEXT PRIMARY KEY, email TEXT)"))
        connection.execute(sa.text("INSERT INTO account_users VALUES ('existing', 'preserve@example.test')"))
    ensure_schema(engine)
    ensure_schema(engine)
    with engine.connect() as connection:
        row = connection.execute(sa.text("SELECT user_id, email, cancel_at_period_end, cancel_at FROM account_users")).mappings().one()
        assert dict(row) == {"user_id": "existing", "email": "preserve@example.test", "cancel_at_period_end": None, "cancel_at": None}
