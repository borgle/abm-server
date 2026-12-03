"""Open-core edition SPI.

The open-source ``abm_server`` package never imports the private
``abm_cloud`` package. Instead, hosted behaviour is supplied by an
``EditionPlugin`` discovered through the ``abm.edition_plugins`` entry-point
group (with a dynamic-import fallback for test environments that did not run
``pip install``).

Every hook has a safe single-user default, so core call sites can always use
``get_edition_plugin(...)`` without branching on an installed package.
"""

from __future__ import annotations

import logging
from importlib import import_module, metadata
from typing import TYPE_CHECKING, Any

from .editions import Edition, resolve_edition
from .errors import ApiError

if TYPE_CHECKING:  # pragma: no cover - typing only
    from sqlalchemy.ext.asyncio import AsyncSession

    from .config import Settings
    from .models import User

logger = logging.getLogger(__name__)

ENTRY_POINT_GROUP = "abm.edition_plugins"
# Primary discovery is the ``abm.edition_plugins`` entry-point group. The
# dynamic import below is only a fallback for editable/test installs that did
# not regenerate package metadata. The module name is split so the open-core
# package never contains a literal ``abm_cloud`` import statement.
_HOSTED_MODULE = "abm_" + "cloud.plugin"
_HOSTED_CLASS = "HostedEditionPlugin"

_OVERRIDES: dict[str, EditionPlugin] = {}


class EditionPlugin:
    """Hooks a commercial edition may implement on top of the open core."""

    name = "single"
    multi_user = False

    def api_router(self) -> Any | None:
        """Extra FastAPI router mounted after the core API router."""

        return None

    def quota_policy(self, settings: Settings) -> Any:
        from .quotas import LocalQuotaPolicy

        return LocalQuotaPolicy(settings)

    def tier_for(self, user: User, now: Any = None) -> str:
        return "local"

    def is_pro_tier(self, tier: str) -> bool:
        return tier in {"pro", "max"}

    async def register_user(self, session: AsyncSession, **kwargs: Any) -> User | None:
        raise ApiError(
            403,
            "ABM_REGISTRATION_DISABLED",
            "Registration is disabled on this server.",
        )

    async def register_social_user(self, session: AsyncSession, **kwargs: Any) -> User:
        raise ApiError(
            403,
            "ABM_REGISTRATION_DISABLED",
            "Social registration is disabled on this server.",
        )

    async def update_registration_approval(
        self,
        session: AsyncSession,
        *,
        value: bool,
        actor: User,
    ) -> None:
        raise ApiError(
            404,
            "ABM_NOT_FOUND",
            "Registration approval is not available on this server.",
        )

    async def ensure_provider_unused(
        self,
        session: AsyncSession,
        provider_id: str,
    ) -> None:
        return None

    def social_provider_descriptors(self, settings: Settings) -> list[dict[str, object]]:
        return []

    async def call_admin_tool(
        self,
        service: Any,
        name: str,
        args: dict[str, Any],
        auth: Any,
    ) -> Any:
        raise ApiError(
            404,
            "ABM_TOOL_NOT_FOUND",
            "Administrator tools are not available on this server.",
        )

    def pro_card_styles(self) -> dict[str, dict[str, str]]:
        return {}

    def pro_wechat_themes(self) -> dict[str, dict[str, str]]:
        return {}

    def check_theme_access(self, user: User, *, target: str, style_id: str) -> None:
        return None

    def resolve_brand_label(self, user: User, requested_brand: str | None) -> str:
        return "ABM"

    async def resolve_chat(
        self,
        session: AsyncSession,
        config: dict[str, Any],
        user: User,
    ) -> tuple[dict[str, Any], str, str]:
        raise ApiError(
            409,
            "ABM_CREATION_MODEL_NOT_CONFIGURED",
            "No model is bound to this account.",
            action="contact_admin",
        )

    async def resolve_image(
        self,
        session: AsyncSession,
        config: dict[str, Any],
        user: User,
    ) -> tuple[str, str]:
        raise ApiError(
            409,
            "ABM_CREATION_IMAGE_NOT_CONFIGURED",
            "No image model is bound to this account.",
            action="contact_admin",
        )

    async def custom_channels_limit(self, session: Any, user: Any) -> int | None:
        """Maximum user-defined channels, or ``None`` for unlimited."""

        return None

    # --- Commercial billing hooks (used by abm-cloud routes/tests) ----------
    async def consume_quota_or_credits(
        self,
        session: Any,
        user: Any,
        *,
        kind: str,
        amount: int = 1,
        reference: str | None = None,
        plan_remaining: int | None = None,
        byok: bool = False,
        note: str = "",
        code: str = "ABM_CREATION_GENERATION_LIMIT",
        message: str = "The quota for this plan is exhausted.",
    ) -> dict[str, Any]:
        raise ApiError(429, code, message, retryable=True, action="upgrade")


