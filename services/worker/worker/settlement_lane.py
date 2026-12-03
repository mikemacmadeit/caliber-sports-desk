"""Grade in fresh processes. The parent only holds the lane lock.

The 512 MB worker counts every process. Loading the desk in the parent and
again in a stage pushed the ledger over that limit.
"""
import subprocess
import sys

from spe.publishing.locks import lane_lock
from spe.publishing.settlement_names import SETTLEMENT_STEPS


def run_settlement():
    with lane_lock("settlement") as acquired:
        if not acquired:
            return {"status": "already_running", "lane": "settlement"}
        errors = []
        for name in SETTLEMENT_STEPS:
            try:
                subprocess.run([sys.executable, "-m", "worker.settlement_step", name], check=True)
            except subprocess.CalledProcessError:
                errors.append(f"{name}: CalledProcessError")
        if errors:
            return {"status": "failed", "errors": errors, "steps": list(SETTLEMENT_STEPS)}
        return {"status": "ok", "steps": list(SETTLEMENT_STEPS)}
