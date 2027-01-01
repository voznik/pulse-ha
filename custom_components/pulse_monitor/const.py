"""Constants for the Pulse integration."""

from .helpers import VERDICTS

DOMAIN = "pulse_monitor"
CONF_API_TOKEN = "api_token"
CONF_EXCLUDE = "exclude_containers"
SCAN_INTERVAL_SECONDS = 30
# Polls a container must be gone before its device is removed (about 5 minutes).
STALE_POLLS = 10

__all__ = [
    "CONF_API_TOKEN",
    "CONF_EXCLUDE",
    "DOMAIN",
    "SCAN_INTERVAL_SECONDS",
    "STALE_POLLS",
    "VERDICTS",
]
