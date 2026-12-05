"""One bounded TD input-transfer or day/league model process."""
import argparse
import json
from pathlib import Path

from spe.db.session import session_factory
from spe.ops.memory import memory_usage


def execute(stage, day=None, league=None, *, deadline=None, input_versions=None, refresh_run_id=None):
    with session_factory() as db:
        if stage == "hydrate":
            from spe.ingest.shared_inputs import hydrate_inputs
            from spe.db.base import new_id
            result = {"input_versions": hydrate_inputs(db), "refresh_run_id":new_id()}
        else:
            # Hydration has finished and its parsing buffers have exited. Read
            # metadata only; do not rehydrate full JSON in the model process.
            from spe.models.player_td.desk_replay import replay_day
            card = replay_day(db, day, league, checkpoint=True, deadline=deadline,
                              input_versions=input_versions or {}, refresh_run_id=refresh_run_id)
            result = {"counts": {"picks": len(card.get("rows") or []),
                "unavailable": len(card.get("unavailable_games") or []),
                "simulation_unavailable": sum(
                    ((row.get("desk_analysis") or {}).get("simulation") or {}).get("status") == "unavailable"
                    for row in card.get("rows") or []),
                "complete": card.get("refresh_complete", False)}}
        db.commit()
    result["memory"] = memory_usage()
    print(json.dumps({"td_stage": stage, "day": day, "league": league, **result.get("counts", {}),
                      **result["memory"]}), flush=True)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=("hydrate", "score"))
    parser.add_argument("day", nargs="?")
    parser.add_argument("league", nargs="?", choices=("nfl", "fbs"))
    parser.add_argument("--result-file", required=True)
    parser.add_argument("--deadline", type=float, required=True)
    parser.add_argument("--input-manifest", required=True)
    args = parser.parse_args()
    if args.stage == "score" and (not args.day or not args.league):
        parser.error("score requires a day and league")
    manifest = (json.loads(Path(args.input_manifest).read_text(encoding="utf-8"))
                if args.stage == "score" else {})
    output = execute(args.stage, args.day, args.league, deadline=args.deadline,
                     input_versions=manifest.get("input_versions"), refresh_run_id=manifest.get("refresh_run_id"))
    Path(args.result_file).write_text(json.dumps(output), encoding="utf-8")
