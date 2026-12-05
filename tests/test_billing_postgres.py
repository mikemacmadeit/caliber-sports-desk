"""Payment serialization against the existing disposable-local-PostgreSQL fixture."""
from test_postgres_launch import pgdb  # noqa: F401
from test_billing_checkout_safety import FakeStripe


def test_concurrent_postgres_checkout_requests_share_one_payment(pgdb, monkeypatch):  # noqa: F811
    from app import billing
    from test_billing_checkout_safety import test_two_database_clients_share_one_payable_checkout
    provider = FakeStripe()
    monkeypatch.setattr(billing, "_stripe", lambda: provider)
    monkeypatch.setattr(billing, "stripe_ready", lambda: True)
    test_two_database_clients_share_one_payable_checkout(pgdb, provider)
