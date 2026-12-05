"""Stripe Checkout and membership pricing. Cards never touch this server."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy import update
from sqlalchemy.orm import Session, object_session

from spe.accounts.auth import is_subscribed, user_by_stripe_customer
from spe.config import settings
from spe.db.base import as_utc, utcnow
from spe.db.models import AccountUser, BillingCheckout, BillingCursor, BillingEvent

PRODUCT_NAME = "Caliber"
_LIVE_SUBSCRIPTIONS = {"active", "trialing", "past_due", "unpaid", "incomplete", "paused"}


def _lock_user(session: Session, user_id: str) -> AccountUser:
    session.flush()
    # SQLite ignores FOR UPDATE. A no-op write provides its equivalent write lock.
    if session.get_bind().dialect.name == "sqlite":
        session.execute(update(AccountUser).where(AccountUser.user_id == user_id)
                        .values(subscription_id=AccountUser.subscription_id))
    user = session.query(AccountUser).filter_by(user_id=user_id).populate_existing().with_for_update().one_or_none()
    if user is None or user.deleted_at:
        raise BillingError("This account is no longer available.", status=401)
    return user


class BillingError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


def stripe_ready() -> bool:
    return bool(settings.stripe_secret_key)


def _stripe():
    if not stripe_ready():
        raise BillingError("Stripe is not configured yet.", status=503)
    import stripe

    stripe.api_key = settings.stripe_secret_key
    stripe.default_http_client = stripe.RequestsClient(timeout=10)
    stripe.max_network_retries = 0
    return stripe


def _as_dict(obj: Any) -> dict[str, Any]:
    if isinstance(obj, dict):
        return obj
    to_dict = getattr(obj, "to_dict", None)
    if callable(to_dict):
        return to_dict()
    return dict(obj)


def _period_end(sub: dict[str, Any]) -> datetime | None:
    raw = sub.get("current_period_end")
    if raw is None:
        items = (sub.get("items") or {}).get("data") or []
        if items:
            raw = items[0].get("current_period_end")
    if raw is None:
        return None
    return datetime.fromtimestamp(int(raw), UTC)


def apply_subscription(user: AccountUser, sub: Any) -> None:
    data = _as_dict(sub)
    user.subscription_id = data.get("id") or user.subscription_id
    user.subscription_status = str(data.get("status") or "canceled")
    customer = data.get("customer")
    if customer:
        user.stripe_customer_id = str(customer)
    end = _period_end(data)
    user.current_period_end = end
    user.cancel_at_period_end = data.get("cancel_at_period_end")
    cancel_at = data.get("cancel_at")
    user.cancel_at = datetime.fromtimestamp(int(cancel_at), UTC) if cancel_at else None


def apply_stripe_event(session: Session, event: dict[str, Any]) -> None:
    kind = event.get("type")
    if kind not in {"checkout.session.completed", "customer.subscription.updated", "customer.subscription.deleted"}:
        return
    event_id, created = event.get("id"), event.get("created")
    if not isinstance(event_id, str) or not isinstance(created, int):
        raise BillingError("Invalid billing event.")
    if session.get_bind().dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    # The receipt and account update commit together; failed handling remains retryable.
    stmt = insert(BillingEvent).values(event_id=event_id).on_conflict_do_nothing().returning(BillingEvent.event_id)
    if session.execute(stmt).scalar_one_or_none() is None:
        return
    obj = (event.get("data") or {}).get("object") or {}
    user_id = obj.get("client_reference_id") or (obj.get("metadata") or {}).get("user_id")
    query = session.query(AccountUser)
    if user_id:
        query = query.filter(AccountUser.user_id == user_id)
    else:
        customer = obj.get("customer")
        if not customer:
            raise BillingError("Billing event has no account reference.")
        query = query.filter(AccountUser.stripe_customer_id == customer)
    user = query.populate_existing().with_for_update().one_or_none()
    if user is None:
        raise BillingError("Billing account is not available yet.", status=503)
    cursor = session.get(BillingCursor, user.user_id)
    terminal = kind == "customer.subscription.deleted"
    checkout_sub = obj.get("subscription")
    checkout_sub_id = checkout_sub.get("id") if isinstance(checkout_sub, dict) else checkout_sub
    replacement_checkout = kind == "checkout.session.completed" and checkout_sub_id != user.subscription_id
    if not replacement_checkout and cursor and (created < cursor.event_created or (created == cursor.event_created and cursor.terminal)):
        return
    # Only a verified completed checkout may bind a replacement subscription.
    # Updates as well as deletions from an old subscription must be ignored.
    if kind != "checkout.session.completed" and user.subscription_id and obj.get("id") != user.subscription_id:
        return
    if kind == "checkout.session.completed":
        if not _apply_checkout(session, obj):
            return
        cursor = session.get(BillingCursor, user.user_id)
    else:
        if terminal:
            obj = {**obj, "status": "canceled"}
        _apply_subscription_event(session, obj)
    if cursor is None:
        cursor = BillingCursor(user_id=user.user_id, event_created=created, terminal=terminal)
        session.add(cursor)
    else:
        cursor.event_created, cursor.terminal = created, terminal
    session.flush()


def _apply_checkout(session: Session, checkout: dict[str, Any]) -> bool:
    user_id = checkout.get("client_reference_id") or (checkout.get("metadata") or {}).get("user_id")
    user = session.get(AccountUser, user_id) if user_id else None
    if user is None:
        user = user_by_stripe_customer(session, checkout.get("customer"))
    if user is None:
        raise BillingError("Billing account is not available yet.", status=503)
    subscription = checkout.get("subscription")
    if isinstance(subscription, dict):
        data = subscription
    elif subscription and stripe_ready():
        data = _as_dict(_stripe().Subscription.retrieve(str(subscription)))
    else:
        raise BillingError("Subscription details are not available yet. Try again shortly.", status=503)
    incoming_id = data.get("id")
    if not incoming_id:
        raise BillingError("Subscription details are not available yet. Try again shortly.", status=503)
    replacing = bool(user.subscription_id and user.subscription_id != incoming_id)
    if replacing:
        # A historical success URL is not permission to replace the current plan.
        # Fetch both subscriptions' current state and require a newer replacement.
        existing = _as_dict(_stripe().Subscription.retrieve(user.subscription_id))
        apply_subscription(user, existing)
        old_created, new_created = existing.get("created"), data.get("created")
        if (existing.get("status") in _LIVE_SUBSCRIPTIONS
                or not isinstance(old_created, int) or not isinstance(new_created, int)
                or new_created <= old_created):
            return False
    customer = data.get("customer") or checkout.get("customer")
    if user.stripe_customer_id and customer and user.stripe_customer_id != customer:
        raise BillingError("The checkout customer does not match this account.", status=409)
    apply_subscription(user, data)
    if customer:
        user.stripe_customer_id = str(customer)
    if replacing:
        # Event ordering applies within a subscription, never across replacements.
        cursor = session.get(BillingCursor, user.user_id)
        if cursor:
            cursor.event_created, cursor.terminal = 0, False
    return True


def _apply_subscription_event(session: Session, sub: dict[str, Any]) -> None:
    user_id = (sub.get("metadata") or {}).get("user_id")
    user = session.get(AccountUser, user_id) if user_id else None
    if user is None:
        user = user_by_stripe_customer(session, sub.get("customer"))
    if user is None:
        return
    # Stripe events can arrive out of order or share a timestamp. In production,
    # reconcile nonterminal updates from Stripe instead of replaying old snapshots.
    if stripe_ready() and sub.get("status") != "canceled":
        sub = _as_dict(_stripe().Subscription.retrieve(str(sub["id"])))
    apply_subscription(user, sub)


def _line_item() -> dict[str, Any]:
    if settings.stripe_price_id:
        return {"price": settings.stripe_price_id, "quantity": 1}
    cents = int(settings.subscription_price_cents)
    if cents < 0:
        raise BillingError("Membership pricing is not configured correctly.", status=503)
    return {
        "quantity": 1,
        "price_data": {
            "currency": "usd",
            "unit_amount": cents,
            "recurring": {"interval": "month"},
            "product_data": {"name": PRODUCT_NAME},
        },
    }


def membership_price() -> dict[str, Any]:
    """Read the same price used by Checkout; never substitute a different advertised price."""
    item = _line_item()
    if "price" in item:
        try:
            price = _as_dict(_stripe().Price.retrieve(item["price"]))
        except Exception as exc:
            raise BillingError("Current membership pricing is temporarily unavailable.", status=503) from exc
        if price.get("active") is not True or price.get("billing_scheme", "per_unit") != "per_unit":
            raise BillingError("Review current membership pricing at checkout.", status=503)
    else:
        price = item["price_data"]
    recurring = price.get("recurring") or {}
    amount, currency = price.get("unit_amount"), price.get("currency")
    interval = recurring.get("interval")
    count = recurring.get("interval_count", 1)
    if (not isinstance(amount, int) or amount < 0 or not isinstance(currency, str)
            or len(currency) != 3 or interval not in {"day", "week", "month", "year"}
            or not isinstance(count, int) or count < 1
            or recurring.get("usage_type", "licensed") != "licensed"
            or price.get("transform_quantity")):
        raise BillingError("Review current membership pricing at checkout.", status=503)
    return {"unit_amount": amount, "currency": currency.lower(), "interval": interval,
            "interval_count": count}


def _web_origin() -> str:
    for part in str(settings.web_origin or "").split(","):
        origin = part.strip().rstrip("/")
        if origin:
            if settings.app_env in {"prod", "production"} and not origin.startswith("https://"):
                raise BillingError("A secure public website address is required for billing.", status=503)
            return origin
    return "http://localhost:3000"


def create_checkout(user: AccountUser) -> str:
    session = object_session(user)
    if session is None:
        raise BillingError("Account storage is unavailable. Please try again.", status=503)
    user = _lock_user(session, user.user_id)
    if is_subscribed(user):
        raise BillingError("Your subscription is already active. Use billing to manage it.", status=409)
    if not user.email_verified_at:
        raise BillingError("Verify your email before subscribing.", status=403)
    stripe = _stripe()
    pending = session.get(BillingCheckout, user.user_id)
    if not user.stripe_customer_id:
        # The old release created sessions with customer_email. Those still-open
        # links have no customer ID and cannot be found by a customer-filtered list.
        if pending and pending.session_id:
            previous = _as_dict(stripe.checkout.Session.retrieve(pending.session_id))
            if previous.get("status") == "open":
                return _checkout_url(previous)
        elif pending is None:
            legacy = _as_dict(stripe.checkout.Session.list(status="open", limit=100))
            if legacy.get("has_more"):
                raise BillingError("Existing checkout links need review before another purchase.", status=409)
            matches = [row for row in legacy.get("data", [])
                       if row.get("client_reference_id") == user.user_id]
            if len(matches) > 1:
                raise BillingError("Existing checkout links need review before another purchase.", status=409)
            if matches:
                existing = matches[0]
                if existing.get("customer"):
                    user.stripe_customer_id = str(existing["customer"])
                session.add(BillingCheckout(user_id=user.user_id, attempt_id=uuid4().hex,
                    parameters={}, session_id=existing["id"], created_at=utcnow()))
                session.flush()
                return _checkout_url(existing)
    # A customer belongs to the account before any payable session is created.
    # If creation's response is lost, its stable key safely recovers the customer.
    if not user.stripe_customer_id:
        customer = _as_dict(stripe.Customer.create(email=user.email, metadata={"user_id": user.user_id},
                            idempotency_key=f"customer:{user.user_id}"))
        if not customer.get("id"):
            raise BillingError("Billing could not prepare your account. Please retry.", status=503)
        user.stripe_customer_id = str(customer["id"])
    subscriptions = _as_dict(stripe.Subscription.list(customer=user.stripe_customer_id, status="all", limit=100))
    if subscriptions.get("has_more"):
        raise BillingError("Your billing history needs review before another checkout.", status=409)
    if any(s.get("status") in _LIVE_SUBSCRIPTIONS for s in subscriptions.get("data", [])):
        raise BillingError("You already have a subscription to manage in billing.", status=409)
    if pending and pending.session_id:
        previous = _as_dict(stripe.checkout.Session.retrieve(pending.session_id))
        if previous.get("status") == "open":
            return _checkout_url(previous)
        previous_sub = previous.get("subscription")
        previous_sub_id = previous_sub.get("id") if isinstance(previous_sub, dict) else previous_sub
        ended = any(s.get("id") == previous_sub_id and s.get("status") in {"canceled", "incomplete_expired"}
                    for s in subscriptions.get("data", []))
        if previous.get("status") != "expired" and not (previous.get("status") == "complete" and ended):
            raise BillingError("A checkout has already completed. Refresh your membership or open billing.", status=409)
        # Another attempt needs a confirmed expiry or an ended subscription.
        session.delete(pending)
        session.flush()
        pending = None
    if pending is None:
        # Adopt a still-open checkout made by an earlier release. Do not create
        # another payable link while one is already available for this customer.
        previous = _as_dict(stripe.checkout.Session.list(customer=user.stripe_customer_id, status="open", limit=100))
        if previous.get("has_more") or len(previous.get("data", [])) > 1:
            raise BillingError("Existing checkout links need review before another purchase.", status=409)
        if previous.get("data"):
            existing = _as_dict(previous["data"][0])
            if existing.get("client_reference_id") != user.user_id:
                raise BillingError("Existing checkout details need review.", status=409)
            pending = BillingCheckout(user_id=user.user_id, attempt_id=uuid4().hex,
                parameters={}, session_id=existing["id"], created_at=utcnow())
            session.add(pending)
            session.flush()
            return _checkout_url(existing)
    if pending is not None:
        if utcnow() - as_utc(pending.created_at) >= timedelta(hours=23):
            # Stripe may prune idempotency keys after 24h. Never replay an unknown
            # creation beyond that guarantee or silently issue a new payable link.
            raise BillingError("An earlier checkout could not be confirmed. Billing needs review before retrying.", status=409)
        params = pending.parameters
    else:
        params = _checkout_parameters(user)
        pending = BillingCheckout(user_id=user.user_id, attempt_id=uuid4().hex,
                                  parameters=params, created_at=utcnow())
        session.add(pending)
    attempt_id = pending.attempt_id
    # This durable reservation survives request rollback, process termination and
    # lost Stripe responses. Concurrent requests reuse the exact same parameters.
    session.commit()
    try:
        created = _as_dict(stripe.checkout.Session.create(**params, idempotency_key=f"checkout:{attempt_id}"))
    except Exception as exc:
        raise BillingError("Checkout could not be confirmed. Retry to safely reuse the same checkout.", status=503) from exc
    url = _checkout_url(created)
    if not created.get("id"):
        raise BillingError("Checkout could not be confirmed. Please retry.", status=503)
    _lock_user(session, user.user_id)
    current = session.get(BillingCheckout, user.user_id, populate_existing=True)
    if current is None or current.attempt_id != attempt_id:
        raise BillingError("Checkout changed while processing. Please refresh your account.", status=409)
    current.session_id = str(created["id"])
    session.flush()
    return url


def _checkout_url(checkout: dict[str, Any]) -> str:
    url = checkout.get("url")
    if not isinstance(url, str) or not url.startswith("https://checkout.stripe.com/"):
        raise BillingError("Stripe did not return a checkout link.", status=502)
    return url


def _checkout_parameters(user: AccountUser) -> dict[str, Any]:
    origin = _web_origin()
    return {
        "mode": "subscription",
        "client_reference_id": user.user_id,
        "line_items": [_line_item()],
        "success_url": f"{origin}/account?checkout=success&session_id={{CHECKOUT_SESSION_ID}}",
        "cancel_url": f"{origin}/account?checkout=cancel",
        "metadata": {"user_id": user.user_id},
        "subscription_data": {"metadata": {"user_id": user.user_id}},
        "allow_promotion_codes": True,
        "customer": user.stripe_customer_id,
    }


def prepare_account_deletion(session: Session, user: AccountUser) -> None:
    """Revoke payable checkout links before removing their owner's login."""
    user = _lock_user(session, user.user_id)
    pending = session.get(BillingCheckout, user.user_id)
    if pending is not None and not pending.session_id:
        raise BillingError("An earlier checkout is still being confirmed. Resolve it in billing before deleting your account.", status=409)
    if not user.stripe_customer_id and pending is None and not stripe_ready():
        return
    stripe = _stripe()
    if not user.stripe_customer_id:
        if pending:
            candidates = [_as_dict(stripe.checkout.Session.retrieve(pending.session_id))]
        else:
            legacy = _as_dict(stripe.checkout.Session.list(status="open", limit=100))
            if legacy.get("has_more"):
                raise BillingError("Existing checkout links need review before deleting this account.", status=409)
            candidates = [row for row in legacy.get("data", []) if row.get("client_reference_id") == user.user_id]
        for previous in candidates:
            if previous.get("status") == "open":
                expired = _as_dict(stripe.checkout.Session.expire(previous["id"]))
                if expired.get("status") != "expired":
                    raise BillingError("A checkout could not be canceled. Please retry.", status=409)
            elif previous.get("status") != "expired":
                raise BillingError("Confirm your completed checkout before deleting this account.", status=409)
        return
    sessions = _as_dict(stripe.checkout.Session.list(customer=user.stripe_customer_id, status="open", limit=100))
    if sessions.get("has_more"):
        raise BillingError("Billing must review outstanding checkout links before deleting this account.", status=409)
    for checkout in sessions.get("data", []):
        expired = _as_dict(stripe.checkout.Session.expire(checkout["id"]))
        if expired.get("status") != "expired":
            raise BillingError("A checkout could not be canceled. Please retry before deleting your account.", status=409)
    # Check after expiry: a checkout completing concurrently must block deletion.
    subscriptions = _as_dict(stripe.Subscription.list(customer=user.stripe_customer_id, status="all", limit=100))
    if subscriptions.get("has_more") or any(
        s.get("status") in _LIVE_SUBSCRIPTIONS and not s.get("cancel_at_period_end")
        for s in subscriptions.get("data", [])
    ):
        raise BillingError("Cancel your subscription in billing before deleting your account.", status=409)


