"""Pulse binary sensors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import helpers as h
from .coordinator import PulseConfigEntry, PulseCoordinator
from .entity import PulseEntity


@dataclass(frozen=True, kw_only=True)
class PulseBinaryDescription(BinarySensorEntityDescription):
    value_fn: Callable[[Any], bool | None]
    attrs_fn: Callable[[Any], dict[str, Any]] | None = None


UPDATE_AVAILABLE = PulseBinaryDescription(
    key="update_available",
    translation_key="update_available",
    device_class=BinarySensorDeviceClass.UPDATE,
    value_fn=h.update_available,
)
OOM_KILLED = PulseBinaryDescription(
    key="oom_killed",
    translation_key="oom_killed",
    device_class=BinarySensorDeviceClass.PROBLEM,
    entity_category=EntityCategory.DIAGNOSTIC,
    value_fn=h.oom_killed,
)
ONLINE = PulseBinaryDescription(
    key="online",
    translation_key="online",
    device_class=BinarySensorDeviceClass.CONNECTIVITY,
    value_fn=h.is_online,
)
RUNNING = PulseBinaryDescription(
    key="running",
    translation_key="running",
    device_class=BinarySensorDeviceClass.RUNNING,
    value_fn=h.container_running,
    attrs_fn=h.container_attrs,
)
PROBLEM = PulseBinaryDescription(
    key="problem",
    translation_key="problem",
    device_class=BinarySensorDeviceClass.PROBLEM,
    value_fn=h.problem,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PulseConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data

    @callback
    def _add_new() -> None:
        data = coordinator.data
        # Agents first so container via_device targets exist.
        entities: list[BinarySensorEntity] = [
            PulseBinarySensor(coordinator, d, kind, rid)
            for kind, descriptions in (
                ("agents", (ONLINE,)),
                ("containers", (RUNNING, UPDATE_AVAILABLE, OOM_KILLED)),
            )
            for rid in data[kind]
            for d in descriptions
            if coordinator.is_new("binary_sensor", kind, rid, d.key)
        ]

        for rid, agent in data["agents"].items():
            for m in h.get(agent, "agent", "sensors", "custom") or []:
                mid = m.get("id")
                if not mid or m.get("kind") != "boolean":
                    continue
                desc = BinarySensorEntityDescription(
                    key=f"custom_{mid}",
                    name=h.custom_name(m),
                )
                if coordinator.is_new("binary_sensor", "agents", rid, desc.key):
                    entities.append(
                        PulseCustomBinarySensor(coordinator, desc, rid, mid)
                    )

        if entities:
            async_add_entities(entities)

    async_add_entities([PulseBinarySensor(coordinator, PROBLEM, None, None)])
    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class PulseBinarySensor(PulseEntity, BinarySensorEntity):
    entity_description: PulseBinaryDescription

    @property
    def is_on(self) -> bool | None:
        src = self.source
        return None if src is None else self.entity_description.value_fn(src)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        fn = self.entity_description.attrs_fn
        src = self.source
        return fn(src) if fn and src is not None else None


class PulseCustomBinarySensor(PulseEntity, BinarySensorEntity):
    def __init__(
        self,
        coordinator: PulseCoordinator,
        description: BinarySensorEntityDescription,
        agent_id: str,
        metric_id: str,
    ) -> None:
        super().__init__(coordinator, description, "agents", agent_id)
        self._metric_id = metric_id

    @property
    def _metric(self) -> dict[str, Any] | None:
        src = self.source
        return h.get_custom_metric(src, self._metric_id)

    @property
    def available(self) -> bool:
        if not super().available:
            return False
        m = self._metric
        return m is not None and not m.get("stale", False)

    @property
    def is_on(self) -> bool | None:
        m = self._metric
        return h.custom_boolean(m) if m is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        m = self._metric
        return h.custom_attrs(m) if m is not None else None

