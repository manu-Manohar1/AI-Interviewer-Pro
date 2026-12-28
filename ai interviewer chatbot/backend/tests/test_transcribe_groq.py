import io
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import groq
import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("SECRET_KEY", "unit-test-secret-key-not-for-production")
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

from fastapi import FastAPI
from fastapi.testclient import TestClient

with patch("sqlalchemy.create_engine"):
    from app.auth import create_access_token
    from app.deps import get_db
    from app.routers import transcribe


def _build_test_app() -> FastAPI:
    app = FastAPI()
    app.include_router(transcribe.router, prefix="/api/v1")

    def _override_get_db():
        yield None

    app.dependency_overrides[get_db] = _override_get_db
    return app


def _auth_header() -> dict[str, str]:
    token = create_access_token({"sub": "tester@example.com"})
    return {"Authorization": f"Bearer {token}"}


def _fake_user():
    return SimpleNamespace(id=1, email="tester@example.com", is_active=True)


def _mock_groq_request() -> httpx.Request:
    return httpx.Request("POST", "https://api.groq.com/openai/v1/audio/transcriptions")


def _mock_groq_response(status_code: int, message: str = "error") -> httpx.Response:
    return httpx.Response(
        status_code=status_code,
        json={"error": {"message": message}},
        request=_mock_groq_request(),
    )


def _mock_client_returning(result):
    client = MagicMock()
    client.__enter__.return_value = client
    client.audio.transcriptions.create.return_value = result
    return client


def _mock_client_raising(exc):
    client = MagicMock()
    client.__enter__.return_value = client
    client.audio.transcriptions.create.side_effect = exc
    return client


# --- Successful transcription & response contract ---

def test_groq_transcription_success_webm(tmp_path, monkeypatch):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    monkeypatch.setenv("GROQ_API_KEY", "gsk_fake_test_key_never_real")
    mock_client = _mock_client_returning(SimpleNamespace(text="  Hello Groq world  "))
    client = TestClient(_build_test_app())

    with (
        patch("app.deps.crud.get_user_by_email", return_value=_fake_user()),
        patch("app.routers.transcribe.Groq", return_value=mock_client) as mock_groq_cls,
    ):
        response = client.post(
            "/api/v1/whisper",
            headers=_auth_header(),
            files={"file": ("answer.webm", io.BytesIO(b"webm-audio-data"), "audio/webm")},
        )

    assert response.status_code == 200
    assert response.json() == {"transcription": "Hello Groq world"}
    assert list(response.json().keys()) == ["transcription"]

    mock_groq_cls.assert_called_once_with(
        api_key="gsk_fake_test_key_never_real",
        timeout=transcribe.GROQ_TIMEOUT_SECONDS,
        max_retries=0,
    )
    call_kwargs = mock_client.audio.transcriptions.create.call_args.kwargs
    assert call_kwargs["model"] == "whisper-large-v3-turbo"
    assert call_kwargs["response_format"] == "json"
    assert call_kwargs["file"].name.endswith(".webm")
    mock_client.__enter__.assert_called_once()
    mock_client.__exit__.assert_called_once()
    assert list(tmp_path.iterdir()) == []


def test_groq_transcription_handles_dict_response(tmp_path, monkeypatch):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    monkeypatch.setenv("GROQ_API_KEY", "gsk_fake_test_key_never_real")
    mock_client = _mock_client_returning({"text": "Dict transcription"})
    client = TestClient(_build_test_app())

    with (
        patch("app.deps.crud.get_user_by_email", return_value=_fake_user()),
        patch("app.routers.transcribe.Groq", return_value=mock_client),
    ):
        response = client.post(
            "/api/v1/whisper",
            headers=_auth_header(),
            files={"file": ("sample.wav", io.BytesIO(b"RIFF0000WAVEfmt "), "audio/wav")},
        )

    assert response.status_code == 200
    assert response.json() == {"transcription": "Dict transcription"}
    assert list(tmp_path.iterdir()) == []


def test_groq_transcription_empty_text_returns_empty_string(tmp_path, monkeypatch):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    monkeypatch.setenv("GROQ_API_KEY", "gsk_fake_test_key_never_real")
    mock_client = _mock_client_returning(SimpleNamespace(text=None))
    client = TestClient(_build_test_app())

    with (
        patch("app.deps.crud.get_user_by_email", return_value=_fake_user()),
        patch("app.routers.transcribe.Groq", return_value=mock_client),
    ):
        response = client.post(
            "/api/v1/whisper",
            headers=_auth_header(),
            files={"file": ("silent.m4a", io.BytesIO(b"m4adata"), "audio/mp4")},
        )

    assert response.status_code == 200
    assert response.json() == {"transcription": ""}
    assert list(tmp_path.iterdir()) == []


# --- Missing / placeholder API key ---

