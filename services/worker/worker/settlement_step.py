"""One grading stage, owned by the locked production settlement lane."""
import argparse
import json

from spe.publishing.pipeline import SETTLEMENT_STEPS, run_step, settlement_operation


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("name", choices=SETTLEMENT_STEPS)
    args = parser.parse_args()
    print(json.dumps({"step": args.name, "result": run_step(args.name, settlement_operation(args.name))}, default=str), flush=True)
