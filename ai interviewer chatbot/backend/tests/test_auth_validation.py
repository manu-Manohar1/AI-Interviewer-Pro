import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pydantic import ValidationError

# Ensure imports work without real secrets or external database
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("SECRET_KEY", "unit-test-secret-key-not-for-production")
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient

# Avoid opening a real DB engine or requiring pool_size support on SQLite during import
with patch("sqlalchemy.create_engine"):
    from app import schemas
    from app.database import get_db as db_get_db
    from app.deps import get_db as deps_get_db
    from app.main import validation_exception_handler
    from app.routers import auth as auth_router


def _build_test_app() -> FastAPI:
    app = FastAPI()
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.include_router(auth_router.router, prefix="/api/v1")

    def _override_get_db():
        yield None

    app.dependency_overrides[db_get_db] = _override_get_db
    app.dependency_overrides[deps_get_db] = _override_get_db
    return app


def _make_user(email: str = "user@example.com", is_active: bool = True):
    return SimpleNamespace(
        id=1,
        name="Tester",
        email=email,
        college="Test U",
        hashed_password="fake-bcrypt-hash",
        is_active=is_active,
    )


# --- Email validation & normalization ---

def test_valid_email_is_trimmed_and_lowercased():
    user = schemas.UserCreate(
        name="Tester",
        email="  User.Name@Example.COM  ",
        password="validpassword1",
    )
    assert user.email == "user.name@example.com"


@pytest.mark.parametrize(
    "bad_email",
    [
        "",
        "   ",
        "not-an-email",
        "missing-domain@",
        "@missing-local.com",
        "two@@example.com",
        "no-tld@localhost",
    ],
)
def test_invalid_emails_rejected(bad_email):
    with pytest.raises(ValidationError):
        schemas.UserCreate(
            name="Tester",
            email=bad_email,
            password="validpassword1",
        )


# --- Password validation & boundary cases ---

def test_password_exact_min_length_8_accepted():
    user = schemas.UserCreate(
        name="Tester",
        email="user@example.com",
        password="a" * 8,
    )
    assert user.password.get_secret_value() == "a" * 8


def test_password_exact_max_72_bytes_accepted():
    user = schemas.UserCreate(
        name="Tester",
        email="user@example.com",
        password="a" * 72,
    )
    assert len(user.password.get_secret_value().encode("utf-8")) == 72


@pytest.mark.parametrize(
    "bad_password",
    [
        "",
        "        ",  # 8 spaces (whitespace only)
        "short7!",  # 7 chars (below min 8)
        "a" * 73,  # 73 ASCII bytes (above bcrypt limit)
        "é" * 37,  # 74 UTF-8 bytes (37 chars * 2 bytes > 72)
    ],
)
def test_invalid_passwords_rejected(bad_password):
    with pytest.raises(ValidationError):
        schemas.UserCreate(
            name="Tester",
            email="user@example.com",
            password=bad_password,
        )


def test_password_not_exposed_in_register_422_response():
    client = TestClient(_build_test_app())
    secret_input = "tiny!"
    response = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Tester",
            "email": "user@example.com",
            "password": secret_input,
        },
    )
    assert response.status_code == 422
    assert secret_input not in response.text


def test_register_rejects_invalid_email_with_422():
    client = TestClient(_build_test_app())
    response = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Tester",
            "email": "not-an-email",
            "password": "validpassword1",
        },
    )
    assert response.status_code == 422


def test_register_rejects_case_variant_duplicate_email():
    client = TestClient(_build_test_app())
    legacy_user = _make_user(email="Alice@Example.com")

    with (
        patch(
            "app.routers.auth.crud.get_user_by_email_case_insensitive",
            return_value=legacy_user,
        ) as mock_lookup,
        patch("app.routers.auth.crud.create_user") as mock_create,
    ):
        response = client.post(
            "/api/v1/auth/register",
            json={
                "name": "Alice",
                "email": "  ALICE@example.COM  ",
                "password": "validpassword1",
            },
        )

    assert response.status_code == 400
    assert response.json()["detail"] == "Email already registered"
    mock_lookup.assert_called_once()
    assert mock_lookup.call_args[0][1] == "alice@example.com"
    mock_create.assert_not_called()


def test_login_normalizes_email_case_and_whitespace():
    client = TestClient(_build_test_app())

    with (
        patch("app.routers.auth.crud.get_user_by_email", return_value=_make_user()) as mock_get,
        patch("app.routers.auth.crud.verify_password", return_value=True),
    ):
        response = client.post(
            "/api/v1/auth/login",
            data={"username": "  USER@Example.COM  ", "password": "legacy"},
        )

    assert response.status_code == 200
    mock_get.assert_called_once()
    assert mock_get.call_args[0][1] == "user@example.com"


def test_login_falls_back_to_legacy_mixed_case_email():
    client = TestClient(_build_test_app())
    legacy_user = _make_user(email="LegacyUser@Example.com")

    with (
        patch(
            "app.routers.auth.crud.get_user_by_email",
            side_effect=[None, legacy_user],
        ) as mock_get,
        patch("app.routers.auth.crud.verify_password", return_value=True),
    ):
        response = client.post(
            "/api/v1/auth/login",
            data={"username": "LegacyUser@Example.com", "password": "old"},
        )

    assert response.status_code == 200
    assert mock_get.call_count == 2
    assert mock_get.call_args_list[0][0][1] == "legacyuser@example.com"
    assert mock_get.call_args_list[1][0][1] == "LegacyUser@Example.com"
