"""Read-only release preflight. Prints setting names/problems, never secret values."""
import json
import os
from urllib.parse import urlsplit


def check(env):
    errors, warnings = [], []
    if env.get("APP_ENV") not in {"prod", "production"}:
        errors.append("APP_ENV must be prod or production; dev bypasses subscriptions")
    if not env.get("DATABASE_URL", "").startswith(("postgres://", "postgresql://", "postgresql+psycopg://")):
        errors.append("DATABASE_URL must use shared PostgreSQL")
    origins = [v.strip() for v in env.get("WEB_ORIGIN", "").split(",") if v.strip()]
    if not origins or any(urlsplit(v).scheme != "https" or not urlsplit(v).netloc or urlsplit(v).path not in {"", "/"} for v in origins):
        errors.append("WEB_ORIGIN must contain HTTPS origins")
    if len(env.get("AUTH_PROXY_SECRET", "")) < 32:
        errors.append("AUTH_PROXY_SECRET must be a shared random value of at least 32 characters")
    for name in ("STRIPE_SECRET_KEY", "STRIPE_WEBHOOK_SECRET", "SMTP_HOST", "SMTP_FROM", "ODDS_API_KEY", "CFBD_API_KEY"):
        if not env.get(name, "").strip():
            errors.append(f"{name} is missing")
    if env.get("STRIPE_SECRET_KEY") and not env["STRIPE_SECRET_KEY"].startswith("sk_live_"):
        warnings.append("STRIPE_SECRET_KEY is not a live-mode key; billing is not verified for launch")
    if not env.get("API_SPORTS_KEY"):
        warnings.append("Optional college injury source is unavailable; missing coverage must remain explicit")
    warnings.append("Verify matching API_URL and AUTH_PROXY_SECRET on the web host; this check cannot inspect another service")
    return {"ok": not errors, "errors": errors, "warnings": warnings}


if __name__ == "__main__":
    result = check(os.environ)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["ok"] else 1)
