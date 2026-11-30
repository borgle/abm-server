"""Operational tables: usage counters, alerts and system configuration."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base
from .base import new_id, utcnow


class UsageDaily(Base):
    __tablename__ = "usage_daily"
    __table_args__ = (
        UniqueConstraint("api_key_id", "day", name="uq_usage_daily_key_day"),
        Index("ix_usage_daily_user_day", "user_id", "day"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    api_key_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("api_keys.id", ondelete="CASCADE"), nullable=False
    )
    day: Mapped[str] = mapped_column(String(10), nullable=False)
    tool_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    video_jobs: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    video_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )



class UsageAlert(Base):
    __tablename__ = "usage_alerts"
    __table_args__ = (
        UniqueConstraint(
            "api_key_id", "month", "threshold", name="uq_usage_alerts_key_month_threshold"
        ),
        Index("ix_usage_alerts_user_month", "user_id", "month"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    api_key_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("api_keys.id", ondelete="CASCADE"), nullable=False
    )
    month: Mapped[str] = mapped_column(String(7), nullable=False)
    threshold: Mapped[int] = mapped_column(Integer, nullable=False)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)



class SystemConfig(Base):
    __tablename__ = "system_configs"

    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    group: Mapped[str] = mapped_column(String(40), default="general", nullable=False)
    value: Mapped[Any] = mapped_column(JSON, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
    updated_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL")
    )



class UserCreditWallet(Base):
    """Permanent credit balance, spent only after the monthly plan quota runs out."""

    __tablename__ = "user_credit_wallets"
    __table_args__ = (UniqueConstraint("user_id", name="uq_user_credit_wallets_user"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    balance: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    lifetime_earned: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    lifetime_spent: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class CreditLedgerEntry(Base):
    """Append-only credit movement; ``reference`` makes replays idempotent."""

    __tablename__ = "credit_ledger_entries"
    __table_args__ = (
        UniqueConstraint("user_id", "reference", name="uq_credit_ledger_user_reference"),
        Index("ix_credit_ledger_user_created", "user_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    delta: Mapped[int] = mapped_column(BigInteger, nullable=False)
    balance_after: Mapped[int] = mapped_column(BigInteger, nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    reference: Mapped[str | None] = mapped_column(String(160))
    note: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BillingOrder(Base):
    """Subscription or credit-pack order; webhooks settle it idempotently."""

    __tablename__ = "billing_orders"
    __table_args__ = (
        UniqueConstraint("external_trade_no", name="uq_billing_orders_external_trade_no"),
        Index("ix_billing_orders_user_created", "user_id", "created_at"),
        Index("ix_billing_orders_status", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(16), default="subscription", nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    plan_code: Mapped[str | None] = mapped_column(String(16))
    credits: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    amount_cents: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="CNY", nullable=False)
    channel: Mapped[str] = mapped_column(String(32), default="manual", nullable=False)
    external_trade_no: Mapped[str | None] = mapped_column(String(160))
    payload: Mapped[Any] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RedemptionCode(Base):
    """Batch-generated code that grants plan days or credits."""

    __tablename__ = "redemption_codes"
    __table_args__ = (
        UniqueConstraint("code_hash", name="uq_redemption_codes_code_hash"),
        Index("ix_redemption_codes_created", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    code_prefix: Mapped[str] = mapped_column(String(24), default="", nullable=False)
    kind: Mapped[str] = mapped_column(String(16), default="credits", nullable=False)
    plan_code: Mapped[str | None] = mapped_column(String(16))
    duration_days: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    credits: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    max_uses: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    used_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    used_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL")
    )
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    disabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Referral(Base):
    """Invite code issued to a user plus the resulting two-sided reward."""

    __tablename__ = "referrals"
    __table_args__ = (
        UniqueConstraint("code", name="uq_referrals_code"),
        UniqueConstraint("invitee_user_id", name="uq_referrals_invitee"),
        Index("ix_referrals_inviter", "inviter_user_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    code: Mapped[str] = mapped_column(String(24), nullable=False)
    inviter_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    invitee_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE")
    )
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    inviter_credits: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    invitee_credits: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    rewarded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


__all__ = [
    "BillingOrder",
    "CreditLedgerEntry",
    "RedemptionCode",
    "Referral",
    "SystemConfig",
    "UsageAlert",
    "UsageDaily",
    "UserCreditWallet",
]
