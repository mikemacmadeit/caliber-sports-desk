import json
from pathlib import Path
import sqlite3

import pytest

from db_recovery import backup, restore_drill


def test_actual_database_backup_restore_preserves_accounts_and_ledger(db, tmp_path):
    from spe.accounts.auth import register_user, open_session, user_for_token
    from spe.db.models import PublishedPick
    from test_publication_pipeline import seed, row, NOW
    from spe.publishing.ledger import publish
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    seed(db)
    user = register_user(db, "restore@example.test", "Strong-recovery-password")
    token = open_session(db, user)
    publish(db, [row()], NOW)
    db.commit()
    archive = tmp_path / "verified.backup"
    manifest = backup(str(db.get_bind().url), archive)
    target = f"sqlite:///{(tmp_path / 'drill_restore_test.db').as_posix()}"
    result = restore_drill(archive, target)
    assert result["ok"] and manifest["tables"]["account_users"] == 1
    engine = create_engine(target)
    try:
        with Session(engine) as restored:
            assert user_for_token(restored, token).email == "restore@example.test"
            assert restored.query(PublishedPick).one().snapshot["book_price"] == 110
    finally:
        engine.dispose()
    with pytest.raises(ValueError, match="new"):
        restore_drill(archive, target)
    archive.write_bytes(b"corrupted")
    with pytest.raises(ValueError, match="checksum"):
        restore_drill(archive, f"sqlite:///{tmp_path.as_posix()}/other_restore_test.db")


def test_restore_refuses_real_database_name(db, tmp_path):
    archive = tmp_path / "safe.backup"
    backup(str(db.get_bind().url), archive)
    with pytest.raises(ValueError, match="restore_test"):
        restore_drill(archive, f"sqlite:///{tmp_path.as_posix()}/production.db")
