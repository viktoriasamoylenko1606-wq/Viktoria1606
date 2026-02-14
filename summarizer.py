"""
summarizer.py — Генерация краткого пересказа новости (2–3 предложения).

Два режима:
1. Rule-based (по умолчанию) — экстрактивный саммари из первых предложений.
2. LLM (опционально) — если заданы OPENAI_API_KEY или ANTHROPIC_API_KEY.
"""

from __future__ import annotations

import logging
import os
import re
from typing import Optional

from models import Article

logger = logging.getLogger(__name__)

# Максимальная длина rule-based саммари (символов)
_MAX_SUMMARY_LEN = 280
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


# ======================================================================
# Rule-based summarizer
# ======================================================================

def _rule_based_summary(article: Article) -> str:
    """Извлекает 2–3 первых предложения из excerpt.

    Если excerpt пуст — возвращает обрезанный title.
    """
    text = article.excerpt.strip()
    if not text:
        return article.title[:_MAX_SUMMARY_LEN]

    sentences = _SENTENCE_RE.split(text)
    summary_parts: list[str] = []
    total_len = 0
    for sent in sentences:
        sent = sent.strip()
        if not sent:
            continue
        if total_len + len(sent) > _MAX_SUMMARY_LEN and summary_parts:
            break
        summary_parts.append(sent)
        total_len += len(sent) + 1
        if len(summary_parts) >= 3:
            break

    return " ".join(summary_parts) if summary_parts else text[:_MAX_SUMMARY_LEN]


# ======================================================================
# LLM summarizer (OpenAI)
# ======================================================================

def _openai_summary(article: Article, api_key: str) -> Optional[str]:
    """Генерирует саммари через OpenAI Chat Completions API."""
    try:
        import openai  # type: ignore[import-untyped]
    except ImportError:
        logger.warning("Пакет openai не установлен; используется rule-based саммари")
        return None

    prompt = (
        "Ты — редактор делового СМИ. "
        "Перескажи следующую новость в 2–3 предложениях на русском языке, деловым стилем.\n\n"
        f"Заголовок: {article.title}\n"
        f"Текст: {article.excerpt}\n"
        f"Источник: {article.source}"
    )
    try:
        client = openai.OpenAI(api_key=api_key)
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=200,
            temperature=0.3,
        )
        return response.choices[0].message.content.strip()
    except Exception:
        logger.exception("OpenAI summarization failed")
        return None


# ======================================================================
# LLM summarizer (Anthropic)
# ======================================================================

def _anthropic_summary(article: Article, api_key: str) -> Optional[str]:
    """Генерирует саммари через Anthropic Messages API."""
    try:
        import anthropic  # type: ignore[import-untyped]
    except ImportError:
        logger.warning("Пакет anthropic не установлен; используется rule-based саммари")
        return None

    prompt = (
        "Ты — редактор делового СМИ. "
        "Перескажи следующую новость в 2–3 предложениях на русском языке, деловым стилем.\n\n"
        f"Заголовок: {article.title}\n"
        f"Текст: {article.excerpt}\n"
        f"Источник: {article.source}"
    )
    try:
        client = anthropic.Anthropic(api_key=api_key)
        response = client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=256,
            messages=[{"role": "user", "content": prompt}],
        )
        return response.content[0].text.strip()
    except Exception:
        logger.exception("Anthropic summarization failed")
        return None


# ======================================================================
# Фасад
# ======================================================================

def summarize(article: Article) -> str:
    """Генерирует саммари для статьи.

    Приоритет: Anthropic → OpenAI → rule-based.
    Если LLM-ключи не заданы, работает полностью автономно.
    """
    anthropic_key = os.environ.get("ANTHROPIC_API_KEY")
    openai_key = os.environ.get("OPENAI_API_KEY")

    if anthropic_key:
        result = _anthropic_summary(article, anthropic_key)
        if result:
            return result

    if openai_key:
        result = _openai_summary(article, openai_key)
        if result:
            return result

    return _rule_based_summary(article)


def summarize_batch(articles: list[Article]) -> list[Article]:
    """Проставляет summary для списка статей."""
    for article in articles:
        article.summary = summarize(article)
    return articles
