import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("SECRET_KEY", "unit-test-secret-key-not-for-production")
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

from fastapi import FastAPI
from fastapi.testclient import TestClient

with patch("sqlalchemy.create_engine"):
    from app.auth import create_access_token
    from app.deps import get_db as deps_get_db
    from app.routers import report as report_router


def _build_test_app(fake_db=None) -> FastAPI:
    app = FastAPI()
    app.include_router(report_router.router, prefix="/api/v1")

    def _override_db():
        yield fake_db

    app.dependency_overrides[report_router.get_db] = _override_db
    app.dependency_overrides[deps_get_db] = _override_db
    return app


def _auth_header():
    token = create_access_token({"sub": "tester@example.com"})
    return {"Authorization": f"Bearer {token}"}


def _fake_user():
    return SimpleNamespace(id=10, name="Tester", email="tester@example.com", is_active=True)


def test_session_report_requires_auth():
    client = TestClient(_build_test_app())
    response = client.get("/api/v1/report/session/5")
    assert response.status_code in (401, 403)


def test_session_report_returns_404_when_missing_or_unowned():
    fake_db = MagicMock()
    fake_db.query.return_value.filter.return_value.first.return_value = None
    client = TestClient(_build_test_app(fake_db))

    with patch("app.deps.crud.get_user_by_email", return_value=_fake_user()):
        response = client.get("/api/v1/report/session/999", headers=_auth_header())

    assert response.status_code == 404
    assert response.json()["detail"] == "Interview session not found"


def test_session_report_returns_pdf_for_owner():
    fake_session = SimpleNamespace(
        id=5,
        user_id=10,
        role="Backend Developer",
        created_at=datetime(2026, 7, 5, tzinfo=timezone.utc),
    )
    fake_result = SimpleNamespace(
        id=101,
        session_id=5,
        user_id=10,
        question="Explain REST",
        answer="Stateless APIs",
        technical_score=8.0,
        communication_score=7.5,
        confidence_score=7.0,
        relevance_score=8.5,
        grammar_score=8.0,
        overall_score=7.8,
        feedback_text="Good answer",
    )

    fake_db = MagicMock()
    fake_db.query.return_value.filter.return_value.first.return_value = fake_session
    fake_db.query.return_value.filter.return_value.order_by.return_value.all.return_value = [fake_result]

    client = TestClient(_build_test_app(fake_db))

    with (
        patch("app.deps.crud.get_user_by_email", return_value=_fake_user()),
        patch("app.routers.report.build_session_report_pdf", return_value=b"%PDF-1.4 fake"),
    ):
        response = client.get("/api/v1/report/session/5", headers=_auth_header())

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert "Session_Report_5.pdf" in response.headers["content-disposition"]
    assert response.content.startswith(b"%PDF")
