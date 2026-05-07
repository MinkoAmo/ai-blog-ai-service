from __future__ import annotations

from typing import Any, Optional
from pydantic import BaseModel


class ConfigGetResponse(BaseModel):
    key: str
    value: Any


class ConfigSetRequest(BaseModel):
    key: str
    value: Any


class ConfigValidateRequest(BaseModel):
    config_json: str


class ConfigValidateLLMResponse(BaseModel):
    valid: bool
    issues: list[str]
    suggestions: list[str]


class ConfigValidateResponse(BaseModel):
    valid: bool
    issues: list[str]
    suggestions: list[str]
