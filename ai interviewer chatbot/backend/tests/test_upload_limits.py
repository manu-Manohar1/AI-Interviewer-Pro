import io
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("SECRET_KEY", "unit-test-secret-key-not-for-production")
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

from fastapi import FastAPI
from fastapi.testclient import TestClient

with patch("sqlalchemy.create_engine"):
    from app.auth import create_access_token
    from app.deps import get_db
    from app.routers import eye_contact, resume, transcribe


def _build_test_app() -> FastAPI:
    app = FastAPI()
    app.include_router(transcribe.router, prefix="/api/v1")
    app.include_router(resume.router, prefix="/api/v1")
    app.include_router(eye_contact.router, prefix="/api/v1")

    def _override_get_db():
        yield None

    app.dependency_overrides[get_db] = _override_get_db
    return app


def _auth_header():
    token = create_access_token({"sub": "tester@example.com"})
    return {"Authorization": f"Bearer {token}"}


def _fake_user():
    return SimpleNamespace(id=1, email="tester@example.com", is_active=True)


# --- Audio upload (/api/v1/whisper) ---

@pytest.mark.parametrize("filename", ["noext", "clip.ogg", "clip.exe"])
def test_whisper_rejects_missing_or_unsupported_extension(filename):
    client = TestClient(_build_test_app())

    with (
        patch("app.deps.crud.get_user_by_email", return_value=_fake_user()),
        patch("app.routers.transcribe.process_audio") as mock_process,
    ):
        response = client.post(
            "/api/v1/whisper",
            headers=_auth_header(),
            files={"file": (filename, io.BytesIO(b"data"), "application/octet-stream")},
        )

    assert response.status_code == 400
    assert response.json()["detail"] == "Unsupported audio format."
    mock_process.assert_not_called()


def test_whisper_accepts_webm_audio(tmp_path, monkeypatch):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    client = TestClient(_build_test_app())

    with (
        patch("app.deps.crud.get_user_by_email", return_value=_fake_user()),
        patch("app.routers.transcribe.process_audio", return_value="webm ok") as mock_process,
    ):
        response = client.post(
            "/api/v1/whisper",
            headers=_auth_header(),
            files={"file": ("answer.webm", io.BytesIO(b"webmbytes"), "audio/webm")},
        )

    assert response.status_code == 200
    assert response.json() == {"transcription": "webm ok"}
    mock_process.assert_called_once()
    assert list(tmp_path.iterdir()) == []


def test_whisper_accepts_exact_max_size_and_cleans_temp_file(tmp_path, monkeypatch):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    client = TestClient(_build_test_app())
    exact = b"0" * transcribe.MAX_AUDIO_SIZE

    with (
        patch("app.deps.crud.get_user_by_email", return_value=_fake_user()),
        patch("app.routers.transcribe.process_audio", return_value="ok") as mock_process,
    ):
        response = client.post(
            "/api/v1/whisper",
            headers=_auth_header(),
            files={"file": ("exact.wav", io.BytesIO(exact), "audio/wav")},
        )

    assert response.status_code == 200
    assert response.json() == {"transcription": "ok"}
    mock_process.assert_called_once()
    assert list(tmp_path.iterdir()) == []


def test_whisper_rejects_oversized_audio_and_cleans_temp_file(tmp_path, monkeypatch):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    client = TestClient(_build_test_app())
    oversized = b"0" * (transcribe.MAX_AUDIO_SIZE + 1)

    with (
        patch("app.deps.crud.get_user_by_email", return_value=_fake_user()),
        patch("app.routers.transcribe.process_audio") as mock_process,
    ):
        response = client.post(
            "/api/v1/whisper",
            headers=_auth_header(),
            files={"file": ("big.wav", io.BytesIO(oversized), "audio/wav")},
        )

    assert response.status_code == 413
    mock_process.assert_not_called()
    assert list(tmp_path.iterdir()) == []


def test_whisper_cleans_temp_file_on_processing_error(tmp_path, monkeypatch):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    client = TestClient(_build_test_app())

    with (
        patch("app.deps.crud.get_user_by_email", return_value=_fake_user()),
        patch("app.routers.transcribe.process_audio", side_effect=RuntimeError("boom")),
    ):
        response = client.post(
            "/api/v1/whisper",
            headers=_auth_header(),
            files={"file": ("sample.MP3", io.BytesIO(b"ID3data"), "audio/mpeg")},
        )

    assert response.status_code == 500
    assert response.json()["detail"] == "Transcription failed."
    assert list(tmp_path.iterdir()) == []


