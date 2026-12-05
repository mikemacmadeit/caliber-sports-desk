"""Run each TD slate/league in a fresh child; the parent retains no model inputs."""
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from zoneinfo import ZoneInfo

from sqlalchemy import select

from spe.db.base import as_utc
from spe.db.models import Game


def scheduled_tasks(db, now):
    rows = db.execute(select(Game.kickoff_utc, Game.league_id).where(
        Game.kickoff_utc > now, Game.kickoff_utc <= now + timedelta(hours=48),
        Game.league_id.in_(("nfl", "fbs")),
        Game.data_tier.notin_(("demo", "alias", "historical", "season")),
        Game.status.notin_(("final", "post", "in_progress", "canceled", "cancelled", "postponed")),
    ))
    return sorted({(as_utc(kick).astimezone(ZoneInfo("America/Chicago")).date().isoformat(), league)
                   for kick, league in rows})


def run_stage(stage, directory, deadline, *args):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("TD refresh budget exhausted")
    result_file = Path(directory) / ("-".join((stage, *args)) + ".json")
    subprocess.run([
        sys.executable, "-m", "worker.touchdown_step", stage, *args,
        "--result-file", str(result_file), "--deadline", str(deadline),
        "--input-manifest", str(Path(directory) / "hydrate.json"),
    ], check=True, timeout=remaining + 5)
    return json.loads(result_file.read_text(encoding="utf-8"))


def refresh_isolated(db):
    # run_step owns the heartbeat and durable job status. Only small summaries
    # cross the process boundary; histories and pandas frames die with the child.
    tasks = scheduled_tasks(db, datetime.now(UTC))
    db.commit()  # No idle transaction while children write their checkpoints.
    if not tasks:
        return {"status":"ok", "dates":{}, "errors":[], "input_versions":{}, "memory_stages":[]}
    deadline = time.monotonic() + 640
    dates, errors, stages = {}, [], []
    with tempfile.TemporaryDirectory(prefix="caliber-td-") as directory:
        prepared = run_stage("hydrate", directory, deadline)
        stages.append({"stage": "hydrate", **prepared.get("memory", {})})
        for day, league in tasks:
            key = f"{day}:{league}"
            try:
                result = run_stage("score", directory, deadline, day, league)
                dates[key] = result["counts"]
                stages.append({"stage": key, **result.get("memory", {})})
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired, TimeoutError) as exc:
                errors.append({"stage": key, "error": type(exc).__name__})
                dates[key] = {"complete": False, "status": "failed"}
    bad = errors or any(not row.get("complete") or row.get("unavailable") or
                        row.get("simulation_unavailable") for row in dates.values())
    return {"status": "degraded" if bad else "ok", "dates": dates, "errors": errors,
            "input_versions": prepared.get("input_versions", {}), "memory_stages": stages,
            "persisted": True}
