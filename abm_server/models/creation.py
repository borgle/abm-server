"""Content-creation projects, assets, research, media and exports."""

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


class CreationProject(Base):
    __tablename__ = "creation_projects"
    __table_args__ = (
        Index("ix_creation_projects_user_updated", "user_id", "archived_at", "updated_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    default_platform: Mapped[str] = mapped_column(String(32), default="master", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CreationAsset(Base):
    __tablename__ = "creation_assets"
    __table_args__ = (
        Index("ix_creation_assets_user_status_updated", "user_id", "status", "updated_at"),
        Index("ix_creation_assets_project", "project_id"),
        Index("ix_creation_assets_purge_after", "purge_after"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("creation_projects.id", ondelete="SET NULL")
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), default="article", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)
    current_version_id: Mapped[str | None] = mapped_column(String(36))
    master_platform: Mapped[str] = mapped_column(String(32), default="master", nullable=False)
    tags: Mapped[Any] = mapped_column(JSON, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    trashed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    purge_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    trash_reason: Mapped[str | None] = mapped_column(String(32))


class CreationAssetVersion(Base):
    __tablename__ = "creation_asset_versions"
    __table_args__ = (
        UniqueConstraint("asset_id", "version_no", name="uq_creation_asset_versions_no"),
        Index("ix_creation_asset_versions_asset", "asset_id", "version_no"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    asset_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("creation_assets.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    parent_version_id: Mapped[str | None] = mapped_column(String(36))
    content_md: Mapped[str] = mapped_column(Text, default="", nullable=False)
    outline: Mapped[Any] = mapped_column(JSON, default=list, nullable=False)
    brief: Mapped[Any] = mapped_column(JSON, default=dict, nullable=False)
    citations: Mapped[Any] = mapped_column(JSON, default=list, nullable=False)
    source_ids: Mapped[Any] = mapped_column(JSON, default=list, nullable=False)
    model_source: Mapped[str | None] = mapped_column(String(16))
    model: Mapped[str | None] = mapped_column(String(200))
    prompt_version: Mapped[str | None] = mapped_column(String(64))
    tokens_in: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_by: Mapped[str] = mapped_column(String(16), default="user", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CreationResearchJob(Base):
    __tablename__ = "creation_research_jobs"
    __table_args__ = (
        Index("ix_creation_research_jobs_user_created", "user_id", "created_at"),
        Index("ix_creation_research_jobs_user_status", "user_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("creation_projects.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(String(32), default="queued", nullable=False)
    keywords: Mapped[Any] = mapped_column(JSON, default=list, nullable=False)
    exclusions: Mapped[Any] = mapped_column(JSON, default=list, nullable=False)
    engines: Mapped[Any] = mapped_column(JSON, default=list, nullable=False)
    depth: Mapped[str] = mapped_column(String(16), default="standard", nullable=False)
    language: Mapped[str] = mapped_column(String(16), default="zh", nullable=False)
    plan: Mapped[Any] = mapped_column(JSON, default=list, nullable=False)
    progress: Mapped[Any] = mapped_column(JSON, default=dict, nullable=False)
    total_queries: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completed_queries: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    pages_collected: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    pages_failed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)
    attention: Mapped[Any | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CreationJobEvent(Base):
    __tablename__ = "creation_job_events"
    __table_args__ = (
        UniqueConstraint("job_id", "seq", name="uq_creation_job_events_seq"),
        Index("ix_creation_job_events_job_seq", "job_id", "seq"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("creation_research_jobs.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    level: Mapped[str] = mapped_column(String(16), default="info", nullable=False)
    message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    data: Mapped[Any] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CreationSource(Base):
    __tablename__ = "creation_sources"
    __table_args__ = (
        UniqueConstraint("user_id", "canonical_url", name="uq_creation_sources_user_url"),
        Index("ix_creation_sources_user_trash_fetched", "user_id", "trashed_at", "fetched_at"),
        Index("ix_creation_sources_job", "job_id"),
        Index("ix_creation_sources_purge_after", "purge_after"),
        Index("ix_creation_sources_domain", "user_id", "domain"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    job_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("creation_research_jobs.id", ondelete="SET NULL")
    )
    project_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("creation_projects.id", ondelete="SET NULL")
    )
    url: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_url: Mapped[str] = mapped_column(Text, nullable=False)
    domain: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    title: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    author: Mapped[str | None] = mapped_column(String(255))
    published_at: Mapped[str | None] = mapped_column(String(64))
    language: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    kind: Mapped[str] = mapped_column(String(32), default="article", nullable=False)
    engine: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    excerpt: Mapped[str] = mapped_column(Text, default="", nullable=False)
    content_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    content_length: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    credibility: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    factors: Mapped[Any] = mapped_column(JSON, default=dict, nullable=False)
    metrics: Mapped[Any] = mapped_column(JSON, default=dict, nullable=False)
    tags: Mapped[Any] = mapped_column(JSON, default=list, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    trashed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    purge_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    trash_reason: Mapped[str | None] = mapped_column(String(32))


class CreationPublication(Base):
    __tablename__ = "creation_publications"
    __table_args__ = (
        Index("ix_creation_publications_user_created", "user_id", "created_at"),
        Index("ix_creation_publications_user_status", "user_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    asset_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("creation_assets.id", ondelete="SET NULL")
    )
    platform: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="queued", nullable=False)
    title: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    body: Mapped[str] = mapped_column(Text, default="", nullable=False)
    target_url: Mapped[str | None] = mapped_column(Text)
    browser_session_id: Mapped[str | None] = mapped_column(String(64))
    connection_id: Mapped[str | None] = mapped_column(String(64))
    published_url: Mapped[str | None] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))



class CreationMedia(Base):
    """Generated or uploaded image/video attached to a creation asset version."""

    __tablename__ = "creation_media"
    __table_args__ = (
        Index("ix_creation_media_user_created", "user_id", "created_at"),
        Index("ix_creation_media_asset_kind", "asset_id", "kind"),
        Index("ix_creation_media_user_sha", "user_id", "sha256"),
        Index("ix_creation_media_purge_after", "purge_after"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("creation_projects.id", ondelete="SET NULL")
    )
    asset_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("creation_assets.id", ondelete="CASCADE")
    )
    asset_version_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("creation_asset_versions.id", ondelete="SET NULL")
    )
    kind: Mapped[str] = mapped_column(String(16), default="inline", nullable=False)
    platform: Mapped[str] = mapped_column(String(32), default="master", nullable=False)
    role: Mapped[str] = mapped_column(String(16), default="generated", nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="ready", nullable=False)
    prompt: Mapped[str] = mapped_column(Text, default="", nullable=False)
    negative_prompt: Mapped[str] = mapped_column(Text, default="", nullable=False)
    provider_id: Mapped[str | None] = mapped_column(String(64))
    model: Mapped[str | None] = mapped_column(String(120))
    seed: Mapped[int | None] = mapped_column(BigInteger)
    width: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    height: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    mime: Mapped[str] = mapped_column(String(64), default="image/png", nullable=False)
    storage_key: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    meta: Mapped[Any] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    trashed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    purge_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CreationExport(Base):
    """Rendered layout export (WeChat HTML or Xiaohongshu card set)."""

    __tablename__ = "creation_exports"
    __table_args__ = (
        Index("ix_creation_exports_user_created", "user_id", "created_at"),
        Index("ix_creation_exports_asset", "asset_id"),
        Index("ix_creation_exports_expires", "expires_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    asset_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("creation_assets.id", ondelete="CASCADE"), nullable=False
    )
    asset_version_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("creation_asset_versions.id", ondelete="SET NULL")
    )
    target: Mapped[str] = mapped_column(String(16), nullable=False)
    style_id: Mapped[str] = mapped_column(String(32), default="default", nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    options: Mapped[Any] = mapped_column(JSON, default=dict, nullable=False)
    file_key: Mapped[str | None] = mapped_column(String(512))
    file_bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    files: Mapped[Any] = mapped_column(JSON, default=list, nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

class CreationChannel(Base):
    """User-defined publishing channel manifest stored outside the built-in presets."""

    __tablename__ = "creation_channels"
    __table_args__ = (
        UniqueConstraint("user_id", "slug", name="uq_creation_channels_user_slug"),
        Index("ix_creation_channels_user", "user_id", "enabled"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    slug: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    manifest: Mapped[Any] = mapped_column(JSON, default=dict, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class CreationBrandKit(Base):
    """Per-user voice and visual identity applied to generated content."""

    __tablename__ = "creation_brand_kits"
    __table_args__ = (UniqueConstraint("user_id", name="uq_creation_brand_kits_user"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    brand_label: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    accent_color: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    tone_prompt: Mapped[str] = mapped_column(Text, default="", nullable=False)
    xhs_cta_footer: Mapped[str] = mapped_column(Text, default="", nullable=False)
    wechat_signature_md: Mapped[str] = mapped_column(Text, default="", nullable=False)
    extras: Mapped[Any] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


__all__ = [
    "CreationAsset",
    "CreationAssetVersion",
    "CreationExport",
    "CreationJobEvent",
    "CreationMedia",
    "CreationProject",
    "CreationPublication",
    "CreationResearchJob",
    "CreationBrandKit",
    "CreationChannel",
    "CreationSource",
]