def test_whisper_rejects_empty_audio_and_cleans_temp_file(tmp_path, monkeypatch):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    client = TestClient(_build_test_app())

    with (
        patch("app.deps.crud.get_user_by_email", return_value=_fake_user()),
        patch("app.routers.transcribe.process_audio") as mock_process,
    ):
        response = client.post(
            "/api/v1/whisper",
            headers=_auth_header(),
            files={"file": ("empty.wav", io.BytesIO(b""), "audio/wav")},
        )

    assert response.status_code == 400
    mock_process.assert_not_called()
    assert list(tmp_path.iterdir()) == []


# --- Resume upload (/api/v1/resume/analyze) ---

def test_resume_accepts_exact_max_size():
    client = TestClient(_build_test_app())
    exact = b"0" * resume.MAX_RESUME_SIZE

    with (
        patch("app.deps.crud.get_user_by_email", return_value=_fake_user()),
        patch("app.routers.resume._extract_text", return_value="Python developer") as mock_extract,
        patch(
            "app.routers.resume.run_resume_analysis",
            return_value={
                "overall_score": 50,
                "ats_score": 50,
                "strengths": [],
                "weaknesses": [],
                "missing_skills": [],
                "recommendations": [],
                "skills_found": ["python"],
                "projects_detected": 0,
                "certifications_detected": 0,
            },
        ),
    ):
        response = client.post(
            "/api/v1/resume/analyze",
            headers=_auth_header(),
            files={"resume": ("exact.pdf", io.BytesIO(exact), "application/pdf")},
        )

    assert response.status_code == 200
    mock_extract.assert_called_once()


def test_resume_rejects_oversized_file():
    client = TestClient(_build_test_app())
    oversized = b"0" * (resume.MAX_RESUME_SIZE + 1)

    with (
        patch("app.deps.crud.get_user_by_email", return_value=_fake_user()),
        patch("app.routers.resume._extract_text") as mock_extract,
    ):
        response = client.post(
            "/api/v1/resume/analyze",
            headers=_auth_header(),
            files={"resume": ("big.pdf", io.BytesIO(oversized), "application/pdf")},
        )

    assert response.status_code == 413
    mock_extract.assert_not_called()


def test_resume_rejects_empty_file():
    client = TestClient(_build_test_app())

    with (
        patch("app.deps.crud.get_user_by_email", return_value=_fake_user()),
        patch("app.routers.resume._extract_text") as mock_extract,
    ):
        response = client.post(
            "/api/v1/resume/analyze",
            headers=_auth_header(),
            files={"resume": ("empty.pdf", io.BytesIO(b""), "application/pdf")},
        )

    assert response.status_code == 400
    mock_extract.assert_not_called()


# --- Image upload (/api/v1/eye-contact/analyze) ---

def test_eye_contact_accepts_exact_max_size():
    client = TestClient(_build_test_app())
    exact = b"0" * eye_contact.MAX_IMAGE_SIZE

    with (
        patch("app.deps.crud.get_user_by_email", return_value=_fake_user()),
        patch("app.routers.eye_contact.cv2.imdecode", return_value=SimpleNamespace(size=3)) as mock_decode,
        patch(
            "app.routers.eye_contact.analyze_frame",
            return_value={"eye_contact": True, "score": 100},
        ) as mock_analyze,
    ):
        response = client.post(
            "/api/v1/eye-contact/analyze",
            headers=_auth_header(),
            files={"file": ("exact.png", io.BytesIO(exact), "image/png")},
        )

    assert response.status_code == 200
    mock_decode.assert_called_once()
    mock_analyze.assert_called_once()


def test_eye_contact_rejects_oversized_image():
    client = TestClient(_build_test_app())
    oversized = b"0" * (eye_contact.MAX_IMAGE_SIZE + 1)

    with (
        patch("app.deps.crud.get_user_by_email", return_value=_fake_user()),
        patch("app.routers.eye_contact.analyze_frame") as mock_analyze,
    ):
        response = client.post(
            "/api/v1/eye-contact/analyze",
            headers=_auth_header(),
            files={"file": ("big.png", io.BytesIO(oversized), "image/png")},
        )

    assert response.status_code == 413
    mock_analyze.assert_not_called()


def test_eye_contact_rejects_empty_image():
    client = TestClient(_build_test_app())

    with (
        patch("app.deps.crud.get_user_by_email", return_value=_fake_user()),
        patch("app.routers.eye_contact.analyze_frame") as mock_analyze,
    ):
        response = client.post(
            "/api/v1/eye-contact/analyze",
            headers=_auth_header(),
            files={"file": ("empty.png", io.BytesIO(b""), "image/png")},
        )

    assert response.status_code == 400
    mock_analyze.assert_not_called()
