"""Shared server constants."""

# The theme contract: metrics, SDK, protocol and package format.
API_VERSION = 1
# Older versions stay supported for as long as possible.
SUPPORTED_API_VERSIONS = (1,)
MIN_INTERVAL_MS = 200
MAX_INTERVAL_MS = 60_000
MAX_SUBSCRIPTIONS = 128
# Connected dashboards; configurable in Settings or with DASHB_MAX_CLIENTS.
DEFAULT_MAX_CLIENTS = 5
MAX_CLIENTS_LIMIT = 100
