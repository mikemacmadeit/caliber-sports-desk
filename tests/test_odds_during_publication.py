"""Long card warming keeps real price polls running without adding a scrape loop."""
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy.orm import Session

from spe.config import settings
from spe.db.models import BoardSnapshot, JobRun
from spe.publishing import pipeline


@pytest.mark.parametrize("with_refresh", [False, True])
def test_optional_refresh_observes_only_committed_batches(db, monkeypatch, with_refresh):
    now = datetime.now(UTC)
    games = [SimpleNamespace(game_id=f"g{i}", status="scheduled", kickoff_utc=now+timedelta(hours=1)) for i in range(7)]
    monkeypatch.setattr("app.queries.games_for_slate", lambda *args: games)
    monkeypatch.setattr("spe.props.board_cache.WARM_MARKETS", ("receptions",))
    monkeypatch.setattr("spe.publishing.local_board.scoring_signature", lambda: "same-model")
    monkeypatch.setattr("app.queries.list_props", lambda *args, game_ids: [
        {"game_id": gid, "league_id": "nfl", "market_id": "receptions", "player_id": gid,
         "side": "over", "line": 4.5} for gid in game_ids])
    monkeypatch.setattr("spe.shadow.desk_ledger.freeze_desk_rows", lambda *args: None)
    monkeypatch.setattr("spe.publishing.ledger.publish", lambda *args: {"published": 0})
    counts = []
    def refresh():
        with Session(db.get_bind()) as reader:
            entry = reader.get(BoardSnapshot, "props:receptions|all|2026-12-06")
            counts.append(len(entry.payload["rows"]))
    result = pipeline.publish_slate(db, "2026-12-06", between_batches=refresh if with_refresh else None)
    assert result == {"rows": 7, "published": 0, "failed_batches": 0}
    assert counts == ([6, 7] if with_refresh else [])


def test_refresh_uses_configured_cadence_and_does_not_retry_every_batch(monkeypatch):
    clock = [0]
    monkeypatch.setattr(settings, "ingest_odds_interval_sec", 300)
    calls, results, errors = [], [], []
    steps = {name: object() for name in ("production_odds", "production_spreads", "production_ats")}
    def run(name, fn):
        assert fn is steps[name]
        calls.append((clock[0], name))
        return {"status": "ok"}
    monkeypatch.setattr(pipeline, "run_step", run)
    refresh = pipeline._odds_refresh_between_batches(steps, results, errors, clock=lambda: clock[0])
    for moment in (0, 299, 300, 301, 599, 600):
        clock[0] = moment
        refresh()
    assert calls == [(moment, name) for moment in (300, 600) for name in steps]
    assert len(results) == 6 and not errors


def test_failed_refresh_is_recorded_and_other_feeds_still_complete(db, monkeypatch):
    monkeypatch.setattr(settings, "ingest_odds_interval_sec", 300)
    clock = [0]
    results, errors = [], []
    steps = {
        "production_odds": lambda db: {"status": "budget_stop"},
        "production_spreads": lambda db: {"status": "ok"},
        "production_ats": lambda db: {"status": "ok"},
    }
    refresh = pipeline._odds_refresh_between_batches(steps, results, errors, clock=lambda: clock[0])
    clock[0] = 300
    refresh()
    refresh()
    assert errors == ["production_odds: RuntimeError"]
    assert len(results) == 2
    assert {row.job_name: row.status for row in db.query(JobRun)} == {
        "production_odds": "degraded", "production_spreads": "ok", "production_ats": "ok"}


def test_full_warm_forwards_refresh_without_changing_default_manual_behavior(db, monkeypatch):
    now = datetime.now(UTC)
    monkeypatch.setattr("app.queries.games_for_slate", lambda *args: [SimpleNamespace(kickoff_utc=now+timedelta(hours=1))])
    received = []
    def publish(db, date, *, between_batches=None):
        received.append(between_batches)
        return {"published": 0}
    monkeypatch.setattr(pipeline, "publish_slate", publish)
    refresh = lambda: None
    pipeline.warm_and_publish(db)
    pipeline.warm_and_publish(db, between_batches=refresh)
    assert received == [None, refresh]


