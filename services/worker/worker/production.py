"""Lean scheduled-worker entry point; load only the requested production lane."""
import argparse
import json


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--lane', choices=('odds', 'inputs', 'settlement', 'touchdowns'), required=True)
    args = parser.parse_args()
    if args.lane == 'settlement':
        # The grading stages each load the desk. This parent only holds the lock.
        from worker.settlement_lane import run_settlement
        result = run_settlement()
    else:
        from spe.publishing.pipeline import production_cycle
        result = production_cycle(args.lane)
    print(json.dumps(result, default=str), flush=True)
    if args.lane == 'settlement' and result.get('status') not in {'ok', 'already_running'}:
        raise SystemExit(1)
