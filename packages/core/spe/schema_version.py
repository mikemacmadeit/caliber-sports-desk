"""Database schema required by this application's release.

Keep the runtime startup guard and release manifest on the same revision. The
release regression also checks this value against the actual Alembic head.
"""

REQUIRED_SCHEMA_REVISION = "20261205_07"
