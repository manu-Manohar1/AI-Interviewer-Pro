import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.company_config import get_company_prompt, load_company_prompts


def test_google_company_mode_adds_google_style_guidance():
    prompt = get_company_prompt("Google", "DEFAULT_TEMPLATE")

    assert "Google" in prompt
    assert "Googleyness" in prompt or "DSA" in prompt


def test_unknown_company_returns_default_template():
    assert get_company_prompt("UnknownCorp", "DEFAULT_TEMPLATE") == "DEFAULT_TEMPLATE"
    assert get_company_prompt(None, "DEFAULT_TEMPLATE") == "DEFAULT_TEMPLATE"


def test_company_prompts_are_cached():
    first = load_company_prompts()
    second = load_company_prompts()
    assert first is second
