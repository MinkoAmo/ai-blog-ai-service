"""Unit tests for ConfigService helpers."""
from __future__ import annotations

from ai_server.services.config_service import ConfigService


def test_parse_returns_json_for_json_string():
    value = ConfigService._parse('{"a":1,"b":"x"}')
    assert isinstance(value, dict)
    assert value["a"] == 1
    assert value["b"] == "x"


def test_parse_returns_raw_string_for_non_json():
    value = ConfigService._parse("plain-text-value")
    assert value == "plain-text-value"


def test_parse_returns_none_for_none():
    assert ConfigService._parse(None) is None

