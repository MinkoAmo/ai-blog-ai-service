from __future__ import annotations

import hashlib
import re
from typing import Optional

from ai_server.schemas.duplicate import DuplicateCheckResponse, DuplicateMatch
from ai_server.schemas.moderation import (
    ModerateCommentResponse,
    ModeratePostResponse,
    ModerateThreadCommentResponse,
    ModerateThreadResponse,
)
from ai_server.schemas.sentiment import SentimentResponse
from ai_server.schemas.suggest_tags import SuggestTagsResponse
from ai_server.schemas.summarize import SummarizeResponse

BANNED_KEYWORDS = {
    "scam",
    "fraud",
    "hack",
    "stupid",
    "idiot",
    "hate",
    "kill",
    "toxic",
    "spam",
}

POSITIVE_KEYWORDS = {
    "great",
    "good",
    "excellent",
    "nice",
    "love",
    "awesome",
    "success",
    "helpful",
}

NEGATIVE_KEYWORDS = {
    "bad",
    "terrible",
    "awful",
    "hate",
    "broken",
    "bug",
    "failed",
    "worse",
}

TAG_KEYWORDS = {
    "spring": "Spring",
    "spring boot": "Spring Boot",
    "java": "Java",
    "jwt": "JWT",
    "security": "Security",
    "docker": "Docker",
    "kubernetes": "Kubernetes",
    "kafka": "Kafka",
    "redis": "Redis",
    "fastapi": "FastAPI",
    "python": "Python",
    "react": "React",
    "postgres": "PostgreSQL",
    "mysql": "MySQL",
}


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def _extract_words(text: str) -> set[str]:
    return set(re.findall(r"[a-zA-Z0-9_+-]+", _normalize_text(text).lower()))


def _summarize_text(content: str, max_len: int = 180) -> Optional[str]:
    normalized = _normalize_text(content)
    if not normalized:
        return None

    sentences = re.split(r"(?<=[.!?])\s+", normalized)
    if len(sentences) >= 2:
        summary = f"{sentences[0]} {sentences[1]}".strip()
    else:
        summary = sentences[0]

    if len(summary) <= max_len:
        return summary
    return summary[: max_len - 3].rstrip() + "..."


def _sentiment_from_content(content: str) -> tuple[str, float, list[str]]:
    words = _extract_words(content)
    positives = sorted(words.intersection(POSITIVE_KEYWORDS))
    negatives = sorted(words.intersection(NEGATIVE_KEYWORDS))

    score = 0.0
    score += min(len(positives) * 0.18, 0.9)
    score -= min(len(negatives) * 0.18, 0.9)

    if score > 0.15:
        tone = "positive"
    elif score < -0.15:
        tone = "negative"
    else:
        tone = "neutral"

    keywords = positives[:3] + negatives[:3]
    return tone, round(max(-1.0, min(1.0, score)), 3), keywords


def _moderation_decision(content: str) -> tuple[str, float, str, bool]:
    words = _extract_words(content)
    banned_hits = sorted(words.intersection(BANNED_KEYWORDS))

    if banned_hits:
        reason = f"Contains policy-sensitive keywords: {', '.join(banned_hits[:3])}."
        return "rejected", 0.98, reason, True

    if len(_normalize_text(content)) < 20:
        return (
            "needs_review",
            0.61,
            "Content is too short for reliable moderation and needs manual review.",
            False,
        )

    return "approved", 0.93, "No clear policy violations detected.", True


def _collect_tags(title: Optional[str], content: str) -> list[str]:
    source = f"{title or ''} {content}".lower()
    tags: list[str] = []

    for key, tag in TAG_KEYWORDS.items():
        if key in source and tag not in tags:
            tags.append(tag)

    if not tags:
        tags = ["General", "Discussion"]

    return tags[:5]


def _stable_match_id(post_id: str, content: str, seed: str) -> str:
    key = f"{seed}:{post_id}:{_normalize_text(content)}"
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def build_moderate_post_mock(post_id: str, title: Optional[str], content: str) -> ModeratePostResponse:
    result, confidence, reason, auto_applied = _moderation_decision(f"{title or ''} {content}")
    return ModeratePostResponse(
        post_id=post_id,
        result=result,
        confidence=confidence,
        reason=reason,
        auto_applied=auto_applied,
    )


def build_moderate_comment_mock(comment_id: str, content: str) -> ModerateCommentResponse:
    result, confidence, reason, auto_applied = _moderation_decision(content)
    return ModerateCommentResponse(
        comment_id=comment_id,
        result=result,
        confidence=confidence,
        reason=reason,
        auto_applied=auto_applied,
    )


def build_moderate_thread_mock(thread_id: str, title: str, body: str) -> ModerateThreadResponse:
    result, confidence, reason, auto_applied = _moderation_decision(f"{title} {body}")
    return ModerateThreadResponse(
        thread_id=thread_id,
        result=result,
        confidence=confidence,
        reason=reason,
        auto_applied=auto_applied,
    )


def build_moderate_thread_comment_mock(thread_comment_id: str, content: str) -> ModerateThreadCommentResponse:
    result, confidence, reason, auto_applied = _moderation_decision(content)
    return ModerateThreadCommentResponse(
        thread_comment_id=thread_comment_id,
        result=result,
        confidence=confidence,
        reason=reason,
        auto_applied=auto_applied,
    )


def build_sentiment_mock(post_id: str, content: str) -> SentimentResponse:
    tone, score, keywords = _sentiment_from_content(content)
    return SentimentResponse(
        post_id=post_id,
        tone=tone,
        score=score,
        keywords=keywords,
        skipped=False,
        reason=None,
    )


def build_summarize_mock(post_id: str, content: str) -> SummarizeResponse:
    summary = _summarize_text(content)
    if not summary:
        return SummarizeResponse(
            post_id=post_id,
            summary=None,
            skipped=True,
            reason="Content is empty.",
        )
    return SummarizeResponse(
        post_id=post_id,
        summary=summary,
        skipped=False,
        reason=None,
    )


def build_suggest_tags_mock(post_id: str, content: str, title: Optional[str] = None) -> SuggestTagsResponse:
    tags = _collect_tags(title, content)
    return SuggestTagsResponse(
        post_id=post_id,
        tags=tags,
        skipped=False,
        reason=None,
    )


def build_duplicate_mock(post_id: str, content: str, seed: str) -> DuplicateCheckResponse:
    normalized = _normalize_text(content).lower()
    likely_duplicate = any(token in normalized for token in ["duplicate", "copy", "same as", "repost"])

    matches: list[DuplicateMatch] = []
    if likely_duplicate:
        match_id = _stable_match_id(post_id, normalized, seed)
        matches.append(
            DuplicateMatch(
                post_id=f"mock-{match_id}",
                cosine_score=0.91,
                similarity_type="paraphrase",
                llm_confirmed=True,
            )
        )

    return DuplicateCheckResponse(
        post_id=post_id,
        is_duplicate=likely_duplicate,
        matches=matches,
    )
