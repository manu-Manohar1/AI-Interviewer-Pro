import asyncio
import logging
import os
import tempfile
import threading
from fastapi import APIRouter, Depends, UploadFile, File, HTTPException, status

from app.deps import get_current_user

logger = logging.getLogger("app.routers.transcribe")

router = APIRouter()
_whisper_model = None
# Prevent concurrent first-request double-loading and concurrent inference OOM
# on Render's 512 MB tier.
_whisper_lock = threading.Lock()

ALLOWED_WHISPER_MODELS = {"tiny", "tiny.en", "base", "base.en"}


def _resolve_whisper_model_name(raw_name: str) -> str:
    candidate = (raw_name or "").strip().lower()
    if candidate in ALLOWED_WHISPER_MODELS:
        return candidate
    logger.warning(
        "Invalid WHISPER_MODEL=%r; falling back to 'tiny'. Allowed values: %s",
        raw_name,
        sorted(ALLOWED_WHISPER_MODELS),
    )
    return "tiny"


WHISPER_MODEL_NAME = _resolve_whisper_model_name(os.getenv("WHISPER_MODEL", "tiny"))
MAX_AUDIO_SIZE = 10 * 1024 * 1024  # 10 MB Limit
CHUNK_SIZE = 64 * 1024  # 64 KB
# Include .webm because browser MediaRecorder (Chrome/Edge/Firefox) records audio/webm natively.
ALLOWED_AUDIO_EXTENSIONS = {".wav", ".mp3", ".m4a", ".webm"}


def get_whisper_model():
    global _whisper_model
    if _whisper_model is None:
        with _whisper_lock:
            if _whisper_model is None:
                # Lazy import keeps torch + whisper out of startup RSS
                import whisper

                logger.info(f"Loading Whisper model '{WHISPER_MODEL_NAME}'...")
                _whisper_model = whisper.load_model(WHISPER_MODEL_NAME)
    return _whisper_model


def process_audio(file_path: str) -> str:
    model = get_whisper_model()
    with _whisper_lock:
        result = model.transcribe(file_path, fp16=False)
    return result.get("text", "")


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
