"""Unit tests for local moderation engine."""
from __future__ import annotations

from ai_server.services.local_moderation import LocalModerationEngine


class _FakeModel:
    def __init__(self, harm: float) -> None:
        self.harm = harm

    def predict_harm_score(self, text: str) -> dict[str, float]:
        return {"model_harm": self.harm, "model_safe": 1.0 - self.harm}


def test_local_moderation_rejected_when_harm_above_reject_threshold():
    engine = LocalModerationEngine(model=_FakeModel(0.95))

    result = engine.moderate(
        title="x",
        content="x",
        use_model=True,
        use_rules=False,
        reject_threshold=0.78,
        approve_threshold=0.35,
    )

    assert result["result"] == "rejected"
    assert result["confidence"] >= 0.9
    assert "model_harm" in result["signals"]


def test_local_moderation_approved_when_harm_below_approve_threshold():
    engine = LocalModerationEngine(model=_FakeModel(0.10))

    result = engine.moderate(
        title="safe",
        content="content",
        use_model=True,
        use_rules=False,
        reject_threshold=0.78,
        approve_threshold=0.35,
    )

    assert result["result"] == "approved"
    assert result["confidence"] > 0.8


def test_local_moderation_needs_review_when_mid_harm():
    engine = LocalModerationEngine(model=_FakeModel(0.50))

    result = engine.moderate(
        title="mid",
        content="mid",
        use_model=True,
        use_rules=False,
        reject_threshold=0.78,
        approve_threshold=0.35,
    )

    assert result["result"] == "needs_review"
    assert 0.0 <= result["confidence"] <= 1.0

