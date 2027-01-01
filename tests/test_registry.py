"""Run: python3 tests/test_registry.py (Home Assistant and its registries are faked)."""

import sys
import types
from pathlib import Path
from typing import Generic, TypeVar

sys.path.insert(0, str(Path(__file__).parent.parent / "custom_components"))
T = TypeVar("T")


class Anything:
    def __init__(self, *args, **kwargs):
        pass

    def __class_getitem__(cls, item):
        return cls


class Coordinator(Generic[T]):
    def __init__(self, *args, config_entry=None, **kwargs):
        self.config_entry = config_entry
        self.listeners = []
        self.last_update_success = True

    def async_add_listener(self, listener):
        self.listeners.append(listener)
        return lambda: None


def fake_module(name, **attrs):
    module = types.ModuleType(name)
    module.__getattr__ = lambda attr: Anything
    module.__dict__.update(attrs)
    sys.modules[name] = module
    if "." in name:
        parent, child = name.rsplit(".", 1)
        setattr(sys.modules[parent], child, module)
    return module


fake_module("aiohttp")
fake_module("homeassistant")
fake_module("homeassistant.const", Platform=types.SimpleNamespace(SENSOR=1, BINARY_SENSOR=2))
fake_module("homeassistant.core", callback=lambda f: f)
fake_module("homeassistant.helpers")
fake_module("homeassistant.helpers.aiohttp_client")
fake_module("homeassistant.helpers.update_coordinator", DataUpdateCoordinator=Coordinator)
fake_module("homeassistant.config_entries")
dr = fake_module("homeassistant.helpers.device_registry")
er = fake_module("homeassistant.helpers.entity_registry")

import pulse_monitor as integration  # noqa: E402
from pulse_monitor import helpers as h  # noqa: E402
from pulse_monitor.coordinator import PulseCoordinator  # noqa: E402


class Device:
    def __init__(self, ident, name, at=0, via=None):
        self.id = f"dev:{ident}"
        self.identifiers = {("pulse_monitor", ident)}
        self.name = name
        self.created_at = at
        self.via_device_id = via and f"dev:{via}"


class Registry:
    """Device and entity registry in one; entity ids double as their first unique id."""

    def __init__(self, *devices):
        self.devices = {d.id: d for d in devices}
        self.entities = []
        self.writes = 0
        for device in devices:
            self.add_entity(device)

    def add_entity(self, device):
        ((_, ident),) = device.identifiers
        uid = f"E_{ident}_cpu"
        self.entities.append(types.SimpleNamespace(entity_id=uid, unique_id=uid, device=device.id))

    def add(self, device):
        self.devices[device.id] = device
        self.add_entity(device)

    def identifiers(self):
        return sorted(i for d in self.devices.values() for _, i in d.identifiers)

    def unique_ids(self):
        return sorted(e.unique_id for e in self.entities)

    def async_update_device(self, device_id, new_identifiers=None, via_device_id=None):
        assert device_id != via_device_id, "a device can not be its own via device"
        self.writes += 1
        if new_identifiers:
            self.devices[device_id].identifiers = new_identifiers
        if via_device_id:
            self.devices[device_id].via_device_id = via_device_id

    def async_remove_device(self, device_id):
        self.writes += 1
        del self.devices[device_id]
        self.entities = [e for e in self.entities if e.device != device_id]

    def async_update_entity(self, entity_id, new_unique_id):
        self.writes += 1
        next(e for e in self.entities if e.entity_id == entity_id).unique_id = new_unique_id


def use(registry):
    dr.async_get = er.async_get = lambda hass: registry
    dr.async_entries_for_config_entry = lambda reg, entry_id: list(reg.devices.values())
    er.async_entries_for_device = lambda reg, device_id, include_disabled_entities: [
        e for e in reg.entities if e.device == device_id
    ]


ENTRY = types.SimpleNamespace(entry_id="E", async_on_unload=lambda unsub: None, options={})


def migrate(registry, *agents):
    use(registry)
    integration._migrate_agent_devices(None, ENTRY, h.agents_by_key(list(agents)))
    return registry


def agent(rid, host, display=None):
    return {
        "id": rid,
        "status": "online",
        "canonicalIdentity": {"hostname": host, "displayName": display or host},
    }


def container(service, resource=None, name=None):
    labels = {"coolify.serviceName": service}
    if resource:
        labels["coolify.resourceName"] = resource
    return {
        "id": f"id-{resource}-{service}",
        "name": name or service,
        "parentId": "agent-0a",
        "docker": {"containerState": "running", "labels": labels},
    }


def removed_after(polls, devices, containers):
    data = {
        "agents": h.agents_by_key([agent("agent-0a", "web")]),
        "containers": h.containers_by_key(containers),
        "container_hosts": {"agent-0a"},
    }
    host = next(iter(data["agents"]))
    missing, removed = {}, set()
    for _ in range(polls):
        missing, remove = h.count_missing(missing, dict.fromkeys(devices, host), data, 10)
        removed |= remove
    return removed


def test_id_match_beats_name_match():
    registry = Registry(Device("agent-0f", "nas", at=1), Device("agent-0b", "nas", at=2))
    migrate(registry, agent("agent-0b", "nas"))
    assert registry.identifiers() == ["agent-0f", "host:nas"]
    assert registry.unique_ids() == ["E_agent-0f_cpu", "E_host:nas_cpu"]


