#!/usr/bin/env python3
"""
main.py — Точка входа Hotel News Telegram Bot.

Режимы запуска:
  python main.py              — однократный запуск (сбор + отправка)
  python main.py --scheduler  — встроенный планировщик (APScheduler)
  crontab:  0 8 * * * cd /path/to/project && python main.py
            (10:00 Europe/Berlin = 08:00 UTC зимой / 07:00 UTC летом —
             cron лучше настраивать через TZ=Europe/Berlin, см. README)
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from zoneinfo import ZoneInfo

from models import Article
from news_fetcher import fetch_all_sources
from ranker import extract_top_tags, rank_articles
from storage import NewsStorage
from summarizer import summarize_batch
from telegram_sender import send_digest

# ======================================================================
# Логирование
# ======================================================================

def _setup_logging(config: dict[str, Any]) -> None:
    log_cfg = config.get("logging", {})
    level = getattr(logging, log_cfg.get("level", "INFO").upper(), logging.INFO)
    log_file = log_cfg.get("file", "logs/bot.log")

    os.makedirs(os.path.dirname(log_file) or ".", exist_ok=True)

    handlers: list[logging.Handler] = [
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(log_file, encoding="utf-8"),
    ]

    logging.basicConfig(
        level=level,
        format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=handlers,
    )


# ======================================================================
# Загрузка конфигурации
# ======================================================================

def load_config(path: str = "config.yaml") -> dict[str, Any]:
    """Загружает YAML-конфигурацию."""
    config_path = Path(path)
    if not config_path.exists():
        print(f"FATAL: конфигурация не найдена: {config_path.resolve()}", file=sys.stderr)
        sys.exit(1)
    with open(config_path, encoding="utf-8") as f:
        return yaml.safe_load(f)


# ======================================================================
# Основной пайплайн
# ======================================================================

def run_pipeline(config: dict[str, Any]) -> None:
    """Полный цикл: сбор → дедупликация → ранжирование → саммари → отправка."""
    logger = logging.getLogger("pipeline")
    logger.info("=" * 60)
    logger.info("Запуск пайплайна сбора новостей")
    logger.info("=" * 60)

    bot_cfg = config.get("bot", {})
    storage_cfg = config.get("storage", {})
    top_n: int = bot_cfg.get("top_n", 5)
    lookback: int = bot_cfg.get("lookback_hours", 24)
    extended: int = bot_cfg.get("extended_lookback_hours", 48)
    tz_name: str = bot_cfg.get("timezone", "Europe/Berlin")

    storage = NewsStorage(
        db_path=storage_cfg.get("db_path", "data/news.db"),
        history_days=storage_cfg.get("history_days", 14),
    )

    # 1. Сбор
    logger.info("Шаг 1/5: Сбор новостей из источников")
    raw_articles = fetch_all_sources(config)

    # 2. Дедупликация и сохранение
    logger.info("Шаг 2/5: Дедупликация")
    new_count = 0
    for article in raw_articles:
        if storage.save_article(article):
            new_count += 1
    logger.info("Новых уникальных статей: %d из %d", new_count, len(raw_articles))

    # 3. Ранжирование (всех статей за lookback)
    logger.info("Шаг 3/5: Ранжирование")
    recent = storage.get_top_articles(top_n=200, hours=lookback)
    ranked = rank_articles(recent, config)

    # Берём top_n
    top_articles: list[Article] = ranked[:top_n]

    # Если не хватает — расширяем окно
    if len(top_articles) < top_n:
        logger.info(
            "Найдено %d из %d; расширяем окно до %d ч",
            len(top_articles), top_n, extended,
        )
        recent_ext = storage.get_top_articles(top_n=200, hours=extended)
        ranked_ext = rank_articles(recent_ext, config)
        # Добираем недостающие, исключая уже выбранные url
        existing_urls = {a.url for a in top_articles}
        for a in ranked_ext:
            if a.url not in existing_urls:
                top_articles.append(a)
                existing_urls.add(a.url)
            if len(top_articles) >= top_n:
                break

    # 4. Саммари
    logger.info("Шаг 4/5: Генерация саммари")
    top_articles = summarize_batch(top_articles)

    # Обновляем score/summary в БД
    for a in top_articles:
        storage.update_score_and_summary(a.url, a.score, a.summary)

    # 5. Отправка
    logger.info("Шаг 5/5: Отправка в Telegram")
    tags = extract_top_tags(top_articles)
    now = datetime.now(ZoneInfo(tz_name))
    success = send_digest(top_articles, tags, now)

    if success:
        logger.info("Дайджест успешно отправлен (%d новостей)", len(top_articles))
    else:
        logger.error("Дайджест НЕ отправлен")

    # Очистка старых записей
    storage.cleanup_old()

    logger.info("Пайплайн завершён")


# ======================================================================
# Встроенный планировщик (APScheduler)
# ======================================================================

def run_scheduler(config: dict[str, Any]) -> None:
    """Запускает APScheduler: ежедневно в заданное время."""
    try:
        from apscheduler.schedulers.blocking import BlockingScheduler
        from apscheduler.triggers.cron import CronTrigger
    except ImportError:
        print(
            "APScheduler не установлен. Установите: pip install apscheduler",
            file=sys.stderr,
        )
        sys.exit(1)

    bot_cfg = config.get("bot", {})
    hour = bot_cfg.get("schedule_hour", 10)
    minute = bot_cfg.get("schedule_minute", 0)
    tz_name = bot_cfg.get("timezone", "Europe/Berlin")

    scheduler = BlockingScheduler()
    trigger = CronTrigger(
        hour=hour,
        minute=minute,
        timezone=ZoneInfo(tz_name),
    )
    scheduler.add_job(run_pipeline, trigger, args=[config], id="daily_digest")

    logger = logging.getLogger("scheduler")
    logger.info(
        "Планировщик запущен: ежедневно в %02d:%02d %s",
        hour, minute, tz_name,
    )

    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("Планировщик остановлен")


# ======================================================================
# CLI
# ======================================================================

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Hotel News Telegram Bot — ежедневный дайджест отельных новостей"
    )
    parser.add_argument(
        "--config",
        default="config.yaml",
        help="Путь к конфигурационному файлу (по умолчанию: config.yaml)",
    )
    parser.add_argument(
        "--scheduler",
        action="store_true",
        help="Запустить встроенный планировщик (APScheduler)",
    )
    args = parser.parse_args()

    config = load_config(args.config)
    _setup_logging(config)

    if args.scheduler:
        run_scheduler(config)
    else:
        run_pipeline(config)


if __name__ == "__main__":
    main()