def create_portal(user: AccountUser) -> str:
    if not user.stripe_customer_id:
        raise BillingError("No Stripe customer on this account yet.", status=400)
    stripe = _stripe()
    origin = _web_origin()
    created = stripe.billing_portal.Session.create(
        customer=user.stripe_customer_id,
        return_url=f"{origin}/account",
    )
    url = created.get("url") if isinstance(created, dict) else created.url
    if not url:
        raise BillingError("Stripe did not return a billing link.", status=502)
    return str(url)


def confirm_checkout(session: Session, user: AccountUser, checkout_session_id: str) -> AccountUser:
    user = _lock_user(session, user.user_id)
    stripe = _stripe()
    checkout = _as_dict(stripe.checkout.Session.retrieve(checkout_session_id))
    owner = checkout.get("client_reference_id") or (checkout.get("metadata") or {}).get("user_id")
    if owner != user.user_id:
        raise BillingError("That checkout belongs to a different account.", status=403)
    if checkout.get("status") != "complete":
        raise BillingError("Checkout is not complete yet. Return to billing or try confirmation again.", status=409)
    _apply_checkout(session, checkout)
    session.flush()
    return user


def construct_event(payload: bytes, signature: str | None) -> dict[str, Any]:
    if not settings.stripe_webhook_secret:
        raise BillingError("Stripe webhook secret is not configured.", status=503)
    stripe = _stripe()
    try:
        event = stripe.Webhook.construct_event(payload, signature or "", settings.stripe_webhook_secret)
    except Exception as exc:
        raise BillingError("Invalid Stripe signature.", status=400) from exc
    return _as_dict(event)
