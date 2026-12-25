import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

# Ensure imports work without real secrets or external database
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("SECRET_KEY", "unit-test-secret-key-not-for-production")
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

from fastapi import FastAPI
from fastapi.testclient import TestClient

# Avoid opening a real DB engine or requiring pool_size support on SQLite during import
with patch("sqlalchemy.create_engine"):
    from app.auth import create_access_token
    from app.database import get_db as db_get_db
    from app.deps import get_db as deps_get_db
    from app.routers import auth as auth_router


def _build_test_app() -> FastAPI:
    app = FastAPI()
    app.include_router(auth_router.router, prefix="/api/v1")

    def _override_get_db():
        yield None

    app.dependency_overrides[db_get_db] = _override_get_db
    app.dependency_overrides[deps_get_db] = _override_get_db
    return app


def _user(is_active: bool = True):
    return SimpleNamespace(
        id=1,
        name="Tester",
        email="tester@example.com",
        college="Test U",
        hashed_password="fake-bcrypt-hash",
        is_active=is_active,
    )


# --- get_current_user via GET /api/v1/auth/me ---

def test_active_user_can_access_protected_route():
    client = TestClient(_build_test_app())
    token = create_access_token({"sub": "tester@example.com"})

    with patch("app.deps.crud.get_user_by_email", return_value=_user(is_active=True)):
        response = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {token}"},
        )

    assert response.status_code == 200
    assert response.json()["email"] == "tester@example.com"


def test_inactive_user_rejected_on_protected_route():
    client = TestClient(_build_test_app())
    token = create_access_token({"sub": "tester@example.com"})

    with patch("app.deps.crud.get_user_by_email", return_value=_user(is_active=False)):
        response = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {token}"},
        )

    assert response.status_code == 403
    assert response.json()["detail"] == "Inactive user"


def test_missing_user_rejected_on_protected_route():
    client = TestClient(_build_test_app())
    token = create_access_token({"sub": "ghost@example.com"})

    with patch("app.deps.crud.get_user_by_email", return_value=None):
        response = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {token}"},
        )

    assert response.status_code == 401
    assert response.json()["detail"] == "Could not validate credentials"


def test_invalid_token_rejected_on_protected_route():
    client = TestClient(_build_test_app())
    response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer not-a-valid-jwt"},
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Could not validate credentials"


# --- POST /api/v1/auth/login ---

def test_active_user_can_login():
    client = TestClient(_build_test_app())

    with (
        patch("app.routers.auth.crud.get_user_by_email", return_value=_user(is_active=True)),
        patch("app.routers.auth.crud.verify_password", return_value=True),
    ):
        response = client.post(
            "/api/v1/auth/login",
            data={"username": "tester@example.com", "password": "correct-password"},
        )

    assert response.status_code == 200
    assert response.json()["token_type"] == "bearer"
    assert "access_token" in response.json()


def test_inactive_user_cannot_login():
    client = TestClient(_build_test_app())

    with (
        patch("app.routers.auth.crud.get_user_by_email", return_value=_user(is_active=False)),
        patch("app.routers.auth.crud.verify_password", return_value=True),
    ):
        response = client.post(
            "/api/v1/auth/login",
            data={"username": "tester@example.com", "password": "correct-password"},
        )

    assert response.status_code == 403
    assert response.json()["detail"] == "Inactive user"


def test_inactive_user_wrong_password_returns_401():
    client = TestClient(_build_test_app())

    with (
        patch("app.routers.auth.crud.get_user_by_email", return_value=_user(is_active=False)),
        patch("app.routers.auth.crud.verify_password", return_value=False),
    ):
        response = client.post(
            "/api/v1/auth/login",
            data={"username": "tester@example.com", "password": "wrong-password"},
        )

    assert response.status_code == 401
    assert response.json()["detail"] == "Incorrect email or password"


def test_missing_user_cannot_login():
    client = TestClient(_build_test_app())

    with patch("app.routers.auth.crud.get_user_by_email", return_value=None):
        response = client.post(
            "/api/v1/auth/login",
            data={"username": "ghost@example.com", "password": "any-password"},
        )

    assert response.status_code == 401
    assert response.json()["detail"] == "Incorrect email or password"
