"""Deployment editions.

The open-source distribution ships the ``single`` edition only. The hosted
edition is delivered as a private package and is not part of the public source
tree; this module intentionally exposes capabilities, not implementations.
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request

from .errors import ApiError


@dataclass(frozen=True, slots=True)
class Edition:
    """Capability switches shared by the Python routes and the web client.

    ``plans`` means "paid plan tiers exist" (free/pro cards, ``/admin/plans``
    endpoints from the cloud package). The ``/admin/plans`` *page* exists in both
    editions: the single edition uses it to edit the local model binding, and it
    branches on ``multi_user`` rather than on ``plans``.
    """

    name: str
    multi_user: bool
    self_registration: bool
    plans: bool
    approvals: bool
    audit: bool
    admin_users: bool
    billing: bool

    def capability(self, name: str) -> bool:
        return bool(getattr(self, name, False))


SINGLE = Edition(
    name="single",
    multi_user=False,
    self_registration=False,
    plans=False,
    approvals=False,
    # The audit trail is local to this server (no cloud dependency), so the
    # single edition can still show what the administrator changed.
    audit=True,
    admin_users=False,
    billing=False,
)

HOSTED = Edition(
    name="hosted",
    multi_user=True,
    self_registration=True,
    plans=True,
    approvals=True,
    audit=True,
    admin_users=True,
    billing=True,
)

EDITIONS = {"single": SINGLE, "hosted": HOSTED}


def resolve_edition(name: str) -> Edition:
    key = (name or "hosted").strip().lower()
    edition = EDITIONS.get(key)
    if edition is None:
        raise RuntimeError(f"Unknown ABM_EDITION {name!r}; expected one of {sorted(EDITIONS)}")
    if edition.multi_user:
        # Imported lazily so ``editions`` can be imported from ``spi`` itself.
        from .spi import hosted_plugin_available

        if not hosted_plugin_available():
            raise RuntimeError(
                "ABM_EDITION=hosted requires a hosted edition plugin. "
                "Install the private abm-cloud package (abm.edition_plugins entry point)."
            )
    return edition


def require_capability(name: str):
    """Reject routes that do not exist in the current edition."""

    async def dependency(request: Request) -> None:
        edition = getattr(request.app.state, "edition", HOSTED)
        if not edition.capability(name):
            raise ApiError(404, "ABM_NOT_FOUND", "Not found.")

    return dependency
