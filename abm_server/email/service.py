from __future__ import annotations

import asyncio
import logging
import smtplib
from email.message import EmailMessage

from ..config import Settings

logger = logging.getLogger(__name__)

# The server cannot know which language a reader prefers (the console keeps it in
# the browser), so account mail carries both sides and lets the reader pick.
_SEPARATOR = "\n\n──────────\n\n"


def _bilingual(zh: str, en: str) -> str:
    return f"{zh.rstrip()}{_SEPARATOR}{en.strip()}"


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

    async def send_verification(self, *, to: str, link: str) -> None:
        await self.send(
            to=to,
            subject="验证你的 ABM 邮箱 / Verify your ABM email",
            body=_bilingual(
                "打开下面的链接验证你的 ABM 邮箱地址：\n\n"
                f"{link}\n\n"
                "如果这不是你本人注册的账号，请忽略这封邮件。",
                "Open this link to verify your ABM email address:\n\n"
                f"{link}\n\n"
                "If you did not create this account, ignore this message.",
            ),
        )

    async def send_password_reset(self, *, to: str, link: str) -> None:
        await self.send(
            to=to,
            subject="重置你的 ABM 密码 / Reset your ABM password",
            body=_bilingual(
                "打开下面的链接设置新的 ABM 密码：\n\n"
                f"{link}\n\n"
                "如果这不是你本人发起的操作，请忽略这封邮件。",
                "Open this link to choose a new ABM password:\n\n"
                f"{link}\n\n"
                "If you did not request this, ignore this message.",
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
    ) -> None:
        tool_calls = totals.get("toolCalls", 0)
        video_jobs = totals.get("videoJobs", 0)
        video_bytes = totals.get("videoBytes", 0)
        subject = (
            f"ABM 用量提醒：达到套餐配额 {threshold}% / usage alert: {threshold}% of plan quota"
        )
        await self.send(
            to=to,
            subject=subject,
            body=_bilingual(
                f"你的 ABM {plan} 套餐本月的某项配额已用到 {threshold}%。\n\n"
                f"工具调用：{tool_calls}\n"
                f"视频任务：{video_jobs}\n"
                f"视频中转字节：{video_bytes}\n\n"
                f"查看用量与套餐选项：{console_url}\n",
                f"Your ABM {plan} plan has reached {threshold}% of a monthly quota.\n\n"
                f"Tool calls: {tool_calls}\n"
                f"Video jobs: {video_jobs}\n"
                f"Video relay bytes: {video_bytes}\n\n"
                f"Review usage and plan options: {console_url}\n",
            ),
        )
