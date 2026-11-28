"""Disposable API benchmark with 1,000 published records. Never opens live data."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("data/release_readiness/performance.json"))
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(root / part) for part in ("packages/core", "services/api", "tests")]
    with tempfile.TemporaryDirectory(prefix="caliber-benchmark-") as work:
        os.environ.update(APP_ENV="test", DATABASE_URL=f"sqlite:///{Path(work).as_posix()}/benchmark.db", PARQUET_DIR=f"{work}/parquet")
        from spe.config import settings
        from spe.db.session import init_db, session_factory, get_engine
        from spe.db.models import Game, PublishedPick, PublishedResult
        from spe.publishing.ledger import publish
        from test_publication_pipeline import seed, row, NOW
        from fastapi.testclient import TestClient
        from app.main import app
        init_db()
        with session_factory() as db:
            source = seed(db)
            publish(db, [row()], NOW)
            db.flush()
            snapshot = dict(db.query(PublishedPick).one().snapshot)
            for i in range(1000):
                gid = f"benchmark-{i:04}"
                kick = NOW - timedelta(days=i // 100 + 1)
                db.add(Game(game_id=gid, season_id=source.season_id, league_id="nfl", home_team_id=source.home_team_id,
                            away_team_id=source.away_team_id, venue_id=source.venue_id, kickoff_utc=kick,
                            status="final", data_tier="historical"))
                db.flush()
                db.add(PublishedPick(pick_id=gid, game_id=gid, league_id="nfl", market_id="rushing_yards",
                                     published_at=kick-timedelta(hours=1), kickoff_utc=kick, snapshot={**snapshot, "game_id": gid}))
                db.flush()
                db.add(PublishedResult(pick_id=gid, result="win" if i % 2 else "loss", actual=80 if i % 2 else 20,
                                       units=1.1 if i % 2 else -1, settled_at=kick+timedelta(hours=4), evidence={"source": "synthetic-benchmark"}))
            db.commit()
        # Measure the actual middleware/routes without startup or live provider calls.
        settings.app_env = "prod"
        results = []
        client = TestClient(app)
        try:
            for endpoint in ("/v1/published/history?limit=100", "/v1/published/year?year=2026&league=nfl", "/v1/days?league=nfl"):
                client.get(endpoint)
                def one(_):
                    start = time.perf_counter()
                    response = client.get(endpoint)
                    return (time.perf_counter()-start)*1000, response.status_code, len(response.content)
                with ThreadPoolExecutor(max_workers=8) as pool:
                    samples = list(pool.map(one, range(40)))
                times = sorted(r[0] for r in samples)
                results.append({"path": endpoint, "requests": len(samples), "concurrency": 8,
                                "p50_ms": round(times[len(times)//2], 2), "p95_ms": round(times[math.ceil(.95*len(times))-1], 2),
                                "failed_requests": sum(code != 200 for _, code, _ in samples), "max_response_bytes": max(r[2] for r in samples)})
        finally:
            client.close()
            get_engine().dispose()
        result = {"generated_at": datetime.now(UTC).isoformat(), "environment": "local in-process ASGI, disposable SQLite, 1000 synthetic settled picks",
                  "limitations": "Does not measure network, production PostgreSQL, vendor latency, full-season scorer payloads or hosting capacity", "routes": results}
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result, indent=2))
        return int(any(r["failed_requests"] for r in results))


if __name__ == "__main__":
    raise SystemExit(main())
