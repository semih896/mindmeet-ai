"""Pytest ortak yapılandırması — gerçek PostgreSQL 18 + FORCE RLS veritabanına karşı çalışır."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
API_DIR = ROOT / "services" / "api"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from app.main import app  # noqa: E402
from app.security import reset_rate_limits  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_rate_limits():
    reset_rate_limits()
    yield


@pytest.fixture()
def client() -> TestClient:
    with TestClient(app) as c:
        yield c
