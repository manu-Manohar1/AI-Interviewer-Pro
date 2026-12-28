import asyncio
import logging
import os
import tempfile
from pathlib import Path

from dotenv import load_dotenv
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
import groq
from groq import Groq

from app.deps import get_current_user

# Load backend/.env when present without overriding explicit environment variables.
_BACKEND_ENV_PATH = Path(__file__).resolve().parents[2] / ".env"
load_dotenv(dotenv_path=_BACKEND_ENV_PATH, override=False)

logger = logging.getLogger("app.routers.transcribe")

router = APIRouter()

GROQ_WHISPER_MODEL = "whisper-large-v3-turbo"
GROQ_TIMEOUT_SECONDS = 30.0
PLACEHOLDER_API_KEY = "your_key_here"

MAX_AUDIO_SIZE = 10 * 1024 * 1024  # 10 MB Limit
CHUNK_SIZE = 64 * 1024  # 64 KB
# Include .webm because browser MediaRecorder (Chrome/Edge/Firefox) records audio/webm natively.
ALLOWED_AUDIO_EXTENSIONS = {".wav", ".mp3", ".m4a", ".webm"}


class TranscriptionConfigError(RuntimeError):
    """Raised when the Groq speech-to-text API key is missing or unconfigured."""


def _get_groq_api_key() -> str:
    api_key = (os.getenv("GROQ_API_KEY") or "").strip()
    if not api_key or api_key == PLACEHOLDER_API_KEY:
        raise TranscriptionConfigError("GROQ_API_KEY is not configured.")
    return api_key


def get_groq_client() -> Groq:
    api_key = _get_groq_api_key()
    return Groq(
        api_key=api_key,
        timeout=GROQ_TIMEOUT_SECONDS,
        max_retries=0,
    )


def process_audio(file_path: str) -> str:
    with get_groq_client() as client:
        with open(file_path, "rb") as audio_file:
            result = client.audio.transcriptions.create(
                model=GROQ_WHISPER_MODEL,
                file=audio_file,
                response_format="json",
            )
    text = getattr(result, "text", None)
    if text is None and isinstance(result, dict):
        text = result.get("text", "")
    return (text or "").strip()


@router.post("/whisper", dependencies=[Depends(get_current_user)])
async def transcribe_audio(file: UploadFile = File(...)):
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in ALLOWED_AUDIO_EXTENSIONS:
        await file.close()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported audio format.",
        )

    tmp_path = None
    try:
        total_bytes = 0
        with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
            tmp_path = tmp.name
            while True:
                chunk = await file.read(CHUNK_SIZE)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > MAX_AUDIO_SIZE:
                    raise HTTPException(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        detail="Audio file size exceeds maximum limit of 10 MB.",
                    )
                tmp.write(chunk)

        if total_bytes == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Empty audio file uploaded.",
            )

        transcription = await asyncio.to_thread(process_audio, tmp_path)
        return {"transcription": transcription}
    except HTTPException:
        raise
    except TranscriptionConfigError:
        logger.error("Groq transcription is unavailable: API key is not configured.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Transcription service is not configured.",
        )
    except groq.AuthenticationError:
        # Return 502 instead of 401 so the frontend does not mistake an upstream
        # provider auth error for an expired user JWT session.
        logger.error("Groq transcription authentication failed.")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Transcription service authentication failed.",
        )
    except groq.RateLimitError:
        logger.warning("Groq transcription rate limit exceeded.")
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Transcription rate limit exceeded. Please try again shortly.",
        )
    except groq.APITimeoutError:
        logger.warning("Groq transcription request timed out.")
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Transcription request timed out. Please try again.",
        )
    except groq.APIConnectionError:
        logger.error("Failed to connect to Groq transcription service.")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unable to reach transcription service.",
        )
    except groq.APIStatusError as exc:
        logger.error("Groq transcription API error (status=%s).", exc.status_code)
        if exc.status_code == status.HTTP_400_BAD_REQUEST:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid audio file.",
            )
        if exc.status_code == status.HTTP_413_REQUEST_ENTITY_TOO_LARGE:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="Audio file size exceeds maximum limit of 10 MB.",
            )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Transcription provider error.",
        )
    except groq.GroqError as exc:
        logger.error("Groq SDK error (%s).", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Transcription provider error.",
        )
    except Exception:
        logger.error("Audio transcription failed", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Transcription failed.",
        )
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                logger.warning("Failed to remove temporary audio file")
        await file.close()