@pytest.mark.parametrize("bad_key", [None, "", "   ", "your_key_here"])
def test_groq_missing_or_placeholder_api_key(tmp_path, monkeypatch, bad_key):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    if bad_key is None:
        monkeypatch.delenv("GROQ_API_KEY", raising=False)
    else:
        monkeypatch.setenv("GROQ_API_KEY", bad_key)
    client = TestClient(_build_test_app())

    with (
        patch("app.deps.crud.get_user_by_email", return_value=_fake_user()),
        patch("app.routers.transcribe.Groq") as mock_groq_cls,
    ):
        response = client.post(
            "/api/v1/whisper",
            headers=_auth_header(),
            files={"file": ("answer.webm", io.BytesIO(b"webmbytes"), "audio/webm")},
        )

    assert response.status_code == 503
    assert response.json() == {"detail": "Transcription service is not configured."}
    mock_groq_cls.assert_not_called()
    assert list(tmp_path.iterdir()) == []


# --- Invalid audio ---

@pytest.mark.parametrize(
    "filename,payload",
    [
        ("clip.ogg", b"oggdata"),
        ("noext", b"rawdata"),
        ("empty.webm", b""),
    ],
)
def test_groq_rejects_invalid_local_audio(tmp_path, monkeypatch, filename, payload):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    monkeypatch.setenv("GROQ_API_KEY", "gsk_fake_test_key_never_real")
    client = TestClient(_build_test_app())

    with (
        patch("app.deps.crud.get_user_by_email", return_value=_fake_user()),
        patch("app.routers.transcribe.Groq") as mock_groq_cls,
    ):
        response = client.post(
            "/api/v1/whisper",
            headers=_auth_header(),
            files={"file": (filename, io.BytesIO(payload), "application/octet-stream")},
        )

    assert response.status_code == 400
    mock_groq_cls.assert_not_called()
    assert list(tmp_path.iterdir()) == []


def test_groq_handles_provider_invalid_audio_400(tmp_path, monkeypatch):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    monkeypatch.setenv("GROQ_API_KEY", "gsk_fake_test_key_never_real")
    exc = groq.BadRequestError(
        message="Invalid audio file contents",
        response=_mock_groq_response(400, "Invalid audio file contents"),
        body={"error": {"message": "Invalid audio file contents"}},
    )
    mock_client = _mock_client_raising(exc)
    client = TestClient(_build_test_app())

    with (
        patch("app.deps.crud.get_user_by_email", return_value=_fake_user()),
        patch("app.routers.transcribe.Groq", return_value=mock_client),
    ):
        response = client.post(
            "/api/v1/whisper",
            headers=_auth_header(),
            files={"file": ("corrupt.webm", io.BytesIO(b"not-valid-webm"), "audio/webm")},
        )

    assert response.status_code == 400
    assert response.json() == {"detail": "Invalid audio file."}
    assert list(tmp_path.iterdir()) == []


# --- Provider errors (auth, rate limit, timeout, connection, 5xx) ---