def test_two_live_hosts_with_one_display_name():
    registry = Registry(Device("agent-0a", "server", at=1), Device("agent-0b", "server", at=2))
    migrate(registry, agent("agent-0b", "hostB", "server"), agent("agent-0a", "hostA", "server"))
    assert registry.identifiers() == ["host:hostA", "host:hostB"]
    assert {e.entity_id: e.unique_id for e in registry.entities} == {
        "E_agent-0a_cpu": "E_host:hostA_cpu",
        "E_agent-0b_cpu": "E_host:hostB_cpu",
    }


def test_same_named_host_missing_keeps_its_device():
    registry = Registry(Device("agent-0c", "nas", at=1), Device("agent-0b", "nas", at=2))
    migrate(registry, agent("agent-0b", "nas"))
    assert "agent-0c" in registry.identifiers()
    assert "E_agent-0c_cpu" in registry.unique_ids()


def test_ambiguous_name_is_left_alone():
    registry = Registry(Device("agent-0c", "nas"), Device("agent-0d", "nas"))
    migrate(registry, agent("agent-0b", "nas"))
    assert registry.identifiers() == ["agent-0c", "agent-0d"]


def test_single_name_match_after_re_enrolment():
    registry = Registry(Device("agent-0c", "nas"))
    migrate(registry, agent("agent-0b", "nas"))
    assert registry.identifiers() == ["host:nas"]


def test_empty_first_refresh_then_data():
    registry = Registry(Device("agent-0a", "web"))
    use(registry)
    coordinator = types.SimpleNamespace(data={"agents": {}}, listeners=[])
    coordinator.async_add_listener = lambda f: coordinator.listeners.append(f)
    integration._watch_agent_devices(None, ENTRY, coordinator)
    assert registry.identifiers() == ["agent-0a"]
    coordinator.data = {"agents": h.agents_by_key([agent("agent-0a", "web")])}
    for listener in coordinator.listeners:
        listener()
    assert registry.identifiers() == ["host:web"]
    assert registry.unique_ids() == ["E_host:web_cpu"]


def test_host_and_container_with_one_name():
    registry = Registry(
        Device("agent-0a", "pulse", at=1), Device("pulse", "pulse", at=2, via="agent-0a")
    )
    migrate(registry, agent("agent-0a", "pulse"))
    assert registry.identifiers() == ["host:pulse", "pulse"]
    assert registry.unique_ids() == ["E_host:pulse_cpu", "E_pulse_cpu"]


def test_second_run_is_a_no_op():
    registry = Registry(Device("agent-0a", "web", at=1), Device("agent-0b", "web", at=2))
    migrate(registry, agent("agent-0a", "web"))
    writes = registry.writes
    migrate(registry, agent("agent-0a", "web"))
    assert registry.writes == writes
    assert registry.identifiers() == ["agent-0b", "host:web"]


def test_key_change_on_clash_keeps_the_device():
    # A second resource with the same service name renames the live "proxy".
    assert removed_after(10, ["proxy"], [container("proxy", "blog"), container("proxy", "wiki")]) == set()
    # The other resource is gone again: the key is bare, the device prefixed.
    assert removed_after(10, ["blog proxy"], [container("proxy", "blog")]) == set()


def test_excluded_container_is_removed():
    listed = [container("proxy", "blog", name="tmp-1"), container("proxy", "wiki")]
    shown = h.exclude_containers(listed, "tmp-*")
    assert removed_after(10, ["blog proxy", "wiki proxy"], shown) == {"blog proxy"}


def test_cleanup_removes_only_the_gone_container():
    registry = Registry(
        Device("E", "Pulse"),
        Device("host:web", "web"),
        Device("app", "app", via="host:web"),
        Device("gone", "gone", via="host:web"),
    )
    use(registry)
    forgotten, listeners = [], []
    coordinator = types.SimpleNamespace(
        last_update_success=True,
        data={
            "agents": h.agents_by_key([agent("agent-0a", "web")]),
            "containers": h.containers_by_key([container("app")]),
            "container_hosts": {"agent-0a"},
        },
        forget=forgotten.append,
        async_add_listener=listeners.append,
    )
    integration._watch_stale_containers(None, ENTRY, coordinator)
    for _ in range(9):
        listeners[0]()
    assert registry.identifiers() == ["E", "app", "gone", "host:web"]
    listeners[0]()
    assert registry.identifiers() == ["E", "app", "host:web"]
    assert forgotten == ["gone"]


def test_forget_then_add_again():
    for kind, key in (("agents", "host:web"), ("containers", "app")):
        coordinator = PulseCoordinator(None, ENTRY, None)
        assert coordinator.is_new("sensor", kind, key, "cpu")
        assert not coordinator.is_new("sensor", kind, key, "cpu")
        # What deleting the device in the UI calls.
        coordinator.data = {"agents": {}, "containers": {}}
        entry = types.SimpleNamespace(entry_id="E", runtime_data=coordinator)
        device = types.SimpleNamespace(identifiers={("pulse_monitor", key)})
        call = integration.async_remove_config_entry_device(None, entry, device)
        try:
            call.send(None)
        except StopIteration as done:
            assert done.value is True
        assert coordinator.is_new("sensor", kind, key, "cpu")


def test_options_parsing():
    named = [{"id": n, "name": n} for n in ("web", "tmp-1", "app-build")]
    for nothing in ("", "  ", " , ,"):
        assert h.exclude_containers(named, nothing) == named
    assert [r["name"] for r in h.exclude_containers(named, " tmp-* ,, *-build ")] == ["web"]


if __name__ == "__main__":
    failed = []
    for name, test in list(globals().items()):
        if not name.startswith("test_"):
            continue
        try:
            test()
        except Exception as err:
            failed.append(name)
            print(f"FAIL {name}: {type(err).__name__} {err}")
    print(f"{len(failed)} failed" if failed else "ok")
    sys.exit(1 if failed else 0)
