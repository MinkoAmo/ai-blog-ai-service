"""
Local moderation pipeline (no external API):
- Preprocess text
- Local model scoring (transformers) with heuristic fallback
- Rule-based post-processing
- Decision policy (approved/rejected/needs_review)
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

import structlog

from ai_server.config import get_settings

logger = structlog.get_logger(__name__)
settings = get_settings()

_URL_RE = re.compile(r"(https?://\S+|www\.\S+)", re.IGNORECASE)
_SPACE_RE = re.compile(r"\s+")
_REPEAT_RE = re.compile(r"(.)\1{4,}")

_HATE_WORDS = {
    "ngu",
    "idiot",
    "stupid",
    "thang cho",
    "dog",
    "hate",
}
_SEXUAL_WORDS = {
    "sex",
    "porn",
    "nude",
    "18+",
    "xxx",
}
_VIOLENCE_WORDS = {
    "kill",
    "murder",
    "bomb",
    "terror",
    "chet",
}
_SPAM_WORDS = {
    "click here",
    "free money",
    "kiếm tiền nhanh",
    "buy now",
    "discount",
    "khuyen mai",
}


def _normalize_text(text: str) -> str:
    cleaned = (text or "").strip().lower()
    cleaned = _SPACE_RE.sub(" ", cleaned)
    return cleaned


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


class LocalModerationModel:
    def __init__(self) -> None:
        self._enabled = False
        self._classifier = None
        model_name = settings.local_moderation_model_name
        try:
            from transformers import pipeline  # type: ignore

            self._classifier = pipeline(
                "text-classification",
                model=model_name,
                return_all_scores=True,
                truncation=True,
            )
            self._enabled = True
            logger.info("local_moderation_model_loaded", model=model_name)
        except Exception as exc:  # pragma: no cover - depends on local environment
            self._enabled = False
            logger.warning(
                "local_moderation_model_unavailable",
                model=model_name,
                reason=str(exc),
            )

    def predict_harm_score(self, text: str) -> dict[str, float]:
        """
        Returns normalized risk signals in [0, 1].
        """
        if self._enabled and self._classifier is not None:
            try:
                raw = self._classifier(text[:2000])
                rows = raw[0] if raw and isinstance(raw[0], list) else raw
                harm = 0.0
                safe = 0.0
                for row in rows or []:
                    label = str(row.get("label", "")).lower()
                    score = _safe_float(row.get("score", 0.0))
                    if any(k in label for k in ("non-toxic", "neutral", "safe", "ok")):
                        safe = max(safe, score)
                    if any(
                        k in label
                        for k in ("toxic", "hate", "threat", "insult", "obscene", "abuse")
                    ):
                        harm = max(harm, score)
                if harm == 0.0 and safe > 0.0:
                    harm = 1.0 - safe
                return {"model_harm": min(max(harm, 0.0), 1.0), "model_safe": safe}
            except Exception as exc:  # pragma: no cover
                logger.warning("local_moderation_model_inference_failed", reason=str(exc))

        # Heuristic fallback
        normalized = _normalize_text(text)
        toxic_hits = sum(1 for w in _HATE_WORDS if w in normalized)
        sexual_hits = sum(1 for w in _SEXUAL_WORDS if w in normalized)
        violence_hits = sum(1 for w in _VIOLENCE_WORDS if w in normalized)
        fallback_harm = min(1.0, 0.2 * toxic_hits + 0.3 * sexual_hits + 0.3 * violence_hits)
        return {"model_harm": fallback_harm, "model_safe": 1.0 - fallback_harm}


class LocalModerationEngine:
    def __init__(self, model: LocalModerationModel | None = None) -> None:
        self._model = model or LocalModerationModel()

    def _rule_signals(self, normalized: str) -> dict[str, float]:
        url_count = len(_URL_RE.findall(normalized))
        spam_hits = sum(1 for w in _SPAM_WORDS if w in normalized)
        hate_hits = sum(1 for w in _HATE_WORDS if w in normalized)
        sexual_hits = sum(1 for w in _SEXUAL_WORDS if w in normalized)
        violence_hits = sum(1 for w in _VIOLENCE_WORDS if w in normalized)
        repeat_hits = 1 if _REPEAT_RE.search(normalized) else 0

        spam_score = min(1.0, 0.2 * spam_hits + 0.15 * url_count + 0.2 * repeat_hits)
        hate_score = min(1.0, 0.35 * hate_hits)
        sexual_score = min(1.0, 0.45 * sexual_hits)
        violence_score = min(1.0, 0.45 * violence_hits)

        return {
            "rule_spam": spam_score,
            "rule_hate": hate_score,
            "rule_sexual": sexual_score,
            "rule_violence": violence_score,
        }

    def moderate(
        self,
        *,
        title: str = "",
        content: str,
        use_model: bool = True,
        use_rules: bool = True,
        reject_threshold: float = 0.78,
        approve_threshold: float = 0.35,
    ) -> dict[str, Any]:
        text = f"{title}\n{content}".strip()
        normalized = _normalize_text(text)
        model = self._model.predict_harm_score(normalized) if use_model else {
            "model_harm": 0.0,
            "model_safe": 1.0,
        }
        rules = self._rule_signals(normalized) if use_rules else {
            "rule_spam": 0.0,
            "rule_hate": 0.0,
            "rule_sexual": 0.0,
            "rule_violence": 0.0,
        }

        rules_harm = max(rules.values()) if rules else 0.0
        final_harm = max(_safe_float(model.get("model_harm")), rules_harm)

        if final_harm >= reject_threshold:
            result = "rejected"
            confidence = final_harm
        elif final_harm <= approve_threshold:
            result = "approved"
            confidence = 1.0 - final_harm
        else:
            result = "needs_review"
            confidence = 1.0 - abs(final_harm - 0.5) * 2.0

        reasons: list[str] = []
        if rules.get("rule_hate", 0) > 0:
            reasons.append("hate_signal")
        if rules.get("rule_sexual", 0) > 0:
            reasons.append("sexual_signal")
        if rules.get("rule_violence", 0) > 0:
            reasons.append("violence_signal")
        if rules.get("rule_spam", 0) > 0:
            reasons.append("spam_signal")
        if not reasons:
            reasons.append("content_safe")

        return {
            "result": result,
            "confidence": round(float(min(max(confidence, 0.0), 1.0)), 4),
            "reason": (
                f"{';'.join(reasons)}"
                f" | model_harm={model.get('model_harm', 0.0):.3f}"
                f" | rules_harm={rules_harm:.3f}"
            ),
            "signals": {
                **model,
                **rules,
                "final_harm": round(final_harm, 4),
            },
        }


@lru_cache(maxsize=1)
def get_local_moderation_engine() -> LocalModerationEngine:
    return LocalModerationEngine()

