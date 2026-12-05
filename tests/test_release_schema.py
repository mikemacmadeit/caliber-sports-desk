"""A release manifest must describe the schema the application can start with."""
from pathlib import Path
from unittest.mock import MagicMock

from alembic.config import Config
from alembic.script import ScriptDirectory
import pytest

import release_manifest
from spe.config import settings
from spe.db.session import init_db
from spe.schema_version import REQUIRED_SCHEMA_REVISION


def migration_scripts():
    root = Path(__file__).resolve().parents[1]
    config = Config(str(root / "infra/alembic.ini"))
    config.set_main_option("script_location", str(root / "infra/alembic"))
    return ScriptDirectory.from_config(config)


def test_manifest_matches_single_migration_head_for_clean_and_dirty_checkouts(monkeypatch, tmp_path):
    scripts = migration_scripts()
    assert scripts.get_heads() == [REQUIRED_SCHEMA_REVISION]
    monkeypatch.chdir(tmp_path)
    for status in ("", " M packages/core/spe/db/session.py"):
        monkeypatch.setattr(release_manifest, "git", lambda *args: status if args[0] == "status" else "a" * 40)
        result = release_manifest.manifest()
        assert result["required_schema_revision"] == scripts.get_current_head()
        assert result["deployable"] is (not bool(status))
        assert result["rollback"]["preserve_database"] is True
        assert result["rollback"]["run_downgrade"] is False


def test_production_starts_at_reported_schema_and_rejects_previous_schema(monkeypatch, tmp_path):
    scripts = migration_scripts()
    monkeypatch.setattr(settings, "app_env", "prod")
    monkeypatch.setattr(settings, "parquet_dir", tmp_path / "parquet")
    engine = MagicMock()
    connection = engine.connect.return_value.__enter__.return_value
    monkeypatch.setattr("spe.db.session.get_engine", lambda: engine)
    monkeypatch.setattr(release_manifest, "git", lambda *args: "" if args[0] == "status" else "a" * 40)
    connection.execute.return_value.scalar_one.return_value = release_manifest.manifest()["required_schema_revision"]
    init_db()
    assert settings.parquet_dir.is_dir()

    connection.execute.return_value.scalar_one.return_value = scripts.get_revision(scripts.get_current_head()).down_revision
    with pytest.raises(RuntimeError, match="schema is not at the release revision"):
        init_db()
