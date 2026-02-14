"""
telegram_sender.py — Отправка дайджеста через Telegram Bot API.

Формат сообщения:
  🏨 Отельные новости — ТОП-5 (дд.мм.гггг)

  1. **Заголовок** (Источник)
     Краткий пересказ 2–3 строки
     🔗 ссылка

  …

  📌 Ключевые темы дня: Аналитика рынка, Открытия и запуски, …
"""

from __future__ import annotations

import logging
import os
from datetime import datetime

import requests

from models import Article

logger = logging.getLogger(__name__)

_TG_API = "https://api.telegram.org/bot{token}/sendMessage"

# Telegram ограничивает длину сообщения — 4096 символов.
_MAX_MSG_LEN = 4096


def _build_message(
    articles: list[Article],
    top_tags: list[str],
    date: datetime,
) -> str:
    """Форматирует итоговое Telegram-сообщение (MarkdownV2-safe plain text)."""
    header = f"🏨 Отельные новости — ТОП-{len(articles)} ({date.strftime('%d.%m.%Y')})"
    lines: list[str] = [header, ""]

    for idx, article in enumerate(articles, start=1):
        title = article.title
        source = article.source
        summary = article.summary or ""
        url = article.url

        block = (
            f"{idx}. <b>{_escape_html(title)}</b> ({_escape_html(source)})\n"
            f"   {_escape_html(summary)}\n"
            f"   🔗 {url}"
        )
        lines.append(block)
        lines.append("")

    if top_tags:
        tags_line = "📌 Ключевые темы дня: " + ", ".join(top_tags)
        lines.append(tags_line)

    return "\n".join(lines)


def _escape_html(text: str) -> str:
    """Экранирует символы для HTML parse_mode в Telegram."""
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def send_digest(
    articles: list[Article],
    top_tags: list[str],
    date: datetime,
    token: str | None = None,
    chat_id: str | None = None,
) -> bool:
    """Отправляет дайджест в Telegram.

    Возвращает True при успехе, False при ошибке.
    """
    token = token or os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = chat_id or os.environ.get("TELEGRAM_CHAT_ID", "")

    if not token or not chat_id:
        logger.error(
            "TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID не заданы. "
            "Сообщение не отправлено."
        )
        return False

    if not articles:
        logger.warning("Нет новостей для отправки")
        return False

    message = _build_message(articles, top_tags, date)

    # Если сообщение слишком длинное — обрезаем
    if len(message) > _MAX_MSG_LEN:
        message = message[: _MAX_MSG_LEN - 3] + "..."

    url = _TG_API.format(token=token)
    payload = {
        "chat_id": chat_id,
        "text": message,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }

    try:
        resp = requests.post(url, json=payload, timeout=15)
        resp.raise_for_status()
        data = resp.json()
        if data.get("ok"):
            logger.info("Telegram: сообщение отправлено (chat_id=%s)", chat_id)
            return True
        else:
            logger.error("Telegram API error: %s", data)
            return False
    except requests.RequestException:
        logger.exception("Telegram: ошибка отправки")
        return False
