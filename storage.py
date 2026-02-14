"""
storage.py — SQLite-хранилище для дедупликации и истории новостей.

Таблица `articles` хранит все собранные новости.
Дедупликация выполняется по url и хешу (title + source).
Автоочистка записей старше history_days дней.
"""

from __future__ import annotations

import hashlib
import logging
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Optional

from models import Article

logger = logging.getLogger(__name__)


def _title_hash(title: str, source: str) -> str:
    """SHA-256 от нормализованного title + source."""
    raw = f"{title.strip().lower()}||{source.strip().lower()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class NewsStorage:
    """Потокобезопасное SQLite-хранилище новостей."""

    def __init__(self, db_path: str = "data/news.db", history_days: int = 14) -> None:
        self.db_path = db_path
        self.history_days = history_days
        os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
        self._init_db()

    # ------------------------------------------------------------------
    # Инициализация
    # ------------------------------------------------------------------
    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS articles (
                    id           INTEGER PRIMARY KEY AUTOINCREMENT,
                    url          TEXT    NOT NULL,
                    title_hash   TEXT    NOT NULL,
                    title        TEXT    NOT NULL,
                    source       TEXT    NOT NULL,
                    published_at TEXT,
                    excerpt      TEXT,
                    score        REAL    DEFAULT 0,
                    summary      TEXT,
                    created_at   TEXT    NOT NULL DEFAULT (datetime('now')),
                    UNIQUE(url),
                    UNIQUE(title_hash)
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_articles_created "
                "ON articles(created_at)"
            )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    # ------------------------------------------------------------------
    # Дедупликация
    # ------------------------------------------------------------------
    def is_duplicate(self, article: Article) -> bool:
        """Проверяет, есть ли статья в базе (по url или title_hash)."""
        th = _title_hash(article.title, article.source)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM articles WHERE url = ? OR title_hash = ?",
                (article.url, th),
            ).fetchone()
        return row is not None

    # ------------------------------------------------------------------
    # Сохранение
    # ------------------------------------------------------------------
    def save_article(self, article: Article) -> bool:
        """Сохраняет статью. Возвращает True при успехе, False при дубликате."""
        th = _title_hash(article.title, article.source)
        try:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO articles
                        (url, title_hash, title, source, published_at, excerpt, score, summary)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        article.url,
                        th,
                        article.title,
                        article.source,
                        article.published_at.isoformat() if article.published_at else None,
                        article.excerpt,
                        article.score,
                        article.summary,
                    ),
                )
            return True
        except sqlite3.IntegrityError:
            return False

    def update_score_and_summary(
        self, url: str, score: float, summary: Optional[str] = None
    ) -> None:
        """Обновляет score и/или summary у существующей записи."""
        with self._connect() as conn:
            if summary is not None:
                conn.execute(
                    "UPDATE articles SET score = ?, summary = ? WHERE url = ?",
                    (score, summary, url),
                )
            else:
                conn.execute(
                    "UPDATE articles SET score = ? WHERE url = ?",
                    (score, url),
                )

    # ------------------------------------------------------------------
    # Выборка
    # ------------------------------------------------------------------
    def get_top_articles(
        self, top_n: int = 5, hours: int = 24
    ) -> list[Article]:
        """Возвращает top_n статей за последние `hours` часов, отсортированных по score."""
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT url, title, source, published_at, excerpt, score, summary
                FROM articles
                WHERE created_at >= ?
                ORDER BY score DESC
                LIMIT ?
                """,
                (cutoff, top_n),
            ).fetchall()
        return [self._row_to_article(r) for r in rows]

    # ------------------------------------------------------------------
    # Очистка
    # ------------------------------------------------------------------
    def cleanup_old(self) -> int:
        """Удаляет записи старше history_days. Возвращает кол-во удалённых."""
        cutoff = (
            datetime.now(timezone.utc) - timedelta(days=self.history_days)
        ).isoformat()
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM articles WHERE created_at < ?", (cutoff,)
            )
            deleted = cursor.rowcount
        if deleted:
            logger.info("Очистка хранилища: удалено %d старых записей", deleted)
        return deleted

    # ------------------------------------------------------------------
    # Утилиты
    # ------------------------------------------------------------------
    @staticmethod
    def _row_to_article(row: sqlite3.Row) -> Article:
        pub = None
        if row["published_at"]:
            try:
                pub = datetime.fromisoformat(row["published_at"])
            except ValueError:
                pass
        return Article(
            title=row["title"],
            url=row["url"],
            source=row["source"],
            published_at=pub,
            excerpt=row["excerpt"] or "",
            score=row["score"] or 0.0,
            summary=row["summary"] or "",
        )