def test_groq_authentication_failure_is_sanitized(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    secret = "gsk_fake_secret_must_not_leak"
    monkeypatch.setenv("GROQ_API_KEY", secret)
    exc = groq.AuthenticationError(
        message=f"Invalid API Key: {secret}",
        response=_mock_groq_response(401, f"Invalid API Key: {secret}"),
        body={"error": {"message": f"Invalid API Key: {secret}"}},
    )
    mock_client = _mock_client_raising(exc)
    client = TestClient(_build_test_app())

    with (
        patch("app.deps.crud.get_user_by_email", return_value=_fake_user()),
        patch("app.routers.transcribe.Groq", return_value=mock_client),
    ):
        response = client.post(
            "/api/v1/whisper",
            headers=_auth_header(),
            files={"file": ("answer.webm", io.BytesIO(b"webmbytes"), "audio/webm")},
        )

    assert response.status_code == 502
    assert response.json() == {"detail": "Transcription service authentication failed."}
    assert secret not in response.text
    assert secret not in caplog.text
    assert list(tmp_path.iterdir()) == []


def test_groq_rate_limit_handling(tmp_path, monkeypatch):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    monkeypatch.setenv("GROQ_API_KEY", "gsk_fake_test_key_never_real")
    exc = groq.RateLimitError(
        message="Rate limit exceeded",
        response=_mock_groq_response(429, "Rate limit exceeded"),
        body={"error": {"message": "Rate limit exceeded"}},
    )
    mock_client = _mock_client_raising(exc)
    client = TestClient(_build_test_app())

    with (
        patch("app.deps.crud.get_user_by_email", return_value=_fake_user()),
        patch("app.routers.transcribe.Groq", return_value=mock_client),
    ):
        response = client.post(
            "/api/v1/whisper",
            headers=_auth_header(),
            files={"file": ("answer.webm", io.BytesIO(b"webmbytes"), "audio/webm")},
        )

    assert response.status_code == 429
    assert response.json() == {
        "detail": "Transcription rate limit exceeded. Please try again shortly."
    }
    assert list(tmp_path.iterdir()) == []


def test_groq_timeout_handling(tmp_path, monkeypatch):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    monkeypatch.setenv("GROQ_API_KEY", "gsk_fake_test_key_never_real")
    exc = groq.APITimeoutError(request=_mock_groq_request())
    mock_client = _mock_client_raising(exc)
    client = TestClient(_build_test_app())

    with (
        patch("app.deps.crud.get_user_by_email", return_value=_fake_user()),
        patch("app.routers.transcribe.Groq", return_value=mock_client),
    ):
        response = client.post(
            "/api/v1/whisper",
            headers=_auth_header(),
            files={"file": ("answer.webm", io.BytesIO(b"webmbytes"), "audio/webm")},
        )

    assert response.status_code == 504
    assert response.json() == {
        "detail": "Transcription request timed out. Please try again."
    }
    assert list(tmp_path.iterdir()) == []


def test_groq_connection_error_handling(tmp_path, monkeypatch):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    monkeypatch.setenv("GROQ_API_KEY", "gsk_fake_test_key_never_real")
    exc = groq.APIConnectionError(request=_mock_groq_request())
    mock_client = _mock_client_raising(exc)
    client = TestClient(_build_test_app())

    with (
        patch("app.deps.crud.get_user_by_email", return_value=_fake_user()),
        patch("app.routers.transcribe.Groq", return_value=mock_client),
    ):
        response = client.post(
            "/api/v1/whisper",
            headers=_auth_header(),
            files={"file": ("answer.webm", io.BytesIO(b"webmbytes"), "audio/webm")},
        )

    assert response.status_code == 502
    assert response.json() == {"detail": "Unable to reach transcription service."}
    assert list(tmp_path.iterdir()) == []


def test_groq_server_error_handling(tmp_path, monkeypatch):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    monkeypatch.setenv("GROQ_API_KEY", "gsk_fake_test_key_never_real")
    exc = groq.InternalServerError(
        message="Upstream failure",
        response=_mock_groq_response(500, "Upstream failure"),
        body={"error": {"message": "Upstream failure"}},
    )
    mock_client = _mock_client_raising(exc)
    client = TestClient(_build_test_app())

    with (
        patch("app.deps.crud.get_user_by_email", return_value=_fake_user()),
        patch("app.routers.transcribe.Groq", return_value=mock_client),
    ):
        response = client.post(
            "/api/v1/whisper",
            headers=_auth_header(),
            files={"file": ("answer.webm", io.BytesIO(b"webmbytes"), "audio/webm")},
        )

    assert response.status_code == 502
    assert response.json() == {"detail": "Transcription provider error."}
    mock_client.__exit__.assert_called_once()
    assert list(tmp_path.iterdir()) == []


def test_groq_client_closes_on_success_and_error(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_fake_test_key_never_real")
    audio_path = tmp_path / "sample.webm"
    audio_path.write_bytes(b"webm-audio-data")

    real_client = groq.Groq(api_key="gsk_fake_test_key_never_real", max_retries=0)
    with (
        patch("app.routers.transcribe.get_groq_client", return_value=real_client),
        patch.object(
            real_client.audio.transcriptions,
            "create",
            return_value=SimpleNamespace(text="closed cleanly"),
        ),
        patch.object(real_client, "close", wraps=real_client.close) as mock_close,
    ):
        assert transcribe.process_audio(str(audio_path)) == "closed cleanly"
    mock_close.assert_called_once()

    failing_client = groq.Groq(api_key="gsk_fake_test_key_never_real", max_retries=0)
    with (
        patch("app.routers.transcribe.get_groq_client", return_value=failing_client),
        patch.object(
            failing_client.audio.transcriptions,
            "create",
            side_effect=groq.APITimeoutError(request=_mock_groq_request()),
        ),
        patch.object(failing_client, "close", wraps=failing_client.close) as mock_close_err,
    ):
        with pytest.raises(groq.APITimeoutError):
            transcribe.process_audio(str(audio_path))
    mock_close_err.assert_called_once()


def test_whisper_endpoint_still_requires_authentication():
    client = TestClient(_build_test_app())
    missing = client.post(
        "/api/v1/whisper",
        files={"file": ("answer.webm", io.BytesIO(b"webmbytes"), "audio/webm")},
    )
    invalid = client.post(
        "/api/v1/whisper",
        headers={"Authorization": "Bearer invalid-token"},
        files={"file": ("answer.webm", io.BytesIO(b"webmbytes"), "audio/webm")},
    )
    assert missing.status_code in (401, 403)
    assert invalid.status_code == 401
