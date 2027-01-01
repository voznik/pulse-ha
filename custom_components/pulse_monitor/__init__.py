"""Pulse monitoring integration."""

from __future__ import annotations

from collections import Counter

from homeassistant.const import CONF_URL, CONF_VERIFY_SSL, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceEntry

from .api import PulseClient
from .const import CONF_API_TOKEN, DOMAIN, STALE_POLLS
from .coordinator import PulseConfigEntry, PulseCoordinator
from .helpers import (
    HOST_PREFIX,
    count_missing,
    display_name,
    is_stale,
    legacy_agent_id,
)

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: PulseConfigEntry) -> bool:
    session = async_get_clientsession(hass, entry.data[CONF_VERIFY_SSL])
    client = PulseClient(session, entry.data[CONF_URL], entry.data[CONF_API_TOKEN])
    coordinator = PulseCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    # Registered before the platforms, so it runs before they add entities.
    _watch_agent_devices(hass, entry, coordinator)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _watch_stale_containers(hass, entry, coordinator)
    return True


def _watch_agent_devices(
    hass: HomeAssistant, entry: PulseConfigEntry, coordinator: PulseCoordinator
) -> None:
    """Migrate agent devices now and whenever an agent shows up later."""

    @callback
    def _migrate() -> None:
        _migrate_agent_devices(hass, entry, coordinator.data["agents"])

    entry.async_on_unload(coordinator.async_add_listener(_migrate))
    _migrate()


def _migrate_agent_devices(
    hass: HomeAssistant, entry: PulseConfigEntry, agents: dict
) -> None:
    """Move devices identified by a Pulse resource id to the hostname key.

    No device is removed: leftovers can be deleted in the UI.
    """
    dev_reg = dr.async_get(hass)
    devices = dr.async_entries_for_config_entry(dev_reg, entry.entry_id)
    known = {i for d in devices for dom, i in d.identifiers if dom == DOMAIN}
    pending = {
        key: agent
        for key, agent in agents.items()
        if key.startswith(HOST_PREFIX) and key not in known
    }
    if not pending:
        return
    ent_reg = er.async_get(hass)
    legacy = {
        old: d for d in devices if (old := legacy_agent_id(d.identifiers, DOMAIN))
    }
    live_ids = {agent["id"] for agent in agents.values()}
    names = Counter(map(display_name, agents.values()))
    for key, agent in pending.items():
        name = display_name(agent)
        old = agent["id"]
        if old not in legacy:
            same = [i for i, d in legacy.items() if d.name == name]
            if len(same) != 1 or names[name] != 1 or same[0] in live_ids:
                continue
            old = same[0]
        device = legacy.pop(old)
        prefix = f"{entry.entry_id}_{old}_"
        for ent in er.async_entries_for_device(
            ent_reg, device.id, include_disabled_entities=True
        ):
            if ent.unique_id.startswith(prefix):
                suffix = ent.unique_id.removeprefix(prefix)
                ent_reg.async_update_entity(
                    ent.entity_id, new_unique_id=f"{entry.entry_id}_{key}_{suffix}"
                )
        dev_reg.async_update_device(device.id, new_identifiers={(DOMAIN, key)})


def _watch_stale_containers(
    hass: HomeAssistant, entry: PulseConfigEntry, coordinator: PulseCoordinator
) -> None:
    """Remove container devices that stayed gone for STALE_POLLS polls."""
    missing: dict[str, int] = {}

    @callback
    def _check() -> None:
        nonlocal missing
        if not coordinator.last_update_success:
            return
        dev_reg = dr.async_get(hass)
        devices = dr.async_entries_for_config_entry(dev_reg, entry.entry_id)
        keys = {d.id: i for d in devices for dom, i in d.identifiers if dom == DOMAIN}
        # Only containers have a parent device: agents and the fleet are never candidates.
        parents = {
            keys[d.id]: keys.get(d.via_device_id)
            for d in devices
            if d.via_device_id and d.id in keys
        }
        missing, remove = count_missing(
            missing, parents, coordinator.data, STALE_POLLS
        )
        for device_id, key in keys.items():
            if key in remove:
                dev_reg.async_remove_device(device_id)
                coordinator.forget(key)

    entry.async_on_unload(coordinator.async_add_listener(_check))


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: PulseConfigEntry, device_entry: DeviceEntry
) -> bool:
    coordinator = entry.runtime_data
    stale = is_stale(
        device_entry.identifiers, coordinator.data, entry.entry_id, DOMAIN
    )
    if stale:
        for _, key in device_entry.identifiers:
            coordinator.forget(key)
    return stale


async def async_unload_entry(hass: HomeAssistant, entry: PulseConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
