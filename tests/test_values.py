"""Run: python3 tests/test_values.py (helpers.py has no Home Assistant imports)."""

import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "helpers",
    Path(__file__).parent.parent / "custom_components/pulse_monitor/helpers.py",
)
h = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h)

# Shapes of /api/resources, /api/state/summary, /api/alerts/active; names/ids are fictional.
AGENT = {
    "id": "agent-0000000000000001",
    "name": "vps-example",
    "canonicalIdentity": {"displayName": "VPS"},
    "status": "online",
    "uptime": 4189128,
    "health": {"verdict": "ok", "reasons": []},
    "metrics": {
        "cpu": {"percent": 23.2},
        "memory": {"used": 6228848640, "total": 8324337664, "percent": 74.8},
        "disk": {"used": 127059587072, "percent": -1},
        "netIn": {"value": 640889.2},
        "diskRead": {"value": 1650503.8},
    },
    "agent": {
        "loadAverage": [0.45, 0.64, 0.63],
        "netInRate": 640000.0,
        "packageUpdates": {"supported": True, "pendingCount": 3},
    },
}
ROUTER = {
    "id": "agent-0000000000000002",
    "name": "router-example",
    "status": "online",
    "metrics": {"netOut": {"value": 193764.4}},
    "agent": {"packageUpdates": {"supported": False, "pendingCount": 0}},
}
CONTAINER = {
    "id": "app-container-0000000000000001",
    "name": "apprise",
    "status": "online",
    "parentId": AGENT["id"],
    "docker": {"containerState": "running"},
    "metrics": {"cpu": {"percent": 0.05}, "memory": {"percent": 11.0}},
}
SUMMARY = {
    "activeAlerts": 1,
    "verdicts": {"ok": 268, "attention": 0, "critical": 0, "stale": 0, "off": 0, "unknown": 17},
}
ALERT = {
    "level": "critical",
    "message": "CPU usage is critical at 95%",
    "resourceName": "vps-example",
    "acknowledged": True,
}

assert h.display_name(AGENT) == "VPS" and h.display_name(ROUTER) == "router-example"
assert h.cpu(AGENT) == 23.2 and h.mem_pct(AGENT) == 74.8
assert h.mem_used(AGENT) == 6228848640 and h.disk_used(AGENT) == 127059587072
assert h.disk_pct(AGENT) is None  # -1 sentinel
AGENT["agent"]["cpuCount"] = 4
assert h.load_pct(AGENT) == 11.2  # 0.45 / 4 cores
assert h.load_pct(ROUTER) is None
assert h.load_pct({"agent": {"cpuCount": 0, "loadAverage": [1]}}) is None
assert h.load_attrs(AGENT) == {"load_1m": 0.45, "load_5m": 0.64, "load_15m": 0.63, "cpu_count": 4}
assert h.load_attrs(ROUTER)["load_5m"] is None
assert h.net_in(AGENT) == 640000.0  # agent field wins over metrics
assert h.net_out(ROUTER) == 193764.4  # falls back to metrics
assert h.disk_read(AGENT) == 1650503.8 and h.disk_read(ROUTER) is None
assert h.package_updates(AGENT) == 3 and h.package_updates(ROUTER) is None
assert h.verdict(AGENT) == "ok" and h.verdict(ROUTER) == "unknown"
assert h.verdict({"health": {"verdict": "bogus"}}) == "unknown"
assert h.is_online(AGENT) and not h.is_online({"status": "offline"})
assert h.container_running(CONTAINER)
assert not h.container_running({"docker": {"containerState": "exited"}, "status": "online"})
assert h.container_running({"status": "online"})
assert h.cpu(CONTAINER) == 0.05
assert h.container_key(CONTAINER) == "apprise"  # name, not the volatile id
assert h.container_key({**CONTAINER, "id": "app-container-new"}) == "apprise"
assert h.container_key({"id": "x"}) == "x"
LABELED = {
    "id": "app-container-1",
    "name": "quickwit-otel-collector-abc123",
    "status": "online",
    "docker": {
        "containerState": "running",
        "health": "healthy",
        "image": "otel/collector:1.0",
        "oomKilled": False,
        "startedAt": "2026-09-28T23:34:50.535979761Z",
        "labels": {
            "coolify.serviceName": "quickwit-otel-collector",
            "coolify.projectName": "core",
            "coolify.resourceName": "quickwit",
        },
        "updateStatus": {"updateAvailable": True, "lastChecked": "x"},
    },
    "metrics": {"memory": {"used": 100}, "netIn": {"value": 5.0}},
}
assert h.container_key(LABELED) == "quickwit-otel-collector"  # label beats name
assert h.container_attrs(LABELED) == {
    "image": "otel/collector:1.0", "project": "core", "resource": "quickwit",
}
assert h.container_health(LABELED) == "healthy" and h.container_health(CONTAINER) == "none"
assert h.update_available(LABELED) is True and h.update_available(CONTAINER) is None
errored = {"docker": {"updateStatus": {"updateAvailable": True, "error": "boom"}}}
assert h.update_available(errored) is None
assert h.oom_killed(LABELED) is False and h.oom_killed(CONTAINER) is False
assert h.started(LABELED) == datetime(2026, 9, 28, 23, 34, 50, 535979, tzinfo=timezone.utc)
assert h.started(CONTAINER) is None
assert h.mem_used(LABELED) == 100 and h.net_in(LABELED) == 5.0
fleet = {"containers": {"a": LABELED, "b": {**CONTAINER, "docker": {"containerState": "exited", "health": "unhealthy"}}}}
assert h.containers_running(fleet) == 1 and h.containers_unhealthy(fleet) == 1
assert h.container_updates(fleet) == 1
assert h.container_update_attrs(fleet) == {"containers": ["a"]}

