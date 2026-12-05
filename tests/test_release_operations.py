from datetime import UTC, datetime, timedelta
import json
from types import SimpleNamespace

import httpx
import pytest

from check_release import check
from db_recovery import backup, verify_backup


def test_monitor_requires_healthy_payload_and_detects_recovery():
    responses = [httpx.Response(200, json={"ok": False, "alerts": ["stale"]}),
                 httpx.Response(503, json={"ok": False}),
                 httpx.Response(200, text="gateway error"),
                 httpx.Response(200, json={"ok": True, "alerts": []})]
    transport = httpx.MockTransport(lambda request: responses.pop(0))
    assert [check("https://api.example.test", ready_only=True, transport=transport)["ok"]
            for _ in range(4)] == [False, False, False, True]


def test_monitor_connection_failure_is_nonfatal_and_does_not_leak_credentials():
    def unavailable(request):
        raise httpx.ConnectError("private connection details", request=request)
    report = check("https://api.example.test", transport=httpx.MockTransport(unavailable))
    assert not report["ok"] and len(report["checks"]) == 4
    assert "private connection" not in json.dumps(report)


def test_monitor_checks_guest_identity_and_disabled_docs():
    def response(request):
        if request.url.path == "/v1/auth/me":
            return httpx.Response(200, json={}, headers={"cache-control": "no-store"})
        if request.url.path == "/docs":
            return httpx.Response(200, text="enabled")
        return httpx.Response(200, json={"ok": True})
    report = check("https://api.example.test", transport=httpx.MockTransport(response))
    assert [item["ok"] for item in report["checks"]] == [True, True, False, False]


def test_monitor_rejects_a_healthy_response_over_the_time_budget(monkeypatch):
    times = iter([0, .2])
    monkeypatch.setattr("check_release.time", SimpleNamespace(perf_counter=lambda: next(times)))
    report = check("https://api.example.test", ready_only=True, max_response_ms=100,
                   transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"ok": True})))
    assert not report["ok"] and report["checks"][0]["response_ms"] == 200


def test_retained_backup_verification_checks_age_and_corruption(db, tmp_path):
    path = tmp_path / "retained.backup"
    manifest = backup(str(db.get_bind().url), path)
    created = datetime.fromisoformat(manifest["created_at"])
    assert verify_backup(path, now=created + timedelta(hours=23))["ok"]
    with pytest.raises(ValueError, match="age budget"):
        verify_backup(path, now=created + timedelta(hours=25))
    with pytest.raises(ValueError, match="future-dated"):
        verify_backup(path, now=created - timedelta(seconds=1))
    # Recovery of an older archive is valid when explicitly selected for a drill.
    assert verify_backup(path, max_age_hours=None, now=created + timedelta(days=30))["ok"]
    path.write_bytes(b"damaged retained copy")
    with pytest.raises(ValueError, match="checksum"):
        verify_backup(path, now=datetime.now(UTC))
