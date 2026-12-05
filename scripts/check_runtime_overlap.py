"""Disposable loopback API + four worker-runner overlap, failure recovery and restore.

Uses actual routes, lane locks, run_step, snapshot writes and ledger settlement.
Provider/model work is replaced by synthetic saved data, never live downloads.
This is a regression smoke, not production PostgreSQL or memory-limit certification.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import json
import math
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / part) for part in ("packages/core", "services/api", "services/worker", "tests")]
LANES = {"odds": "production_publish", "inputs": "production_inputs",
         "settlement": "production_settlement_published", "touchdowns": "production_touchdowns"}


def isolate(work):
    if not work.name.startswith("caliber-overlap-") or not (work / "fixture.json").is_file():
        raise ValueError("Only a generated disposable overlap fixture may be opened")
    os.environ.update(APP_ENV="test", DATABASE_URL=f"sqlite:///{work.as_posix()}/overlap.db",
                      PARQUET_DIR=str(work / "parquet"), ODDS_API_KEY="", CFBD_API_KEY="",
                      OPENAI_API_KEY="", STRIPE_SECRET_KEY="", SMTP_HOST="")
    # Even an accidental provider call must fail locally before connecting.
    def guarded(original):
        def loopback_only(sock, address):
            if isinstance(address, tuple) and address[0] not in {"127.0.0.1", "::1", "localhost"}:
                raise RuntimeError("External network is disabled in the overlap fixture")
            return original(sock, address)
        return loopback_only
    socket.socket.connect = guarded(socket.socket.connect)
    socket.socket.connect_ex = guarded(socket.socket.connect_ex)


def seed():
    from spe.db.session import init_db, session_factory
    from spe.db.models import Game, JobRun, PublishedPick, PublishedStat
    from spe.publishing.ledger import publish
    from spe.publishing.pipeline import JOBS
    from test_publication_pipeline import seed as seed_game, row, NOW
    init_db()
    with session_factory() as db:
        game = seed_game(db)
        publish(db, [row()], NOW)
        game.status = "final"
        game.kickoff_utc = datetime.now(UTC) - timedelta(days=2)
        db.add(PublishedStat(key="g|p|rushing_yards", game_id="g", player_id="p",
                             market_id="rushing_yards", actual=80,
                             source="synthetic-overlap", observed_at=datetime.now(UTC)))
        for index in range(1, 64):
            gid = f"overlap-{index}"
            extra = Game(game_id=gid, season_id=game.season_id, league_id="nfl",
                         home_team_id=game.home_team_id, away_team_id=game.away_team_id,
                         venue_id=game.venue_id, kickoff_utc=NOW + timedelta(hours=1),
                         status="scheduled", data_tier="upcoming")
            db.add(extra)
            db.flush()
            publish(db, [row(game_id=gid, outcome_id=f"{gid}-o")], NOW)
            extra.status = "final"
            db.add(PublishedStat(key=f"{gid}|p|rushing_yards", game_id=gid, player_id="p",
                                 market_id="rushing_yards", actual=80 if index % 2 else 20,
                                 source="synthetic-overlap", observed_at=datetime.now(UTC)))
        for name in JOBS:
            now = datetime.now(UTC)
            db.add(JobRun(run_id=f"seed-{name}", job_name=name, started_at=now,
                          finished_at=now, status="ok", summary={"fixture": True}))
        db.commit()
        return dict(db.query(PublishedPick).filter_by(game_id="g").one().snapshot)


def worker(work, lane):
    from spe.db.session import get_engine
    from spe.publishing.locks import lane_lock
    from spe.publishing.pipeline import run_step
    from spe.publishing.store import write
    from spe.publishing.ledger import settle
    with lane_lock(lane) as acquired:
        if not acquired:
            raise RuntimeError("Fixture lane lock was not acquired")
        (work / f"ready-{lane}").touch()
        deadline = time.monotonic() + 40
        while not (work / "go").exists():
            if time.monotonic() > deadline:
                raise TimeoutError("Fixture start barrier timed out")
            time.sleep(.05)

        def operation(db):
            for sequence in range(24):
                if lane == "settlement":
                    settle(db)
                write(f"overlap-{lane}", {"sequence": sequence, "rows": [
                    {"player_id": f"synthetic-{i}", "p_estimate": .4, "book_price": 150}
                    for i in range(128)]}, db=db)
                db.commit()
                time.sleep(.1)
            return {"status": "ok", "fixture_writes": 24}
        run_step(LANES[lane], operation)
    get_engine().dispose()


def wait_for(predicate, processes, seconds=40):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if any(process.poll() is not None for process in processes):
            raise RuntimeError("Fixture process exited before readiness")
        if predicate():
            return
        time.sleep(.1)
    raise TimeoutError("Fixture readiness timed out")


def run(work, p95_budget):
    import httpx
    from check_release import check
    from db_recovery import backup, verify_backup, restore_drill
    from spe.db.session import session_factory, get_engine
    from spe.db.models import PublishedPick, PublishedResult
    from spe.publishing.pipeline import run_step

    processes, streams = [], []
    def launch(child, port=0):
        log = (work / f"{child}.log").open("w", encoding="utf-8")
        streams.append(log)
        process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--child", child,
                                    "--work", str(work), "--port", str(port)],
                                   cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
        processes.append(process)
        return process

    with socket.socket() as reserve:
        reserve.bind(("127.0.0.1", 0))
        port = reserve.getsockname()[1]
    try:
        saved = seed()
        server = launch("server", port)
        base = f"http://127.0.0.1:{port}"
        with httpx.Client(base_url=base, timeout=10) as client:
            def live():
                try:
                    return client.get("/health").status_code == 200
                except httpx.HTTPError:
                    return False
            wait_for(live, [server])
            initial = check(base, ready_only=True)
            workers = [launch(lane) for lane in LANES]
            wait_for(lambda: all((work / f"ready-{lane}").exists() for lane in LANES), workers)
            (work / "go").touch()
            routes = ("/health", "/ready", "/v1/published/history?limit=100",
                      "/v1/published/year?year=2026&league=nfl", "/v1/days?league=nfl")
            def request(index):
                path = routes[index % len(routes)]
                overlap = all(process.poll() is None for process in workers)
                started = time.perf_counter()
                try:
                    response = client.get(path)
                    status = response.status_code
                except httpx.HTTPError:
                    status = 599
                return {"path": path, "status": status, "ms": (time.perf_counter()-started)*1000,
                        "four_workers_active": overlap}
            with ThreadPoolExecutor(max_workers=8) as pool:
                samples = list(pool.map(request, range(120)))
            for process in workers:
                if process.wait(timeout=40) != 0:
                    raise RuntimeError("Fixture worker failed")
            # Verify an actual durable job failure makes the same monitor fail, then recover.
            try:
                run_step("production_touchdowns", lambda db: (_ for _ in ()).throw(RuntimeError("fixture failure")))
            except RuntimeError:
                pass
            failed = check(base, ready_only=True)
            detected = not failed["ok"] and failed["checks"][0].get("status") == 503
            run_step("production_touchdowns", lambda db: {"status": "ok", "fixture_recovery": True})
            recovered = check(base, ready_only=True)
            with session_factory() as db:
                pick = db.query(PublishedPick).filter_by(game_id="g").one()
                preserved = pick.snapshot == saved and db.query(PublishedPick).count() == 64
                settled = db.query(PublishedResult).filter_by(pick_id=pick.pick_id).one().result == "win" and db.query(PublishedResult).count() == 64
            archive = work / "recovery.backup"
            backup(os.environ["DATABASE_URL"], archive)
            retained = verify_backup(archive)
            restored = restore_drill(archive, f"sqlite:///{work.as_posix()}/overlap_restore_test.db")
        ordered = sorted(item["ms"] for item in samples)
        p95 = ordered[math.ceil(.95*len(ordered))-1]
        failures = sum(item["status"] != 200 for item in samples)
        overlap_count = sum(item["four_workers_active"] for item in samples)
        return {"ok": initial["ok"] and detected and recovered["ok"] and preserved and settled
                      and retained["ok"] and restored["ok"] and not failures and overlap_count > 0 and p95 <= p95_budget,
                "environment": "loopback HTTP API, four separate worker processes, disposable SQLite",
                "limitations": "Synthetic saved data; no provider/model execution, PostgreSQL contention, host memory cap or production capacity claim",
                "requests": len(samples), "concurrency": 8, "failed_requests": failures,
                "synthetic_picks": 64,
                "requests_with_four_workers_active": overlap_count, "p95_ms": round(p95, 2), "p95_budget_ms": p95_budget,
                "readiness_failure_detected": detected, "readiness_recovered": recovered["ok"],
                "saved_pick_preserved": preserved, "settlement_verified": settled, "restore": restored,
                "routes": [{"path": path, "requests": sum(s["path"] == path for s in samples),
                            "failures": sum(s["path"] == path and s["status"] != 200 for s in samples)} for path in routes]}
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
        for stream in streams:
            stream.close()
        # The fixture owns this interpreter; release sessions retained by exception
        # tracebacks before disposing the pool and removing SQLite files on Windows.
        from sqlalchemy.orm import close_all_sessions
        import gc
        close_all_sessions()
        gc.collect()
        get_engine().dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("artifacts/runtime-overlap.json"))
    parser.add_argument("--p95-ms", type=float, default=5000)
    parser.add_argument("--child", choices=["server", *LANES], help=argparse.SUPPRESS)
    parser.add_argument("--work", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--port", type=int, default=0, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.child:
        isolate(args.work)
        if args.child == "server":
            import uvicorn
            uvicorn.run("app.main:app", host="127.0.0.1", port=args.port, log_level="warning")
        else:
            worker(args.work, args.child)
        return 0
    if args.p95_ms <= 0:
        parser.error("Use a positive response-time budget")
    with tempfile.TemporaryDirectory(prefix="caliber-overlap-") as directory:
        work = Path(directory)
        (work / "fixture.json").write_text('{"synthetic":true}', encoding="utf-8")
        isolate(work)
        try:
            report = run(work, args.p95_ms)
        except Exception as exc:
            import traceback
            traceback.print_exc()
            report = {"ok": False, "error": type(exc).__name__}
            for log in work.glob("*.log"):
                print(f"{log.name}:\n{log.read_text(encoding='utf-8')[-4000:]}", file=sys.stderr)
    report["checked_at"] = datetime.now(UTC).isoformat()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
