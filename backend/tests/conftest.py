"""Test setup: an isolated SQLite database with the schema and one admin user.

The tests build TestClient(app) without entering its lifespan, so startup hooks
(table creation, bootstrap admin) never run. Do that here, before the app is imported.
"""
import os
import tempfile
from pathlib import Path

_db = Path(tempfile.mkdtemp()) / "test.db"
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_db}")
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("INGEST_ENABLED", "false")

import app.models  # noqa: E402,F401  register every table
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.services.auth_service import ensure_bootstrap_admin  # noqa: E402

Base.metadata.create_all(bind=engine)
_s = SessionLocal()
try:
    ensure_bootstrap_admin(_s, email="admin@test.local", password="test-admin-password")
finally:
    _s.close()
