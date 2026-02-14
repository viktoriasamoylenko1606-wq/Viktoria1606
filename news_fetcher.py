"""
news_fetcher.py — Сбор новостей из RSS-фидов и веб-страниц.

Особенности:
- RSS: feedparser
- Web: requests + BeautifulSoup (CSS-селекторы из config)
- Retry-логика через urllib3 HTTPAdapter
- Задержка между запросами к разным доменам
- Ошибка одного источника не прерывает сбор остальных
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urljoin

import feedparser
import requests
from bs4 import BeautifulSoup
from dateutil import parser as dateutil_parser
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from models import Article

logger = logging.getLogger(__name__)


def _build_session(http_cfg: dict[str, Any]) -> requests.Session:
    """Создаёт requests.Session с retry-стратегией и user-agent."""
    session = requests.Session()
    retry = Retry(
        total=http_cfg.get("retries", 3),
        backoff_factor=http_cfg.get("backoff_factor", 0.5),
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update(
        {"User-Agent": http_cfg.get("user_agent", "HotelNewsBot/1.0")}
    )
    return session


def _parse_date(raw: str | None) -> datetime | None:
    """Безопасный парсинг даты из произвольного формата."""
    if not raw:
        return None
    try:
        dt = dateutil_parser.parse(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (ValueError, OverflowError):
        return None


# ======================================================================
# RSS
# ======================================================================

def fetch_rss(
    source_name: str,
    url: str,
    session: requests.Session,
    timeout: int = 15,
) -> list[Article]:
    """Скачивает RSS-фид и возвращает список Article."""
    articles: list[Article] = []
    try:
        resp = session.get(url, timeout=timeout)
        resp.raise_for_status()
    except requests.RequestException as exc:
        logger.error("RSS %s (%s): ошибка запроса — %s", source_name, url, exc)
        return articles

    feed = feedparser.parse(resp.content)

    for entry in feed.entries:
        title = (entry.get("title") or "").strip()
        link = (entry.get("link") or "").strip()
        if not title or not link:
            continue

        published = _parse_date(
            entry.get("published") or entry.get("updated")
        )
        excerpt = ""
        if entry.get("summary"):
            # Убираем HTML-теги из summary
            soup = BeautifulSoup(entry["summary"], "html.parser")
            excerpt = soup.get_text(separator=" ", strip=True)[:500]

        articles.append(
            Article(
                title=title,
                url=link,
                source=source_name,
                published_at=published,
                excerpt=excerpt,
            )
        )

    logger.info("RSS %s: получено %d записей", source_name, len(articles))
    return articles


# ======================================================================
# Web-парсинг
# ======================================================================

def fetch_web(
    source_name: str,
    url: str,
    selectors: dict[str, str],
    session: requests.Session,
    timeout: int = 15,
) -> list[Article]:
    """Парсит HTML-страницу по CSS-селекторам и возвращает список Article."""
    articles: list[Article] = []
    required = {"article", "title", "link"}
    if not required.issubset(selectors.keys()):
        logger.warning(
            "Web %s: не заданы обязательные селекторы %s",
            source_name,
            required - selectors.keys(),
        )
        return articles

    try:
        resp = session.get(url, timeout=timeout)
        resp.raise_for_status()
    except requests.RequestException as exc:
        logger.error("Web %s (%s): ошибка запроса — %s", source_name, url, exc)
        return articles

    soup = BeautifulSoup(resp.text, "html.parser")
    containers = soup.select(selectors["article"])

    for container in containers:
        title_el = container.select_one(selectors["title"])
        link_el = container.select_one(selectors["link"])
        if not title_el or not link_el:
            continue

        title = title_el.get_text(strip=True)
        href = link_el.get("href", "")
        if not title or not href:
            continue

        # Абсолютизация ссылки
        link = urljoin(url, href)

        excerpt = ""
        if "excerpt" in selectors:
            exc_el = container.select_one(selectors["excerpt"])
            if exc_el:
                excerpt = exc_el.get_text(separator=" ", strip=True)[:500]

        articles.append(
            Article(
                title=title,
                url=link,
                source=source_name,
                excerpt=excerpt,
            )
        )

    logger.info("Web %s: получено %d записей", source_name, len(articles))
    return articles


# ======================================================================
# Основной «диспетчер» сбора
# ======================================================================

def fetch_all_sources(config: dict[str, Any]) -> list[Article]:
    """Обходит все источники из config и возвращает объединённый список Article."""
    http_cfg: dict[str, Any] = config.get("http", {})
    session = _build_session(http_cfg)
    timeout = http_cfg.get("timeout", 15)
    delay = http_cfg.get("delay_between_sources", 1.5)

    sources: list[dict[str, Any]] = config.get("sources", [])
    all_articles: list[Article] = []

    for idx, src in enumerate(sources):
        name = src.get("name", src.get("url", "unknown"))
        url = src.get("url", "")
        src_type = src.get("type", "rss")

        if not url:
            logger.warning("Источник %s: пустой url, пропускаю", name)
            continue

        try:
            if src_type == "rss":
                fetched = fetch_rss(name, url, session, timeout)
            elif src_type == "web":
                selectors = src.get("selectors", {})
                fetched = fetch_web(name, url, selectors, session, timeout)
            else:
                logger.warning("Источник %s: неизвестный тип '%s'", name, src_type)
                continue
            all_articles.extend(fetched)
        except Exception:
            logger.exception("Источник %s: непредвиденная ошибка", name)

        # Вежливая задержка (кроме последнего)
        if idx < len(sources) - 1:
            time.sleep(delay)

    logger.info("Всего собрано %d статей из %d источников", len(all_articles), len(sources))
    return all_articles
