import logging
import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse

# Import all application routers
from app.routers import (
    auth,
    session,
    resume,
    transcribe,
    interview,
    questions,
    eye_contact,
    dashboard,
    profile,
    report,
    analytics,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("app.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Application starting up...")

    # NOTE: We deliberately do NOT preload the Whisper model here.
    # It was tried (eager-load at boot) to avoid a slow first
    # transcription request, but on Render's 512Mi tier the combined
    # memory of FastAPI + torch + the mediapipe/opencv import chain
    # (from eye_contact.py) plus the loaded Whisper model crosses the
    # memory limit during startup, and the whole service gets OOM-killed
    # before it can bind a port -- a full outage, which is worse than a
    # few extra seconds on someone's first recorded answer. Whisper loads
    # lazily on first use in transcribe.py's get_model() instead.
    yield
    logger.info("Application shutting down...")


app = FastAPI(
    title="AI Interviewer Pro API",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(GZipMiddleware, minimum_size=1000)

# CORS configuration. Reads a comma-separated list of allowed origins from
# CORS_ORIGINS (e.g. "https://your-app.vercel.app,http://localhost:3000").
# Trailing slashes are stripped so values match browser Origin headers.
# Wildcard "*" is never paired with allow_credentials=True.
def _parse_cors_settings(raw_origins: str) -> tuple[list[str], bool]:
    origins = [o.strip().rstrip("/") for o in raw_origins.split(",") if o.strip()]
    if not origins or "*" in origins:
        return ["*"], False
    return origins, True


_allowed_origins, _allow_credentials = _parse_cors_settings(os.getenv("CORS_ORIGINS", ""))
if not _allow_credentials:
    logger.warning(
        "CORS_ORIGINS is unset or contains '*'. Allowing wildcard origin without credentials; "
        "set CORS_ORIGINS to your exact frontend origin(s) in production."
    )

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_credentials=_allow_credentials,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
)

# Register all API endpoints under /api/v1
app.include_router(auth.router, prefix="/api/v1")
app.include_router(session.router, prefix="/api/v1")
app.include_router(resume.router, prefix="/api/v1")
app.include_router(transcribe.router, prefix="/api/v1")
app.include_router(interview.router, prefix="/api/v1")
app.include_router(questions.router, prefix="/api/v1")
app.include_router(eye_contact.router, prefix="/api/v1")
app.include_router(dashboard.router, prefix="/api/v1")
app.include_router(profile.router, prefix="/api/v1")
app.include_router(report.router, prefix="/api/v1")
app.include_router(analytics.router, prefix="/api/v1")


@app.get("/health", tags=["Health"])
async def health_check():
    return {
        "status": "healthy",
        "service": "AI Interviewer Pro Backend",
        "version": "2.0.0",
    }


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """Strip echoed 'input' values for any password field errors (e.g. non-string payloads)."""
    sanitized = []
    for err in exc.errors():
        cleaned = dict(err)
        loc = cleaned.get("loc", ())
        if any(str(part).lower() == "password" for part in loc):
            cleaned.pop("input", None)
        sanitized.append(cleaned)
    return JSONResponse(
        status_code=422,
        content={"detail": jsonable_encoder(sanitized)},
    )


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error(f"Unhandled error: {str(exc)}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content={"detail": "An internal server error occurred."},
    )
