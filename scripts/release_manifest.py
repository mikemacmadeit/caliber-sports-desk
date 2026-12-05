"""Create a reviewable release/rollback manifest without modifying Git or hosting."""
import argparse
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import subprocess

from spe.schema_version import REQUIRED_SCHEMA_REVISION


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout.strip()


def manifest(commit="HEAD"):
    revision = git("rev-parse", "--verify", f"{commit}^{{commit}}")
    status = git("status", "--porcelain", "--untracked-files=normal")
    fingerprints = {}
    for path in [Path("package-lock.json"), Path("constraints.txt"), *Path("deploy/runtime-data/parquet/models").glob("*desk_opportunity*.json")]:
        if path.is_file():
            fingerprints[str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
    return {"created_at": datetime.now(UTC).isoformat(), "commit": revision,
            "working_tree_clean": not bool(status), "checkout_fingerprints": fingerprints,
            "deployable": not bool(status), "required_schema_revision": REQUIRED_SCHEMA_REVISION,
            "rollback": {"action": "Redeploy a previously verified manifest commit on web, API and all four workers together",
                         "preserve_database": True, "run_downgrade": False,
                         "checks": ["Schema compatibility with previous app version", "Verified backup and restore drill",
                                    "GET /health and /ready", "Sign-in and subscriber access", "Saved records unchanged"]},
            "note": "Fingerprints describe this checkout. A dirty checkout is not a deployable release; commit reviewed changes then regenerate."}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--commit", default="HEAD")
    args = parser.parse_args()
    result = manifest(args.commit)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps({"output": str(args.output), "deployable": result["deployable"], "commit": result["commit"]}))