now = datetime(2026, 10, 3, tzinfo=timezone.utc)
boot = h.boot_time(AGENT, now)
assert boot == now - timedelta(seconds=4189128) and h.boot_time(ROUTER, now) is None
assert h.stable(boot, boot + timedelta(seconds=30)) == boot  # jitter held
assert h.stable(boot, boot + timedelta(hours=1)) == boot + timedelta(hours=1)  # reboot
assert h.stable(None, boot) == boot

data = {"summary": SUMMARY, "alerts": [ALERT]}
assert h.alert_count(data) == 1 and h.alert_count({"alerts": []}) == 0
assert h.alert_attrs(data)["alerts"][0] == {
    "level": "critical", "message": ALERT["message"], "resource": ALERT["resourceName"],
}
assert h.alert_attrs(data)["unacknowledged"] == 0 and h.unacked_count(data) == 0
unacked = {"summary": SUMMARY, "alerts": [{**ALERT, "acknowledged": False}]}
assert h.unacked_count(unacked) == 1 and h.problem(unacked)
assert [h.verdict_count(data, v) for v in h.VERDICTS] == [268, 0, 0, 0, 0, 17]
assert not h.problem(data) and not h.problem({"summary": SUMMARY, "alerts": []})
assert h.problem({"summary": {"verdicts": {"critical": 2}}, "alerts": []})

live = {"agents": {"agent-1": {}}, "containers": {"apprise": {}}}


def stale(ids):
    return h.is_stale(ids, live, "entry", "pulse_monitor")


assert not stale({("pulse_monitor", "agent-1")}) and not stale({("pulse_monitor", "apprise")})
assert not stale({("pulse_monitor", "entry")})
assert stale({("pulse_monitor", "app-container-old")}) and stale({("other", "apprise")})

# Custom metric fixtures and tests
CUSTOM_NUMBER = {
    "id": "backup_age",
    "name": "Backup age",
    "group": "Host",
    "subgroup": "Backups",
    "kind": "number",
    "unit": "hours",
    "value": 3.5,
    "status": "ok",
    "observedAt": "2026-10-03T20:00:00Z",
    "stale": False,
}
CUSTOM_BOOL = {
    "id": "service_active",
    "name": "Service Active",
    "group": "Services",
    "kind": "boolean",
    "value": 1,
    "status": "ok",
    "stale": False,
}
CUSTOM_TIMESTAMP = {
    "id": "last_sync",
    "name": "Last Sync",
    "kind": "timestamp",
    "eventAt": "2026-10-03T21:30:00Z",
    "status": "ok",
    "stale": False,
}
CUSTOM_STALE = {
    "id": "stale_check",
    "name": "Stale Check",
    "group": "Checks",
    "subgroup": "Health",
    "kind": "number",
    "unit": "ms",
    "value": 42.0,
    "status": "error",
    "stale": True,
    "error": "Source timeout",
}

assert h.custom_name(CUSTOM_NUMBER) == "Host / Backups / Backup age"
assert h.custom_name(CUSTOM_BOOL) == "Services / Service Active"
assert h.custom_name(CUSTOM_TIMESTAMP) == "Last Sync"
assert h.custom_name({"id": "only_id"}) == "only_id"

assert h.custom_number(CUSTOM_NUMBER) == 3.5
assert h.custom_number({"value": True}) is None
assert h.custom_number({"value": "invalid"}) is None


assert h.custom_boolean(CUSTOM_BOOL) is True
assert h.custom_boolean({"value": 0}) is False
assert h.custom_boolean({"value": "online"}) is True
assert h.custom_boolean({"value": "offline"}) is False
assert h.custom_boolean({"value": None}) is None

