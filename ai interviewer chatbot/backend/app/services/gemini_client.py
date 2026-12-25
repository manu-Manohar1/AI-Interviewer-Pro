import os
import threading
from typing import Optional

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"

_client = None
_client_lock = threading.Lock()


def get_gemini_client() -> Optional[object]:
    """Return a shared, lazily initialized google-genai Client singleton.

    Returns None when GEMINI_API_KEY is not configured.
    """
    global _client
    if _client is not None:
        return _client

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None

    with _client_lock:
        if _client is None:
            from google import genai

            _client = genai.Client(api_key=api_key)
    return _client
