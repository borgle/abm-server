"""Shared ORM primitives: id/timestamp helpers and account enums."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from uuid import uuid4


def utcnow() -> datetime:
    return datetime.now(UTC)


def new_id() -> str:
    return str(uuid4())


class UserRole(StrEnum):
    ADMIN = "admin"
    USER = "user"


class UserStatus(StrEnum):
    PENDING = "pending"
    ACTIVE = "active"
    REJECTED = "rejected"
    DISABLED = "disabled"


class PlanCode(StrEnum):
    FREE = "free"
    PRO = "pro"
    MAX = "max"


__all__ = ["PlanCode", "UserRole", "UserStatus", "new_id", "utcnow"]
