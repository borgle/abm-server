from __future__ import annotations

import asyncio
from typing import Any

from abm_server.creation.channels.manifest import ChannelManifest
from abm_server.creation.playbook import PlaybookRunner


class FakeGateway:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.fail: set[str] = set()

    async def call_tool(self, **kwargs: Any) -> dict[str, Any]:
        name = kwargs["name"]
        self.calls.append((name, kwargs["arguments"]))
        if name in self.fail:
            raise RuntimeError("boom")
        return {"ok": True}


def test_runner_executes_declarative_steps() -> None:
    manifest = ChannelManifest.from_dict(
        {
            "id": "demo",
            "name": "Demo",
            "publish": {
                "editorUrl": "https://example.com/new",
                "steps": [
                    {"action": "fill", "selector": "#title", "value": "{title}"},
                    {"action": "clipboard", "value": "{body}", "optional": True},
                ],
            },
        }
    )
    gateway = FakeGateway()
    result = asyncio.run(
        PlaybookRunner(gateway).run(
            manifest,
            connection_id="c1",
            context={"user_id": "u1"},
            payload={"title": "Hi", "body": "Body"},
        )
    )
    assert result.ok is True
    names = [name for name, _ in gateway.calls]
    assert names[0] == "browser_navigate"
    assert "browser_inject_script" in names
    assert names[-1] == "browser_inject_script"


def test_runner_marks_failure_when_required_step_fails() -> None:
    manifest = ChannelManifest.from_dict(
        {
            "id": "demo2",
            "name": "Demo",
            "publish": {
                "steps": [
                    {"action": "fill", "selector": "#x", "value": "1", "optional": False}
                ]
            },
        }
    )
    gateway = FakeGateway()
    gateway.fail.add("browser_inject_script")
    result = asyncio.run(
        PlaybookRunner(gateway).run(
            manifest,
            connection_id="c1",
            context={},
            payload={},
        )
    )
    assert result.ok is False
    assert result.status == "failed"
