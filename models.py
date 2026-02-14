"""
models.py — Доменные модели проекта.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class Article:
    """Единица новости, проходящая через весь пайплайн."""

    title: str
    url: str
    source: str
    published_at: Optional[datetime] = None
    excerpt: str = ""
    score: float = 0.0
    summary: str = ""
    matched_tags: list[str] = field(default_factory=list)
