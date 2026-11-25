from __future__ import annotations

import pytest

from abm_server.email.service import EmailService


class _Recorder(EmailService):
    def __init__(self) -> None:
        self.sent: list[dict[str, str]] = []

    async def send(self, *, to: str, subject: str, body: str) -> None:  # type: ignore[override]
        self.sent.append({"to": to, "subject": subject, "body": body})


def _has_cjk(text: str) -> bool:
    return any("\u4e00" <= char <= "\u9fff" for char in text)


@pytest.mark.asyncio
async def test_verification_mail_carries_both_languages() -> None:
    service = _Recorder()
    await service.send_verification(to="a@b.c", link="https://example.com/verify?token=t")
    sent = service.sent[0]
    assert _has_cjk(sent["subject"]) and "Verify" in sent["subject"]
    assert _has_cjk(sent["body"]) and "verify your ABM email" in sent["body"]
    assert sent["body"].count("https://example.com/verify?token=t") == 2


@pytest.mark.asyncio
async def test_password_reset_mail_carries_both_languages() -> None:
    service = _Recorder()
    await service.send_password_reset(to="a@b.c", link="https://example.com/reset?token=t")
    sent = service.sent[0]
    assert _has_cjk(sent["subject"]) and "Reset" in sent["subject"]
    assert _has_cjk(sent["body"]) and "choose a new ABM password" in sent["body"]


@pytest.mark.asyncio
async def test_usage_alert_mail_carries_both_languages() -> None:
    service = _Recorder()
    await service.send_usage_alert(
        to="a@b.c",
        threshold=80,
        plan="pro",
        totals={"toolCalls": 12, "videoJobs": 3, "videoBytes": 4096},
        console_url="https://example.com/console/usage",
    )
    sent = service.sent[0]
    assert "80%" in sent["subject"]
    assert _has_cjk(sent["body"]) and "Tool calls: 12" in sent["body"]
    assert "Video relay bytes: 4096" in sent["body"]


@pytest.mark.asyncio
async def test_known_locale_sends_one_language_only() -> None:
    service = _Recorder()
    await service.send_verification(to="a@b.c", link="https://example.com/v?t=1", locale="en")
    english = service.sent[0]
    assert english["subject"] == "Verify your ABM email"
    assert not _has_cjk(english["subject"]) and not _has_cjk(english["body"])

    await service.send_password_reset(to="a@b.c", link="https://example.com/r?t=1", locale="zh")
    chinese = service.sent[1]
    assert chinese["subject"] == "重置你的 ABM 密码"
    assert _has_cjk(chinese["body"]) and "Open this link" not in chinese["body"]


@pytest.mark.asyncio
async def test_usage_alert_follows_the_account_locale() -> None:
    service = _Recorder()
    await service.send_usage_alert(
        to="a@b.c",
        threshold=90,
        plan="pro",
        totals={"toolCalls": 5, "videoJobs": 1, "videoBytes": 2048},
        console_url="https://example.com/console/usage",
        locale="en",
    )
    sent = service.sent[0]
    assert sent["subject"] == "ABM usage alert: 90% of plan quota"
    assert "Tool calls: 5" in sent["body"]
    assert not _has_cjk(sent["body"])
