"""Utility for loading prompt templates from the /prompts/ directory."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from string import Template

PROMPTS_DIR = Path(__file__).parent.parent / "prompts"


@lru_cache(maxsize=64)
def load_prompt(filename: str) -> str:
    """Load a prompt template file by filename."""
    path = PROMPTS_DIR / filename
    return path.read_text(encoding="utf-8")


def render_prompt(filename: str, **kwargs: str) -> str:
    """Load template and render with simple {{ key }} substitution."""
    template_text = load_prompt(filename)
    for key, value in kwargs.items():
        template_text = template_text.replace("{{ " + key + " }}", value or "")
        template_text = template_text.replace("{{" + key + "}}", value or "")
    return template_text
