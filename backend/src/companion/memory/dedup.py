"""Стабильный ключ дедупликации воспоминаний."""

import hashlib
import re
import uuid


def normalize(text: str) -> str:
    return " ".join(text.lower().split()).strip(" .,!?:;-—")


def tokens(text: str) -> set[str]:
    return {term for term in re.findall(r"[\w-]{3,}", text.lower())}


def make_dedup_key(kind: str, content: str, session_id: uuid.UUID | None) -> str:
    raw = f"{kind}|{normalize(content)}|{session_id or ''}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
