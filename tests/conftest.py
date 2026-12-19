"""Pytest fixtures providing a clean isolated SQLite database and document vault per test."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_TEST_TMP = Path(tempfile.mkdtemp(prefix="compliance_saas_test_"))
_TEST_DB = _TEST_TMP / "test_compliance.db"
_TEST_DOCS = _TEST_TMP / "docs"
_TEST_DOCS.mkdir(parents=True, exist_ok=True)

os.environ["DATABASE_URL"] = f"sqlite:///{_TEST_DB.as_posix()}"
os.environ["STORAGE_ROOT"] = str(_TEST_DOCS)
os.environ["SCHEDULER_ENABLED"] = "false"
os.environ["SEED_DEMO_DATA"] = "true"
os.environ["SMTP_HOST"] = ""

from app.database import Base, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.security import clear_login_failures  # noqa: E402


@pytest.fixture()
def client():
    """Provide a FastAPI TestClient with a freshly initialized & seeded database per test."""
    clear_login_failures()
    if _TEST_DOCS.exists():
        shutil.rmtree(_TEST_DOCS, ignore_errors=True)
    _TEST_DOCS.mkdir(parents=True, exist_ok=True)

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)

    with TestClient(app) as tc:
        yield tc
