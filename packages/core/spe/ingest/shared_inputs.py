"""Durable input transfer. Database timestamps retain the last successful refresh."""
import gzip
import hashlib
import io
import json
import os
import tempfile
from datetime import UTC, datetime

from spe.config import settings
from spe.db.base import as_utc
from spe.db.models import InputArtifact

FILES = ("fbs_free_opportunities.json", "fbs_situations.json", "fbs_rosters.json",
         "fbs.json", "nfl.json", "recent_complete_boxes.json", "nfl_gameflow.json")
MAX_BYTES = 128 * 1024 * 1024


def publish_gameflow(db, source, *, now=None):
    """Share only simulation columns, not the large full-provider download."""
    import pandas as pd
    from spe.simulate.desk_gameflow_inputs import COLUMNS
    observed = as_utc(now) or datetime.now(UTC)
    frame = pd.read_parquet(source, columns=COLUMNS, use_threads=False)
    if frame.empty:
        raise ValueError('No game-flow plays to publish')
    root = settings.parquet_dir / 'desk_evidence'
    root.mkdir(parents=True, exist_ok=True)
    path = root/'nfl_gameflow.json'
    with source.open('rb') as source_file:
        checksum = hashlib.file_digest(source_file, 'sha256').hexdigest()
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=root, suffix='.tmp', delete=False) as output:
            temp = output.name
            output.write('{"observed_at":' + json.dumps(observed.isoformat()) +
                         ',"source_sha256":' + json.dumps(checksum) + ',"records":')
            frame.to_json(output, orient='records')
            output.write('}')
        del frame
        from spe.ops.memory import release_processing_memory
        release_processing_memory()
        os.replace(temp, path)
        return publish_inputs(db, ('nfl_gameflow.json',), now=observed)
    finally:
        if temp and os.path.exists(temp):
            os.unlink(temp)


def publish_inputs(db, names=FILES, now=None):
    now = as_utc(now) or datetime.now(UTC)
    written = []
    for name in names:
        if name not in FILES:
            raise ValueError("Unknown shared input")
        path = settings.parquet_dir / "desk_evidence" / name
        if not path.exists():
            continue
        if path.stat().st_size > MAX_BYTES:
            raise ValueError("Shared input exceeds size limit")
        body = path.read_bytes()
        if not isinstance(json.loads(body), dict):
            raise ValueError("Shared input must be an object")
        from spe.ops.memory import release_processing_memory
        release_processing_memory()
        checksum = hashlib.sha256(body).hexdigest()
        row = db.get(InputArtifact, name)
        if row is None:
            row = InputArtifact(key=name)
            db.add(row)
        if row.checksum != checksum:
            row.content = gzip.compress(body, compresslevel=6, mtime=0)
        row.checksum, row.byte_count, row.updated_at = checksum, len(body), now
        del body
        release_processing_memory()
        written.append(name)
    db.flush()
    return {"published": written}


def hydrate_inputs(db, names=FILES):
    """Hydrate only changed versions; never turn hydration into a fresh observation."""
    root = settings.parquet_dir / "desk_evidence"
    root.mkdir(parents=True, exist_ok=True)
    versions = {}
    for key, checksum, updated_at in db.query(InputArtifact.key, InputArtifact.checksum, InputArtifact.updated_at).filter(InputArtifact.key.in_(names)):
        if key not in FILES:
            continue
        path = root / key
        local_checksum = None
        if path.exists():
            with path.open("rb") as source:
                local_checksum = hashlib.file_digest(source, "sha256").hexdigest()
        if local_checksum != checksum:
            row = db.get(InputArtifact, key)
            with gzip.GzipFile(fileobj=io.BytesIO(row.content)) as compressed:
                body = compressed.read(MAX_BYTES + 1)
            if len(body) > MAX_BYTES or len(body) != row.byte_count or hashlib.sha256(body).hexdigest() != checksum:
                raise ValueError("Shared input integrity check failed")
            if not isinstance(json.loads(body), dict):
                raise ValueError("Shared input must be an object")
            with tempfile.NamedTemporaryFile(dir=root, suffix='.tmp', delete=False) as output:
                output.write(body)
                temp = output.name
            try:
                os.replace(temp, path)
            finally:
                if os.path.exists(temp):
                    os.unlink(temp)
            del body, row
            from spe.ops.memory import release_processing_memory
            release_processing_memory()
        stamp = as_utc(updated_at).timestamp()
        os.utime(path, (stamp, stamp))
        versions[key] = {"sha256": checksum, "refreshed_at": as_utc(updated_at).isoformat()}
    return versions
