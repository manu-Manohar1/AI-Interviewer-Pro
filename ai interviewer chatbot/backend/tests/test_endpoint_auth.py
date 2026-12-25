import io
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
    from app.deps import get_db
    from app.routers import eye_contact, transcribe


def _build_test_app() -> FastAPI:
    app = FastAPI()
    app.include_router(transcribe.router, prefix="/api/v1")
    app.include_router(eye_contact.router, prefix="/api/v1")

    def _override_get_db():
        yield None

    app.dependency_overrides[get_db] = _override_get_db
    return app


def _dummy_audio_file():
    return {"file": ("sample.wav", io.BytesIO(b"RIFF0000WAVEfmt "), "audio/wav")}


def _dummy_image_file():
    # Minimal valid 1x1 PNG bytes
    png_bytes = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
        b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    return {"file": ("frame.png", io.BytesIO(png_bytes), "image/png")}


def _fake_user():
    return SimpleNamespace(id=1, email="tester@example.com", is_active=True)


# --- POST /api/v1/whisper ---

def test_whisper_requires_auth_missing_token():
    client = TestClient(_build_test_app())
    response = client.post("/api/v1/whisper", files=_dummy_audio_file())
    assert response.status_code in (401, 403)


def test_whisper_rejects_invalid_token():
    client = TestClient(_build_test_app())
    response = client.post(
        "/api/v1/whisper",
        headers={"Authorization": "Bearer not-a-valid-jwt"},
        files=_dummy_audio_file(),
    )
    assert response.status_code == 401


def test_whisper_accepts_valid_token():
    client = TestClient(_build_test_app())
    token = create_access_token({"sub": "tester@example.com"})

    with (
        patch("app.deps.crud.get_user_by_email", return_value=_fake_user()),
        patch("app.routers.transcribe.process_audio", return_value="hello world"),
    ):
        response = client.post(
            "/api/v1/whisper",
            headers={"Authorization": f"Bearer {token}"},
            files=_dummy_audio_file(),
        )

    assert response.status_code == 200
    assert response.json() == {"transcription": "hello world"}


# --- POST /api/v1/eye-contact/analyze ---

def test_eye_contact_requires_auth_missing_token():
    client = TestClient(_build_test_app())
    response = client.post("/api/v1/eye-contact/analyze", files=_dummy_image_file())
    assert response.status_code in (401, 403)


def test_eye_contact_rejects_invalid_token():
    client = TestClient(_build_test_app())
    response = client.post(
        "/api/v1/eye-contact/analyze",
        headers={"Authorization": "Bearer not-a-valid-jwt"},
        files=_dummy_image_file(),
    )
    assert response.status_code == 401


def test_eye_contact_accepts_valid_token():
    client = TestClient(_build_test_app())
    token = create_access_token({"sub": "tester@example.com"})

    with (
        patch("app.deps.crud.get_user_by_email", return_value=_fake_user()),
        patch(
            "app.routers.eye_contact.analyze_frame",
            return_value={"eye_contact": True, "score": 100},
        ),
    ):
        response = client.post(
            "/api/v1/eye-contact/analyze",
            headers={"Authorization": f"Bearer {token}"},
            files=_dummy_image_file(),
        )

    assert response.status_code == 200
    assert response.json() == {"eye_contact": True, "score": 100}
