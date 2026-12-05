"""Read-only release/monitoring probe. No refreshes, payments, email, or writes to the API."""
import argparse
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx


def check(api_url, *, ready_only=False, max_response_ms=15000, transport=None):
    checks = []
    paths = (("/ready", 200),) if ready_only else (("/health", 200), ("/ready", 200), ("/v1/auth/me", 200), ("/docs", 404))
    with httpx.Client(base_url=api_url.rstrip('/'), timeout=min(15, max_response_ms / 1000), transport=transport) as client:
        for path, expected in paths:
            started = time.perf_counter()
            try:
                response = client.get(path)
                elapsed = (time.perf_counter() - started) * 1000
                ok = response.status_code == expected and elapsed <= max_response_ms
                if path == "/v1/auth/me":
                    payload = response.json()
                    ok = ok and isinstance(payload, dict) and "user" in payload and payload["user"] is None and "no-store" in response.headers.get("cache-control", "")
                item = {"path": path, "ok": ok, "status": response.status_code, "expected": expected, "response_ms": round(elapsed, 2)}
                if path in {"/health", "/ready"}:
                    payload = response.json()
                    item["ok"] = ok and isinstance(payload, dict) and payload.get("ok") is True
                    if path == "/ready" and isinstance(payload, dict):
                        item["readiness"] = payload
                checks.append(item)
            except Exception as exc:
                checks.append({"path": path, "ok": False, "error": type(exc).__name__})
    return {"checked_at": datetime.now(UTC).isoformat(), "ok": all(c['ok'] for c in checks), "checks": checks}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api-url', required=True)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--ready-only', action='store_true', help='One freshness probe for a scheduled monitor; exits nonzero on failure.')
    parser.add_argument('--max-response-ms', type=float, default=15000)
    args = parser.parse_args()
    url = urlparse(args.api_url)
    if url.scheme not in {'http', 'https'} or not url.hostname or url.username or url.password or url.query or url.fragment:
        parser.error('Use an HTTP(S) API URL without embedded credentials.')
    if not 0 < args.max_response_ms <= 15000:
        parser.error('Use a response budget greater than zero and at most 15000 ms.')
    report = check(args.api_url, ready_only=args.ready_only, max_response_ms=args.max_response_ms)
    body = json.dumps(report, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(body, encoding='utf-8')
    print(body)
    raise SystemExit(0 if report['ok'] else 1)
