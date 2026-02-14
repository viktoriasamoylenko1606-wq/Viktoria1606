"""
ranker.py — Ранжирование новостей по релевантности.

Score = сумма:
  - совпадения с ключевыми словами (с весами по группам)
  - гео-совпадения (Москва / СПб / Россия)
  - штраф за стоп-слова
  - бонус за свежесть
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any

from models import Article

logger = logging.getLogger(__name__)


def _normalize(text: str) -> str:
    """Приводит текст к нижнему регистру для нечувствительного поиска."""
    return text.lower()


def _count_keyword_matches(
    text: str, keyword_groups: dict[str, Any]
) -> tuple[float, list[str]]:
    """Считает взвешенный score по группам ключевых слов.

    Возвращает (score, matched_tags) — теги = названия групп,
    в которых нашлось хотя бы одно совпадение.
    """
    score = 0.0
    matched_tags: list[str] = []
    text_lower = _normalize(text)

    for group_name, group_cfg in keyword_groups.items():
        weight = group_cfg.get("weight", 1)
        keywords: list[str] = group_cfg.get("keywords", [])
        group_hits = 0
        for kw in keywords:
            # re.escape на случай спецсимволов; ищем без границ слова,
            # чтобы «гостиничный» совпал с «гостиничн»
            if re.search(re.escape(kw.lower()), text_lower):
                group_hits += 1
        if group_hits > 0:
            score += group_hits * weight
            matched_tags.append(group_name)

    return score, matched_tags


def _geo_score(text: str, geo_cfg: dict[str, Any]) -> float:
    """Бонус за упоминание целевых гео-паттернов."""
    weight = geo_cfg.get("weight", 3)
    patterns: list[str] = geo_cfg.get("patterns", [])
    text_lower = _normalize(text)
    hits = sum(1 for p in patterns if p.lower() in text_lower)
    return hits * weight


def _stop_penalty(text: str, stop_cfg: dict[str, Any]) -> float:
    """Штраф за стоп-слова."""
    penalty = stop_cfg.get("penalty", -10)
    patterns: list[str] = stop_cfg.get("patterns", [])
    text_lower = _normalize(text)
    hits = sum(1 for p in patterns if p.lower() in text_lower)
    return hits * penalty  # penalty уже отрицательный


def _freshness_score(published_at: datetime | None) -> float:
    """Бонус за свежесть: сегодня +5, вчера +2, старше — 0."""
    if published_at is None:
        return 0.0
    now = datetime.now(timezone.utc)
    delta_hours = (now - published_at).total_seconds() / 3600
    if delta_hours < 0:
        # Будущая дата — скорее всего ошибка парсинга
        return 0.0
    if delta_hours <= 24:
        return 5.0
    if delta_hours <= 48:
        return 2.0
    return 0.0


def rank_articles(articles: list[Article], config: dict[str, Any]) -> list[Article]:
    """Проставляет score каждой статье и возвращает список,
    отсортированный по убыванию score.
    """
    keyword_groups: dict[str, Any] = config.get("keyword_groups", {})
    geo_cfg: dict[str, Any] = config.get("geo_keywords", {})
    stop_cfg: dict[str, Any] = config.get("stop_words", {})

    for article in articles:
        text = f"{article.title} {article.excerpt}"

        kw_score, tags = _count_keyword_matches(text, keyword_groups)
        geo = _geo_score(text, geo_cfg)
        penalty = _stop_penalty(text, stop_cfg)
        freshness = _freshness_score(article.published_at)

        article.score = kw_score + geo + penalty + freshness
        article.matched_tags = tags

    articles.sort(key=lambda a: a.score, reverse=True)
    logger.info(
        "Ранжирование завершено; top-3 scores: %s",
        [round(a.score, 1) for a in articles[:3]],
    )
    return articles


def extract_top_tags(articles: list[Article], top_n: int = 5) -> list[str]:
    """Извлекает top_n самых частых тегов (групп) среди переданных статей."""
    tag_counts: dict[str, int] = {}
    for a in articles:
        for tag in a.matched_tags:
            tag_counts[tag] = tag_counts.get(tag, 0) + 1

    # Человекочитаемые метки
    tag_labels: dict[str, str] = {
        "events": "События и выставки",
        "openings": "Открытия и запуски",
        "operators": "Операторы и бренды",
        "analytics": "Аналитика рынка",
        "general_hotel": "Гостиничная индустрия",
    }
    sorted_tags = sorted(tag_counts.items(), key=lambda x: x[1], reverse=True)
    return [
        tag_labels.get(tag, tag) for tag, _ in sorted_tags[:top_n]
    ]
