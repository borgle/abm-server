"""Declarative browser playbooks driven by channel manifests.

Steps are ordinary gateway tool calls so the Chrome extension needs no new
endpoint for custom channels. Operators can override a channel's steps at
runtime through the ``creation_playbooks`` system config entry.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..extension_gateway import GatewayCallError
from ..models import SystemConfig
from .channels.manifest import ChannelManifest, PlaybookStep, PublishPlaybook
from .publish import _WECHAT_AUTOFILL_SCRIPT, _XHS_AUTOFILL_SCRIPT, _ZHIHU_AUTOFILL_SCRIPT

PLAYBOOK_SETTING = "creation_playbooks"

BUILTIN_SCRIPTS = {
    "builtin:xiaohongshu": _XHS_AUTOFILL_SCRIPT,
    "builtin:wechat": _WECHAT_AUTOFILL_SCRIPT,
    "builtin:zhihu": _ZHIHU_AUTOFILL_SCRIPT,
}

_FILL_SCRIPT = """
(() => {
  const el = document.querySelector(%(selector)s);
  if (!el) return {ok: false, reason: "selector_not_found"};
  const value = %(value)s;
  el.focus();
  if (el.isContentEditable) {
    el.innerText = value;
  } else {
    const proto = el instanceof HTMLTextAreaElement
      ? HTMLTextAreaElement.prototype
      : (el instanceof HTMLInputElement ? HTMLInputElement.prototype : null);
    const setter = proto && Object.getOwnPropertyDescriptor(proto, "value");
    if (setter && setter.set) setter.set.call(el, value); else el.value = value;
  }
  el.dispatchEvent(new Event("input", {bubbles: true}));
  el.dispatchEvent(new Event("change", {bubbles: true}));
  return {ok: true};
})()
"""

_CLIPBOARD_SCRIPT = """
(async () => {
  const text = %(value)s;
  try {
    await navigator.clipboard.writeText(text);
    return {ok: true, mode: "clipboard"};
  } catch (err) {
    return {ok: false, reason: String(err)};
  }
})()
"""


def _js(value: str) -> str:
    import json

    return json.dumps(value)


@dataclass(slots=True)
class StepResult:
    action: str
    status: str
    detail: str = ""


@dataclass(slots=True)
class PlaybookRun:
    channel_id: str
    status: str = "ready"
    steps: list[StepResult] = field(default_factory=list)
    error_code: str | None = None
    error_message: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == "ready"

    def as_dict(self) -> dict[str, Any]:
        return {
            "channelId": self.channel_id,
            "status": self.status,
            "steps": [
                {"action": item.action, "status": item.status, "detail": item.detail}
                for item in self.steps
            ],
            "errorCode": self.error_code,
            "errorMessage": self.error_message,
        }


def _format(template: str, payload: dict[str, Any]) -> str:
    if not template:
        return ""
    try:
        strings = {key: value for key, value in payload.items() if isinstance(value, str)}
        return template.format(**strings)
    except (KeyError, IndexError, ValueError):
        return template


def _step_from_dict(data: dict[str, Any]) -> PlaybookStep:
    return PlaybookStep(
        action=str(data.get("action") or ""),
        selector=str(data.get("selector") or ""),
        script=str(data.get("script") or ""),
        value=str(data.get("value") or ""),
        timeout_ms=int(data.get("timeoutMs") or data.get("timeout_ms") or 12000),
        optional=bool(data.get("optional", True)),
        wait_ms=int(data.get("waitMs") or data.get("wait_ms") or 0),
    )


def _apply_override(playbook: PublishPlaybook, override: dict[str, Any]) -> PublishPlaybook:
    steps = override.get("steps")
    merged = PublishPlaybook(
        editor_url=str(
            override.get("editorUrl")
            or override.get("editor_url")
            or playbook.editor_url
        ),
        steps=(
            [_step_from_dict(item) for item in steps]
            if steps is not None
            else list(playbook.steps)
        ),
        clipboard_fallback=bool(override.get("clipboardFallback", playbook.clipboard_fallback)),
        success_selectors=list(override.get("successSelectors") or playbook.success_selectors),
    )
    merged.validate()
    return merged


async def load_playbook_overrides(session: AsyncSession) -> dict[str, dict[str, Any]]:
    row = await session.get(SystemConfig, PLAYBOOK_SETTING)
    if row is None or not isinstance(row.value, dict):
        return {}
    return {
        str(key): value
        for key, value in row.value.items()
        if isinstance(value, dict)
    }


class PlaybookRunner:
    """Execute a channel publish playbook over the extension gateway."""

    def __init__(self, gateway: Any) -> None:
        self.gateway = gateway

    async def run(
        self,
        manifest: ChannelManifest,
        *,
        connection_id: str,
        context: dict[str, Any],
        payload: dict[str, Any],
        overrides: dict[str, dict[str, Any]] | None = None,
    ) -> PlaybookRun:
        playbook = manifest.publish
        if overrides:
            override = overrides.get(manifest.id)
            if isinstance(override, dict):
                playbook = _apply_override(playbook, override)
        playbook.validate()
        run = PlaybookRun(channel_id=manifest.id)
        steps = list(playbook.steps)
        if playbook.editor_url and not any(step.action == "navigate" for step in steps):
            steps.insert(
                0,
                PlaybookStep(
                    action="navigate",
                    value=playbook.editor_url,
                    optional=False,
                    timeout_ms=45_000,
                ),
            )

        for step in steps:
            try:
                result = await self._run_step(
                    step,
                    connection_id=connection_id,
                    context=context,
                    payload=payload,
                )
            except GatewayCallError as exc:
                if step.optional:
                    run.steps.append(StepResult(step.action, "skipped", exc.code))
                    continue
                run.status = "failed"
                run.error_code = exc.code
                run.error_message = exc.message
                run.steps.append(StepResult(step.action, "failed", exc.code))
                return run
            except Exception as exc:  # pragma: no cover - defensive
                if step.optional:
                    run.steps.append(StepResult(step.action, "skipped", str(exc)))
                    continue
                run.status = "failed"
                run.error_code = "ABM_PLAYBOOK_FAILED"
                run.error_message = str(exc)
                run.steps.append(StepResult(step.action, "failed", str(exc)))
                return run
            status, detail = result
            run.steps.append(StepResult(step.action, status, detail))
            if status == "failed" and not step.optional:
                run.status = "failed"
                return run
        return run

    async def _call(
        self,
        connection_id: str,
        context: dict[str, Any],
        name: str,
        arguments: dict[str, Any],
        timeout_ms: int,
    ) -> Any:
        call = self.gateway.call_tool(
            connection_id=connection_id,
            name=name,
            arguments=arguments,
            context=context,
        )
        return await asyncio.wait_for(call, timeout=max(1.0, timeout_ms / 1000 + 5))

    async def _run_step(
        self,
        step: PlaybookStep,
        *,
        connection_id: str,
        context: dict[str, Any],
        payload: dict[str, Any],
    ) -> tuple[str, str]:
        action = step.action
        if action == "navigate":
            url = _format(step.value or step.selector, payload)
            await self._call(
                connection_id,
                context,
                "browser_navigate",
                {
                    "url": url,
                    "waitUntil": "domcontentloaded",
                    "timeout": step.timeout_ms,
                    "background": False,
                },
                step.timeout_ms,
            )
            return "done", url
        if action == "set_files":
            files = payload.get("files") or []
            if not files:
                return "skipped", "no_files"
            await self._call(
                connection_id,
                context,
                "browser_set_files",
                {
                    "selector": step.selector or 'input[type="file"]',
                    "files": files,
                    "timeout": step.timeout_ms,
                },
                step.timeout_ms,
            )
            return "done", f"{len(files)} file(s)"
        if action == "inject_script":
            code = BUILTIN_SCRIPTS.get(step.script, step.script)
            if not code:
                return "skipped", "empty_script"
            args = dict(payload)
            args.pop("files", None)
            await self._call(
                connection_id,
                context,
                "browser_inject_script",
                {"code": code, "args": args},
                step.timeout_ms,
            )
            return "done", "injected"
        if action == "fill":
            value = _format(step.value, payload) or str(payload.get("body") or "")
            code = _FILL_SCRIPT % {"selector": _js(step.selector), "value": _js(value)}
            try:
                await self._call(
                    connection_id,
                    context,
                    "browser_inject_script",
                    {"code": code, "args": {}},
                    step.timeout_ms,
                )
            except GatewayCallError:
                if step.optional:
                    return await self._clipboard(step, connection_id, context, value)
                raise
            return "done", "filled"
        if action == "clipboard":
            value = _format(step.value, payload) or str(payload.get("body") or "")
            return await self._clipboard(step, connection_id, context, value)
        if action == "wait":
            await asyncio.sleep(max(0, step.wait_ms) / 1000)
            return "done", f"{step.wait_ms}ms"
        return "skipped", f"unknown_action:{action}"

    async def _clipboard(
        self,
        step: PlaybookStep,
        connection_id: str,
        context: dict[str, Any],
        value: str,
    ) -> tuple[str, str]:
        code = _CLIPBOARD_SCRIPT % {"value": _js(value)}
        try:
            await self._call(
                connection_id,
                context,
                "browser_inject_script",
                {"code": code, "args": {}},
                step.timeout_ms,
            )
        except GatewayCallError:
            if step.optional:
                return "skipped", "clipboard_unavailable"
            raise
        return "done", "clipboard"


__all__ = [
    "BUILTIN_SCRIPTS",
    "PLAYBOOK_SETTING",
    "PlaybookRun",
    "PlaybookRunner",
    "StepResult",
    "load_playbook_overrides",
]
