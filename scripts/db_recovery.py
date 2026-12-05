"""Verified database backups and restore drills into NEW disposable local databases.

Never restores over production. URLs come from environment variables, not argv.
Backup files contain private data: keep them outside Git and restrict access.
"""
import argparse
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
from contextlib import ExitStack, closing

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url


def database_url(value):
    url = make_url(value)
    if url.drivername in {"postgres", "postgresql"}:
        url = url.set(drivername="postgresql+psycopg")
    return url


def checksum(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def sqlite_counts(conn):
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    return {name: conn.execute('SELECT count(*) FROM "' + name.replace('"', '""') + '"').fetchone()[0] for name in sorted(tables)}


def pg_counts(conn):
    quote = conn.dialect.identifier_preparer.quote_identifier
    return {name: conn.execute(text(f"SELECT count(*) FROM public.{quote(name)}")).scalar_one()
            for name in sorted(inspect(conn).get_table_names(schema="public"))}


def pg_tool(tool, url, args, *, output_path=None, input_path=None):
    # Keep credentials out of process arguments and error messages.
    env = dict(os.environ, PGPASSWORD=url.password or "")
    command = [os.environ.get(tool.upper() + "_BIN", tool), "--host", url.host or "localhost",
               "--port", str(url.port or 5432), "--username", url.username or "postgres",
               "--dbname", url.database, *args]
    with ExitStack() as stack:
        output = stack.enter_context(Path(output_path).open("xb")) if output_path else subprocess.PIPE
        source = stack.enter_context(Path(input_path).open("rb")) if input_path else subprocess.DEVNULL
        result = subprocess.run(command, env=env, stdin=source, stdout=output, stderr=subprocess.PIPE, timeout=600)
    if result.returncode:
        raise RuntimeError(f"{tool} failed; check database permissions and matching client/server versions")


def backup(url_string, destination):
    url, path = database_url(url_string), Path(destination).resolve()
    if path.exists() or Path(str(path) + ".json").exists():
        raise ValueError("Backup destination must be new")
    path.parent.mkdir(parents=True, exist_ok=True)
    if url.get_backend_name() == "sqlite":
        source = Path(url.database).resolve()
        if not source.is_file() or source == path:
            raise ValueError("Existing SQLite source required")
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src, closing(sqlite3.connect(path)) as dst:
            src.backup(dst)
            if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Backup integrity check failed")
            counts = sqlite_counts(dst)
    elif url.get_backend_name() == "postgresql":
        engine = create_engine(url, isolation_level="REPEATABLE READ")
        try:
            with engine.begin() as conn:
                snapshot = conn.execute(text("SELECT pg_export_snapshot()")).scalar_one()
                pg_tool("pg_dump", url, ["--format=custom", "--no-owner", "--no-acl", "--snapshot", snapshot], output_path=path)
                counts = pg_counts(conn)
        finally:
            engine.dispose()
    else:
        raise ValueError("Only SQLite and PostgreSQL are supported")
    os.chmod(path, 0o600)
    manifest = {"format": 1, "engine": url.get_backend_name(), "created_at": datetime.now(UTC).isoformat(),
                "sha256": checksum(path), "tables": counts}
    Path(str(path) + ".json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def verify_backup(backup_path, max_age_hours=24, now=None):
    """Verify a retained copy without opening its source database or restoring it."""
    path = Path(backup_path).resolve()
    manifest = json.loads(Path(str(path) + ".json").read_text(encoding="utf-8"))
    if manifest.get("format") != 1 or manifest.get("engine") not in {"sqlite", "postgresql"}:
        raise ValueError("Unsupported backup manifest")
    if manifest["sha256"] != checksum(path):
        raise ValueError("Backup checksum mismatch")
    created = datetime.fromisoformat(manifest["created_at"])
    if created.tzinfo is None:
        raise ValueError("Backup timestamp must include a timezone")
    age = ((now or datetime.now(UTC)) - created).total_seconds() / 3600
    if age < 0 or (max_age_hours is not None and age > max_age_hours):
        raise ValueError("Backup is future-dated or exceeds the age budget")
    return {"ok": True, "age_hours": round(age, 3), "sha256": manifest["sha256"], "engine": manifest["engine"]}


def restore_drill(backup_path, target_url):
    path, url = Path(backup_path).resolve(), database_url(target_url)
    verify_backup(path, max_age_hours=None)
    manifest = json.loads(Path(str(path) + ".json").read_text(encoding="utf-8"))
    if url.get_backend_name() != manifest["engine"]:
        raise ValueError("Backup engine does not match restore target")
    if url.get_backend_name() == "sqlite":
        target = Path(url.database).resolve()
        if target.exists() or not target.name.endswith("_restore_test.db"):
            raise ValueError("Restore requires a new *_restore_test.db file")
        target.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as src, closing(sqlite3.connect(target)) as dst:
            src.backup(dst)
            if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Restored database integrity check failed")
            counts = sqlite_counts(dst)
    else:
        if url.host not in {"localhost", "127.0.0.1"} or not (url.database or "").endswith("_restore_test"):
            raise ValueError("Restore requires a disposable localhost *_restore_test database")
        engine = create_engine(url)
        try:
            with engine.connect() as conn:
                if inspect(conn).get_table_names(schema="public"):
                    raise ValueError("Restore target must be empty; never overwrite existing data")
            pg_tool("pg_restore", url, ["--no-owner", "--no-acl", "--exit-on-error", "--single-transaction"], input_path=path)
            with engine.connect() as conn:
                counts = pg_counts(conn)
        finally:
            engine.dispose()
    if counts != manifest["tables"]:
        raise ValueError("Restored table counts differ from the consistent backup snapshot")
    return {"ok": True, "tables_verified": len(counts), "rows_verified": sum(counts.values()), "sha256": manifest["sha256"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["backup", "verify-backup", "restore-drill"])
    parser.add_argument("file", type=Path)
    parser.add_argument("--url-env", default="DATABASE_URL")
    parser.add_argument("--max-age-hours", type=float, default=24, help="Maximum retained-copy age for verify-backup")
    parser.add_argument("--output", type=Path, help="Write a credential-free verification report")
    args = parser.parse_args()
    url = os.environ.get(args.url_env)
    if not url and args.action != "verify-backup":
        parser.error(f"Set {args.url_env}; credentials are never accepted on the command line")
    if args.max_age_hours <= 0:
        parser.error("Use a positive backup age budget")
    try:
        if args.action == "verify-backup":
            result = verify_backup(args.file, args.max_age_hours)
        else:
            result = backup(url, args.file) if args.action == "backup" else restore_drill(args.file, url)
    except Exception as exc:
        # Library exceptions can embed connection strings; only known validation messages are safe.
        print(json.dumps({"ok": False, "error": str(exc) if isinstance(exc, (ValueError, RuntimeError)) else type(exc).__name__}))
        return 1
    result = {"checked_at": datetime.now(UTC).isoformat(), "action": args.action, **result}
    body = json.dumps(result, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(body, encoding="utf-8")
    print(body)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