def test_only_production_full_warm_polls_again_without_rebuilding_forecasts(db, monkeypatch):
    monkeypatch.setattr(pipeline, "init_db", lambda: None)
    monkeypatch.setattr(pipeline, "lane_lock", lambda lane: nullcontext(True))
    monkeypatch.setattr(settings, "ingest_odds_interval_sec", 300)
    monkeypatch.setattr("spe.ingest.espn_spreads.store_public_spreads", lambda db: 0)
    calls = []
    def odds(db, **kwargs):
        calls.append(("odds", kwargs))
        return {"status": "ok"}
    def spreads(db, **kwargs):
        calls.append(("spreads", kwargs))
        return {"status": "ok"}
    monkeypatch.setattr("spe.ingest.odds_live.ingest_odds_live", odds)
    monkeypatch.setattr("spe.ingest.odds_spreads.ingest_odds_spreads", spreads)
    monkeypatch.setattr("spe.shadow.ats.refresh_and_capture_ats", lambda db: {"status": "ok"})
    monkeypatch.setattr("spe.ingest.public_availability.refresh_public_availability", lambda db: {"status": "ok"})
    monkeypatch.setattr(pipeline, "publish_today", lambda db: {"status": "ok"})
    monkeypatch.setattr(pipeline, "run_step", lambda name, fn: fn(db))
    factory = pipeline._odds_refresh_between_batches
    clock = [0]
    monkeypatch.setattr(pipeline, "_odds_refresh_between_batches",
        lambda *args: factory(*args, clock=lambda: clock[0]))
    def warm(db, *, between_batches):
        clock[0] = 300
        between_batches()
        return {"status": "ok", "persisted": True}
    monkeypatch.setattr(pipeline, "warm_and_publish", warm)
    assert pipeline.production_cycle("odds")["status"] == "ok"
    assert calls == [("odds", {}), ("spreads", {"max_events": 12}),
                     ("odds", {"publish_forecasts": False}), ("spreads", {"max_events": 12})]


def test_lane_reports_callback_failure_after_preserving_batches_and_finishing_ats(db, monkeypatch):
    from spe.publishing.store import write

    monkeypatch.setattr(pipeline, "init_db", lambda: None)
    monkeypatch.setattr(pipeline, "lane_lock", lambda lane: nullcontext(True))
    monkeypatch.setattr(settings, "ingest_odds_interval_sec", 300)
    monkeypatch.setattr("spe.ingest.espn_spreads.store_public_spreads", lambda db: 0)
    monkeypatch.setattr("spe.ingest.odds_live.ingest_odds_live", lambda db, **kwargs:
        {"status": "budget_stop" if kwargs.get("publish_forecasts") is False else "ok"})
    monkeypatch.setattr("spe.ingest.odds_spreads.ingest_odds_spreads", lambda db, **kwargs: {"status": "ok"})
    monkeypatch.setattr("spe.ingest.public_availability.refresh_public_availability", lambda db: {"status": "ok"})
    monkeypatch.setattr(pipeline, "publish_today", lambda db: {"status": "ok"})
    completed = []
    def ats(db):
        completed.append("ats")
        return {"status": "ok"}
    monkeypatch.setattr("spe.shadow.ats.refresh_and_capture_ats", ats)
    clock = [0]
    factory = pipeline._odds_refresh_between_batches
    monkeypatch.setattr(pipeline, "_odds_refresh_between_batches",
        lambda *args: factory(*args, clock=lambda: clock[0]))
    def warm(db, *, between_batches):
        write("test:batch-before-refresh", {"rows": [{"game_id": "first"}]}, db=db)
        db.commit()
        clock[0] = 300
        between_batches()
        write("test:batch-after-refresh", {"rows": [{"game_id": "second"}]}, db=db)
        db.commit()
        completed.append("publish_finished")
        return {"status": "ok", "persisted": True}
    monkeypatch.setattr(pipeline, "warm_and_publish", warm)

    with pytest.raises(RuntimeError, match="production_odds: RuntimeError"):
        pipeline.production_cycle("odds")
    assert completed == ["ats", "ats", "publish_finished", "ats"]
    with Session(db.get_bind()) as reader:
        assert reader.get(BoardSnapshot, "test:batch-before-refresh").payload["rows"] == [{"game_id": "first"}]
        assert reader.get(BoardSnapshot, "test:batch-after-refresh").payload["rows"] == [{"game_id": "second"}]
        failed = reader.query(JobRun).filter_by(job_name="production_odds", status="degraded").one()
        assert failed.summary["status"] == "budget_stop"
        assert reader.query(JobRun).filter_by(job_name="production_ats", status="ok").count() == 3