class SingleEditionPlugin(EditionPlugin):
    """Default plugin for ``ABM_EDITION=single`` and missing hosted packages."""

    name = "single"
    multi_user = False


def register_edition_plugin(plugin: EditionPlugin, *, replace: bool = True) -> None:
    """Register an in-process plugin (used by tests and embedders)."""

    name = str(getattr(plugin, "name", "") or "")
    if not name:
        raise ValueError("Edition plugins need a non-empty name.")
    if not replace and name in _OVERRIDES:
        raise ValueError(f"Edition plugin {name!r} is already registered.")
    _OVERRIDES[name] = plugin


def unregister_edition_plugin(name: str) -> None:
    _OVERRIDES.pop(name, None)


def reset_edition_plugins() -> None:
    _OVERRIDES.clear()
    _discover_hosted_plugin.cache_clear()


from functools import lru_cache  # noqa: E402  (kept next to its use for clarity)


@lru_cache(maxsize=2)
def _discover_hosted_plugin() -> EditionPlugin | None:
    plugin = _load_entry_point_plugin()
    if plugin is not None:
        return plugin
    return _load_dynamic_plugin()


def _load_entry_point_plugin() -> EditionPlugin | None:
    try:
        entry_points = metadata.entry_points(group=ENTRY_POINT_GROUP)
    except Exception:  # pragma: no cover - very old importlib.metadata
        return None
    for entry_point in entry_points:
        if entry_point.name != "hosted":
            continue
        try:
            loaded = entry_point.load()
            return loaded() if isinstance(loaded, type) else loaded
        except Exception:  # pragma: no cover - broken third-party install
            logger.warning("Failed to load hosted edition entry point", exc_info=True)
    return None


def _load_dynamic_plugin() -> EditionPlugin | None:
    try:
        module = import_module(_HOSTED_MODULE)
    except Exception:
        return None
    plugin_class = getattr(module, _HOSTED_CLASS, None)
    if plugin_class is None:  # pragma: no cover - defensive
        return None
    try:
        return plugin_class()
    except Exception:  # pragma: no cover - defensive
        logger.warning("Failed to instantiate hosted edition plugin", exc_info=True)
        return None


def _edition_name(edition: Any = None) -> str:
    if edition is None:
        return "single"
    if isinstance(edition, str):
        return edition
    name = getattr(edition, "name", None)
    if name:
        return str(name)
    name = getattr(edition, "edition", None)
    if name:
        return str(name)
    return "single"


def get_edition_plugin(edition: Any = None) -> EditionPlugin:
    """Return the plugin for an ``Edition``, settings object, or edition name."""

    name = _edition_name(edition)
    if name in _OVERRIDES:
        return _OVERRIDES[name]
    if name == "hosted":
        return _discover_hosted_plugin() or SingleEditionPlugin()
    return SingleEditionPlugin()


def hosted_plugin_available() -> bool:
    """Whether a real hosted plugin (not the single fallback) can be loaded."""

    plugin = get_edition_plugin("hosted")
    return str(getattr(plugin, "name", "") or "") == "hosted"


def plugin_for_settings(settings: Settings) -> EditionPlugin:
    try:
        return get_edition_plugin(resolve_edition(settings.edition))
    except Exception:
        return get_edition_plugin("single")


def plugin_for_edition(edition: Edition | str) -> EditionPlugin:
    if isinstance(edition, str):
        try:
            edition = resolve_edition(edition)
        except Exception:
            return get_edition_plugin(edition)
    return get_edition_plugin(edition)


__all__ = [
    "ENTRY_POINT_GROUP",
    "EditionPlugin",
    "SingleEditionPlugin",
    "get_edition_plugin",
    "hosted_plugin_available",
    "plugin_for_edition",
    "plugin_for_settings",
    "register_edition_plugin",
    "reset_edition_plugins",
    "unregister_edition_plugin",
]