assert h.custom_timestamp(CUSTOM_TIMESTAMP) == datetime(2026, 10, 3, 21, 30, 0, tzinfo=timezone.utc)
assert h.custom_timestamp(CUSTOM_NUMBER) == datetime(2026, 10, 3, 20, 0, 0, tzinfo=timezone.utc)
assert h.custom_timestamp({}) is None

assert h.custom_attrs(CUSTOM_NUMBER) == {
    "status": "ok",
    "stale": False,
    "observed_at": "2026-10-03T20:00:00Z",
}
assert h.custom_attrs(CUSTOM_STALE) == {
    "status": "error",
    "stale": True,
    "error": "Source timeout",
}

AGENT_WITH_CUSTOM = {
    "id": "agent-custom-1",
    "agent": {
        "sensors": {
            "custom": [CUSTOM_NUMBER, CUSTOM_BOOL, CUSTOM_TIMESTAMP, CUSTOM_STALE]
        }
    },
}
assert h.get_custom_metric(AGENT_WITH_CUSTOM, "backup_age") == CUSTOM_NUMBER
assert h.get_custom_metric(AGENT_WITH_CUSTOM, "nonexistent") is None
assert h.get_custom_metric({}, "backup_age") is None

# Agent keys survive a new resource id; a shared hostname falls back to ids.
def agent(rid, host):
    return {"id": rid, "name": host, "canonicalIdentity": {"hostname": host}}


a, b, c = agent("agent-0a", "web"), agent("agent-0b", "nas"), agent("agent-0c", "nas")
assert list(h.agents_by_key([a])) == ["host:web"]
assert list(h.agents_by_key([{"id": "agent-0d", "name": "box"}])) == ["host:box"]
assert list(h.agents_by_key([a, b, c])) == ["host:web", "agent-0b", "agent-0c"]
assert h.agent_key(h.agents_by_key([a]), "agent-0a") == "host:web"
assert h.agent_key(h.agents_by_key([a]), "agent-ff") is None
assert h.legacy_agent_id({("pulse_monitor", "agent-0a")}, "pulse_monitor") == "agent-0a"
assert h.legacy_agent_id({("pulse_monitor", "agent-smith")}, "pulse_monitor") is None


def container(service, resource, state="running", **docker):
    labels = {"coolify.serviceName": service, "coolify.resourceName": resource}
    return {"id": f"{resource}-{state}", "docker": {"labels": labels, "containerState": state, **docker}}


clash = h.containers_by_key(
    [container("proxy", "blog"), container("proxy", "wiki"), container("db", "wiki")]
)
assert list(clash) == ["blog proxy", "wiki proxy", "db"]
old, new = container("web", "blog", "exited"), container("web", "blog")
for order in ([old, new], [new, old]):
    assert h.containers_by_key(order) == {"web": new}

states = [
    container("ok", "x"),
    container("sick", "x", health="unhealthy"),
    container("done", "x", "exited"),
    container("done0", "x", "exited", exitCode=0),
    container("crash", "x", "exited", exitCode=1),
    container("loop", "x", "restarting"),
]
assert h.containers_unhealthy({"containers": h.containers_by_key(states)}) == 3

named = [{"id": n, "name": n} for n in ("web", "tmp-1", "app-build")]
assert h.exclude_containers(named, "") == named
assert h.exclude_containers(named, " , ,") == named
assert [r["name"] for r in h.exclude_containers(named, " tmp-* ,, *-build ")] == ["web"]


def seen(status="online", hosts=("agent-0a",), containers=()):
    return {
        "agents": {"web": {"id": "agent-0a", "status": status}},
        "containers": {name: {"name": name} for name in containers},
        "container_hosts": set(hosts),
    }


def poll(missing, data, times=1, devices={"gone": "web"}):
    removed = set()
    for _ in range(times):
        missing, remove = h.count_missing(missing, devices, data, 10)
        removed |= remove
    return missing, removed


counts, removed = poll({}, seen(), 9)
assert counts == {"gone": 9} and not removed
assert poll(counts, seen()) == ({}, {"gone"})  # exactly at the limit
assert poll(counts, seen(containers=["gone"])) == ({}, set())  # back: reset
for silent in (seen(status="offline"), seen(hosts=())):
    assert poll(counts, silent, 20) == ({"gone": 9}, set())
assert poll({}, seen(), 20, {"gone": None}) == ({"gone": 0}, set())  # parent missing
# An excluded container is gone from "containers" while its host still reports it.
listed = h.exclude_containers([{"id": "t", "name": "tmp-1", "parentId": "agent-0a"}], "tmp-*")
assert listed == [] and poll({}, seen(containers=listed), 10, {"tmp-1": "web"})[1] == {"tmp-1"}
print("ok")
