"""Data coordinator for Pulse."""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import PulseClient, PulseError
from .const import CONF_EXCLUDE, DOMAIN, SCAN_INTERVAL_SECONDS
from .helpers import agents_by_key, containers_by_key, exclude_containers

_LOGGER = logging.getLogger(__name__)

type PulseConfigEntry = ConfigEntry[PulseCoordinator]


class PulseCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    config_entry: PulseConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: PulseConfigEntry, client: PulseClient
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            config_entry=entry,
            update_interval=timedelta(seconds=SCAN_INTERVAL_SECONDS),
        )
        self.client = client
        # (platform, kind, key, description key) of the entities already created.
        self.added: set[tuple[str, str, str, str]] = set()

    def is_new(self, *ident: str) -> bool:
        new = ident not in self.added
        self.added.add(ident)
        return new

    def forget(self, key: str) -> None:
        """Let an agent or container whose device was removed be added again."""
        self.added = {a for a in self.added if a[2] != key}

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            summary, agents, containers, alerts = await asyncio.gather(
                self.client.async_get_summary(),
                self.client.async_get_resources("agent"),
                self.client.async_get_resources("app-container"),
                self.client.async_get_alerts(),
            )
        except PulseError as err:
            raise UpdateFailed(str(err)) from err
        shown = exclude_containers(
            containers, self.config_entry.options.get(CONF_EXCLUDE, "")
        )
        return {
            "summary": summary,
            "agents": agents_by_key(agents),
            "containers": containers_by_key(shown),
            # Agents that report any container, excluded ones included.
            "container_hosts": {r.get("parentId") for r in containers},
            "alerts": alerts,
        }
