from __future__ import annotations

import asyncio
import logging
import smtplib
from email.message import EmailMessage

from ..config import Settings

logger = logging.getLogger(__name__)

# Accounts store their UI language (``users.locale``), so mail normally goes out
# in one language. When the account never told us, both sides ship separated by
# this rule and the reader picks.
_SEPARATOR = "\n\n──────────\n\n"


def _pick(locale: str | None, *, zh: str, en: str) -> str:
    """Subject line in the recipient's language; both when we do not know it."""
    if locale == "zh":
        return zh
    if locale == "en":
        return en
    return f"{zh} / {en}"


def _pick_bilingual(locale: str | None, *, zh: str, en: str) -> str:
    """Body in the recipient's language; both when we do not know it."""
    if locale == "zh":
        return zh
    if locale == "en":
        return en
    return f"{zh}{_SEPARATOR}{en}"


class EmailService:
    """Small SMTP wrapper with a log-only mode for local development."""

    def __init__(self, settings: Settings):
        self.settings = settings

    async def send(self, *, to: str, subject: str, body: str) -> None:
        message = EmailMessage()
        message["From"] = self.settings.smtp_from
        message["To"] = to
        message["Subject"] = subject
        message.set_content(body)

        if self.settings.email_mode != "smtp" or not self.settings.smtp_host:
            logger.info(
                "Email (log mode) to=%s subject=%s\n%s",
                to,
                subject,
                body,
            )
            return

        await asyncio.to_thread(self._send_smtp, message)

    def _send_smtp(self, message: EmailMessage) -> None:
        settings = self.settings
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as client:
            if settings.smtp_starttls:
                client.starttls()
            if settings.smtp_username:
                client.login(settings.smtp_username, settings.smtp_password)
            client.send_message(message)
        logger.info("Email sent to %s", message["To"])

    async def send_verification(self, *, to: str, link: str, locale: str | None = None) -> None:
        await self.send(
            to=to,
            subject=_pick(
                locale,
                zh="验证你的 ABM 邮箱",
                en="Verify your ABM email",
            ),
            body=_pick_bilingual(
                locale,
                zh=(
                    "打开下面的链接验证你的 ABM 邮箱：\n\n"
                    f"{link}\n\n"
                    "如果这不是你本人注册的账号，请忽略这封邮件。"
                ),
                en=(
                    "Open this link to verify your ABM email address:\n\n"
                    f"{link}\n\n"
                    "If you did not create this account, ignore this message."
                ),
            ),
        )

    async def send_password_reset(self, *, to: str, link: str, locale: str | None = None) -> None:
        await self.send(
            to=to,
            subject=_pick(
                locale,
                zh="重置你的 ABM 密码",
                en="Reset your ABM password",
            ),
            body=_pick_bilingual(
                locale,
                zh=(
                    "打开下面的链接设置新的 ABM 密码：\n\n"
                    f"{link}\n\n"
                    "如果这不是你本人发起的操作，请忽略这封邮件。"
                ),
                en=(
                    "Open this link to choose a new ABM password:\n\n"
                    f"{link}\n\n"
                    "If you did not request this, ignore this message."
                ),
            ),
        )

    async def send_usage_alert(
        self,
        *,
        to: str,
        threshold: int,
        plan: str,
        totals: dict[str, int],
        console_url: str,
        locale: str | None = None,
    ) -> None:
        tool_calls = totals.get("toolCalls", 0)
        video_jobs = totals.get("videoJobs", 0)
        video_bytes = totals.get("videoBytes", 0)
        await self.send(
            to=to,
            subject=_pick(
                locale,
                zh=f"ABM 用量提醒：已达到套餐配额的 {threshold}%",
                en=f"ABM usage alert: {threshold}% of plan quota",
            ),
            body=_pick_bilingual(
                locale,
                zh=(
                    f"你的 ABM {plan} 套餐某项月度配额已达到 {threshold}%。\n\n"
                    f"工具调用：{tool_calls}\n"
                    f"视频任务：{video_jobs}\n"
                    f"视频中转字节：{video_bytes}\n\n"
                    f"查看用量与套餐选项：{console_url}\n"
                ),
                en=(
                    f"Your ABM {plan} plan has reached {threshold}% of a monthly quota.\n\n"
                    f"Tool calls: {tool_calls}\n"
                    f"Video jobs: {video_jobs}\n"
                    f"Video relay bytes: {video_bytes}\n\n"
                    f"Review usage and plan options: {console_url}\n"
                ),
            ),
        )
