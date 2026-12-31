"""Shared server constants."""

# The theme contract: metrics, SDK, protocol and package format.
API_VERSION = 1
# Older versions stay supported for as long as possible.
SUPPORTED_API_VERSIONS = (1,)
MIN_INTERVAL_MS = 200
MAX_INTERVAL_MS = 60_000
MAX_SUBSCRIPTIONS = 128
# A client that takes no data for this long is dropped. It reconnects if it wakes up.
SEND_TIMEOUT_S = 15
# Finds clients that vanished without closing, so they don't keep a place.
PING_INTERVAL_S = 20
# Queries a client can have running at once; more wait their turn.
MAX_PARALLEL_QUERIES = 8
# Connected dashboards; configurable in Settings or with DASHB_MAX_CLIENTS.
DEFAULT_MAX_CLIENTS = 5
MAX_CLIENTS_LIMIT = 100
