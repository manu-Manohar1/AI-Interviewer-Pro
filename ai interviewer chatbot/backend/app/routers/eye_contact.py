import asyncio
import cv2
import numpy as np
import logging
import time
from fastapi import APIRouter, Depends, UploadFile, File, HTTPException, status
from app.deps import get_current_user
from app.services.eye_tracker import analyze_frame

logger = logging.getLogger("app.routers.eye_contact")

router = APIRouter(
    prefix="/eye-contact",
    tags=["eye-contact"],
)

MAX_IMAGE_SIZE = 2 * 1024 * 1024  # 2 MB Limit
CHUNK_SIZE = 64 * 1024  # 64 KB


def _decode_and_analyze(contents: bytes) -> dict:
    """CPU-bound OpenCV decode + MediaPipe inference (run off the event loop)."""
    nparr = np.frombuffer(contents, np.uint8)
    frame = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
    del nparr

    if frame is None or frame.size == 0:
        raise ValueError("Invalid image format or corrupted frame payload.")

    try:
        return analyze_frame(frame)
    finally:
        del frame


@router.post("/analyze", dependencies=[Depends(get_current_user)])
async def analyze_eye_contact(file: UploadFile = File(...)):
    """
    Accepts webcam frame snapshot (max 2MB), validates format, and analyzes eye contact.
    """
    start_time = time.time()

    try:
        # 1. Stream-read with hard size cap so oversized payloads cannot exhaust RAM
        try:
            chunks = []
            total_bytes = 0
            while True:
                chunk = await file.read(CHUNK_SIZE)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > MAX_IMAGE_SIZE:
                    raise HTTPException(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        detail="Image frame size exceeds maximum allowed limit of 2 MB.",
                    )
                chunks.append(chunk)
            contents = b"".join(chunks)
        except HTTPException:
            raise
        except Exception:
            logger.error("Failed to read uploaded image frame", exc_info=True)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Could not read uploaded image frame.",
            )

        if not contents:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Empty file uploaded.",
            )

        try:
            result = await asyncio.to_thread(_decode_and_analyze, contents)
            elapsed = time.time() - start_time
            logger.info(f"Eye contact analysis completed in {elapsed:.4f}s")
            return result
        except ValueError as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(e),
            )
        except Exception as e:
            logger.error(f"Eye contact processing failure: {e}", exc_info=True)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Error processing camera frame.",
            )
        finally:
            del contents
    finally:
        await file.close()