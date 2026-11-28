"""Real PostgreSQL recovery drill; CI provides version-matched client tools."""
import os
import shutil
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from db_recovery import backup, restore_drill


def test_postgres_backup_and_restore_into_new_database(tmp_path):
    source_env = os.environ.get("TEST_POSTGRES_URL")
    if not source_env:
        pytest.skip("TEST_POSTGRES_URL is not configured")
    url = make_url(source_env)
    assert url.host in {"localhost", "127.0.0.1"} and url.database.endswith("_test")
    for tool in ("pg_dump", "pg_restore"):
        assert shutil.which(os.environ.get(tool.upper() + "_BIN", tool)), f"Missing {tool}"
    suffix = uuid4().hex[:12]
    source_name, target_name = f"caliber_{suffix}_test", f"caliber_{suffix}_restore_test"
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    source_url, target_url = url.set(database=source_name), url.set(database=target_name)
    engine = None
    try:
        with admin.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{source_name}"'))
            conn.execute(text(f'CREATE DATABASE "{target_name}"'))
        engine = create_engine(source_url)
        from spe.db.base import Base
        from spe.db.models import PublishedPick
        from spe.accounts.auth import register_user, open_session, user_for_token
        from spe.publishing.ledger import publish
        from test_publication_pipeline import seed, row, NOW
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            seed(db)
            user = register_user(db, "pgrestore@example.test", "Recovery-password-123")
            token = open_session(db, user)
            publish(db, [row()], NOW)
            db.commit()
        path = tmp_path / "postgres.backup"
        backup(source_url.render_as_string(hide_password=False), path)
        assert restore_drill(path, target_url.render_as_string(hide_password=False))["ok"]
        restored_engine = create_engine(target_url)
        try:
            with Session(restored_engine) as db:
                assert user_for_token(db, token).email == "pgrestore@example.test"
                assert db.query(PublishedPick).count() == 1
        finally:
            restored_engine.dispose()
    finally:
        if engine:
            engine.dispose()
        # Only these generated, disposable database identifiers can reach cleanup.
        with admin.connect() as conn:
            for name in (source_name, target_name):
                conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()
