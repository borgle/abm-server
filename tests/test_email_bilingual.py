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
