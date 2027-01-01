import asyncio
import base64
import hashlib
import hmac
import json
import logging
import logging.config
import math
import os
import time
import uuid
from typing import Any, Dict, Optional, Set

from quart import Quart, Response, g, jsonify, request, send_file, websocket
from hypercorn.config import Config
from hypercorn.asyncio import serve
from dashb import __version__, auth
from dashb.metric_report import REPORT_ENV, MetricReport
from dashb.probe import build_metric_catalog, lhm, shutdown_probe_executor
from dashb.scheduler import ProbeRegistry
from dashb.theme import (
    default_webroot,
    default_builtin_theme_root,
    default_starter_theme_root,
    default_user_theme_root,
    discover_themes,
    find_theme,
    resolve_theme_asset,
    resolve_webroot_asset,
)
from dashb.theme_install import install_starter_themes
from dashb.server_constants import (
    API_VERSION,
    SUPPORTED_API_VERSIONS,
    MIN_INTERVAL_MS,
    MAX_INTERVAL_MS,
    MAX_PARALLEL_QUERIES,
    MAX_SUBSCRIPTIONS,
    PING_INTERVAL_S,
    SEND_TIMEOUT_S,
    DEFAULT_MAX_CLIENTS,
    MAX_CLIENTS_LIMIT,
)

WEBROOT = default_webroot()
BUILTIN_THEME_ROOT = default_builtin_theme_root(WEBROOT)
USER_THEME_ROOT = default_user_theme_root()
THEME_ROOTS = [BUILTIN_THEME_ROOT, USER_THEME_ROOT]

logging.config.dictConfig(
    {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "custom": {
                "format": "%(asctime)s %(filename)s(%(lineno)d) [%(levelname)s] %(message)s",
                "datefmt": "%Y-%m-%d %H:%M:%S",
            }
        },
        "handlers": {
            "console": {"class": "logging.StreamHandler", "formatter": "custom"}
        },
        "__main__": {"handlers": ["console"], "level": "DEBUG"},
        "root": {"handlers": ["console"], "level": "DEBUG"},
    }
)

app = Quart(__name__)
logger = logging.getLogger(__name__)

# Server config comes from DASHB_-prefixed env vars set by the GUI. (Not plain
# USERNAME/HOST: Windows always defines %USERNAME%, which would silently become
# the auth username when the server runs outside the GUI.)
ENV_HOST = "DASHB_HOST"
ENV_PORT = "DASHB_PORT"
ENV_MAX_CLIENTS = "DASHB_MAX_CLIENTS"
ENV_USERNAME = "DASHB_USERNAME"
# A salted scrypt hash from dashb.auth.hash_password - never the password itself.
ENV_PASSWORD_HASH = "DASHB_PASSWORD_HASH"

# Auth credentials (either empty disables auth)
username: Optional[str] = None
password_hash: Optional[str] = None
AUTH_COOKIE_NAME = "dashb_auth"

# scrypt is deliberately slow (~50 ms) and browsers resend the Basic header on
# every request, so remember headers that already verified. Keyed by a SHA-256 of
# the header to avoid keeping credentials in memory. Failures are never cached, so
# guessing still pays the full scrypt cost per attempt.
_VERIFIED_HEADER_CACHE_MAX = 64
_verified_headers: set[bytes] = set()


def configure_auth(new_username: Optional[str], new_password_hash: Optional[str]):
    global username, password_hash
    username = new_username or None
    password_hash = new_password_hash or None
    _verified_headers.clear()
    if username and not auth.is_valid_hash(password_hash):
        # Fail closed: a username with a missing/corrupt hash must not silently
        # turn into "no auth".
        logger.error("Basic Auth password hash is missing or invalid; denying access")


def auth_enabled() -> bool:
    return bool(username)


def _header_key(auth_header: str) -> bytes:
    return hashlib.sha256(auth_header.encode("utf-8")).digest()


def _verify_basic_auth_header(auth_header: Optional[str]) -> bool:
    if not auth_header or not auth_header.startswith("Basic "):
        return False
    key = _header_key(auth_header)
    if key in _verified_headers:
        return True
    try:
        decoded_auth = base64.b64decode(auth_header[6:], validate=True).decode("utf-8")
        auth_username, auth_password = decoded_auth.split(":", 1)
    except ValueError:
        return False
    assert username is not None
    username_ok = hmac.compare_digest(
        auth_username.encode("utf-8"), username.encode("utf-8")
    )
    # Always run the hash so a wrong username isn't distinguishable by timing.
    password_ok = auth.verify_password(auth_password, password_hash)
    if not (username_ok and password_ok):
        return False
    if len(_verified_headers) >= _VERIFIED_HEADER_CACHE_MAX:
        _verified_headers.clear()
    _verified_headers.add(key)
    return True


async def check_basic_auth(auth_header: Optional[str]) -> bool:
    """Return True if authorized or auth disabled, False otherwise."""
    if not auth_enabled():
        return True
    if auth_header and _header_key(auth_header) in _verified_headers:
        return True
    # Keep the slow hash off the event loop.
    return await asyncio.to_thread(_verify_basic_auth_header, auth_header)


def auth_cookie_value() -> str:
    # Keyed by the stored hash, so changing the password invalidates old cookies
    # while cookies survive server restarts.
    assert username is not None
    return hmac.new(
        (password_hash or "").encode("utf-8"),
        username.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def check_auth_cookie(cookie_value: Optional[str]) -> bool:
    if not auth_enabled():
        return True
    if not cookie_value or not auth.is_valid_hash(password_hash):
        return False
    return hmac.compare_digest(cookie_value, auth_cookie_value())


def parse_cookie_header(cookie_header: Optional[str]) -> dict[str, str]:
    if not cookie_header:
        return {}
    cookies = {}
    for part in cookie_header.split(";"):
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        cookies[key.strip()] = value.strip()
    return cookies


@app.before_request
async def requires_auth():
    if not auth_enabled():
        return None
    if check_auth_cookie(request.cookies.get(AUTH_COOKIE_NAME)):
        return None
    if not await check_basic_auth(request.headers.get("Authorization")):
        return (
            "Unauthorized",
            401,
            {"WWW-Authenticate": 'Basic realm="Login Required"'},
        )
    g.issue_auth_cookie = True
    return None


@app.after_request
async def set_auth_cookie(response):
    if g.get("issue_auth_cookie"):
        response.set_cookie(
            AUTH_COOKIE_NAME,
            auth_cookie_value(),
            httponly=True,
            samesite="Lax",
            secure=request.is_secure,
            max_age=60 * 60 * 24 * 30,
        )
    return response


@app.route("/")
async def theme_picker():
    index = resolve_webroot_asset(WEBROOT, "index.html")
    if not index:
        return "Theme selector not found. Build the web app first.", 404
    return await send_file(index)


@app.route("/api/themes")
async def api_themes():
    return jsonify(
        {
            "themes": [theme.to_api_dict() for theme in discover_themes(THEME_ROOTS)],
        }
    )


@app.route("/theme/<theme_id>/")
async def theme_index(theme_id: str):
    theme = find_theme(theme_id, THEME_ROOTS)
    if not theme:
        return "Theme not found", 404
    if theme.problem:
        return Response(theme.problem, status=404, content_type="text/plain; charset=utf-8")
    entry = resolve_theme_asset(theme, theme.entry)
    if not entry:
        return "Theme entry not found", 404
    return await send_file(entry)


@app.route("/theme/<theme_id>/<path:asset_path>")
async def theme_asset(theme_id: str, asset_path: str):
    theme = find_theme(theme_id, THEME_ROOTS)
    if not theme or theme.problem:
        return "Theme not found", 404
    asset = resolve_theme_asset(theme, asset_path)
    if not asset:
        return "Not found", 404
    return await send_file(asset)


@app.route("/<path:asset_path>")
async def webroot_asset(asset_path: str):
    asset = resolve_webroot_asset(WEBROOT, asset_path)
    if not asset:
        return "Not found", 404
    return await send_file(asset)


def now_ts_ms() -> int:
    return int(time.time() * 1000)


def to_json_safe(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, list):
        return [to_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {key: to_json_safe(item) for key, item in value.items()}
    return value


active_client_ids: Set[str] = set()
max_clients = DEFAULT_MAX_CLIENTS


def configure_max_clients(value: Optional[str]) -> None:
    global max_clients
    max_clients = DEFAULT_MAX_CLIENTS
    if not value:
        return
    try:
        parsed = int(value)
    except ValueError:
        parsed = 0
    if 1 <= parsed <= MAX_CLIENTS_LIMIT:
        max_clients = parsed
    else:
        logger.warning(
            f"Ignoring {ENV_MAX_CLIENTS}={value!r}: expected 1-{MAX_CLIENTS_LIMIT}; "
            f"using {DEFAULT_MAX_CLIENTS}"
        )


metric_catalog = build_metric_catalog()
probe_registry = ProbeRegistry(metric_catalog)


class WebSocketSession:
    def __init__(self):
        self.client_id = str(uuid.uuid4())
        self.send_lock = asyncio.Lock()
        self.greeted = False
        self.subscriptions: set[str] = set()
        # `quart.websocket` is a context-local proxy (werkzeug LocalProxy).
        # ProbeTask._run() is a single shared asyncio.Task per metric that
        # only gets created for the *first* subscriber, so its captured
        # context belongs to whichever client's request triggered that
        # creation. If a later client's send_json() ran there and used the
        # ambient `websocket` proxy, it would resolve to that first client's
        # connection instead of its own. Capture the concrete object now,
        # while still in this session's own request context, so sends always
        # target the right socket regardless of which task calls send_json().
        self._ws = websocket._get_current_object()
        # Latest unsent sample per metric. A client that can't keep up skips samples
        # instead of falling behind.
        self._samples: Dict[str, Dict[str, Any]] = {}
        self._samples_ready = asyncio.Event()
        self._queries: Set[asyncio.Task] = set()

    async def run(self):
        active_client_ids.add(self.client_id)
        logger.debug(f"Client {self.client_id} connected")
        tasks = {
            asyncio.create_task(self._receive_messages()),
            asyncio.create_task(self._send_samples()),
        }
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        except TimeoutError:
            logger.warning(f"Dropped client {self.client_id}: it stopped taking data")
        except asyncio.CancelledError:
            logger.debug(f"Client {self.client_id} websocket task cancelled")
            raise
        except Exception:
            logger.exception(f"Client {self.client_id} websocket session failed")
        finally:
            for task in tasks | self._queries:
                task.cancel()
            probe_registry.unsubscribe_client(self.client_id)
            active_client_ids.discard(self.client_id)
            logger.debug(f"Client {self.client_id} disconnected")

    async def _receive_messages(self):
        while True:
            await self.handle_raw_message(await self._ws.receive())

    def queue_sample(self, sample: Dict[str, Any]) -> None:
        self._samples[sample["values"][0]["metric"]] = sample
        self._samples_ready.set()

    async def _send_samples(self):
        while True:
            await self._samples_ready.wait()
            self._samples_ready.clear()
            while self._samples:
                metric = next(iter(self._samples))
                await self.send_json(self._samples.pop(metric))

    async def send_json(self, message: Dict[str, Any]):
        text = json.dumps(to_json_safe(message), allow_nan=False)
        async with asyncio.timeout(SEND_TIMEOUT_S), self.send_lock:
            await self._ws.send(text)

    async def send_error(
        self, code: str, message: str, req_id: Optional[str] = None
    ):
        await self.send_json(
            {
                "type": "error",
                "id": req_id,
                "ts_ms": now_ts_ms(),
                "code": code,
                "message": message,
            }
        )

    async def refuse(self, code: str, message: str, close_code: int):
        """Tell the client why it can't connect, then close. Browsers hide HTTP
        errors on WebSocket upgrades from the page, so this has to be a message."""
        await self.send_json(
            {
                "type": "refused",
                "ts_ms": now_ts_ms(),
                "code": code,
                "message": message,
            }
        )
        await self._ws.close(close_code, message)

    async def handle_raw_message(self, raw: str):
        logger.debug(f"Received: {raw}")
        try:
            message = json.loads(raw)
        except json.JSONDecodeError:
            message = None
        if not isinstance(message, dict):
            await self.send_error("invalid_json", "Expected a JSON object")
            return
        # Messages only have a defined meaning once the API version is agreed.
        if not self.greeted and message.get("type") != "hello":
            await self.send_error(
                "hello_required", "Send hello first", message.get("id")
            )
            return

        handlers = {
            "hello": self.handle_hello,
            "ping": self.handle_ping,
            "query": self.handle_query,
            "subscribe": self.handle_subscribe,
            "unsubscribe": self.handle_unsubscribe,
        }
        handler = handlers.get(message.get("type"))
        if not handler:
            await self.send_error(
                "unknown_type",
                f"Unknown message type: {message.get('type')}",
                message.get("id"),
            )
            return
        await handler(message)

    async def handle_hello(self, message: Dict[str, Any]):
        req_id = message.get("id")
        requested = message.get("api_version")
        logger.debug(f"Client {self.client_id} hello api_version={requested}")
        if requested not in SUPPORTED_API_VERSIONS:
            await self.refuse(
                "unsupported_api",
                f"API version {requested} is not supported (supported: {', '.join(map(str, SUPPORTED_API_VERSIONS))})",
                1002,
            )
            return
        self.greeted = True

        await self.send_json(
            {
                "type": "welcome",
                "id": req_id,
                "ts_ms": now_ts_ms(),
                "api_version": API_VERSION,
                "server": {"name": "dashb", "version": __version__},
                "capabilities": {
                    "auth": "basic" if auth_enabled() else "none",
                    "tls": False,
                    "query": True,
                    "max_subscriptions": MAX_SUBSCRIPTIONS,
                    "min_interval_ms": MIN_INTERVAL_MS,
                    "max_interval_ms": MAX_INTERVAL_MS,
                },
            }
        )
        await self.send_json(
            {
                "type": "server_info",
                "ts_ms": now_ts_ms(),
                "metrics": metric_catalog.as_payload(),
                "unavailable": metric_catalog.unavailable_payload(),
            }
        )
        logger.debug(
            f"Client {self.client_id} server_info metrics={len(metric_catalog.metrics)}"
        )

    async def handle_ping(self, message: Dict[str, Any]):
        await self.send_json(
            {"type": "pong", "id": message.get("id"), "ts_ms": now_ts_ms()}
        )

    async def handle_query(self, message: Dict[str, Any]):
        req_id = message.get("id")
        metrics = message.get("metrics", [])
        if not isinstance(metrics, list):
            await self.send_error("invalid_request", "metrics must be a list", req_id)
            return

        # In the background, because a slow sensor must not delay the replies to pings: the
        # client would take the server for dead, reconnect and ask again, forever.
        if len(self._queries) >= MAX_PARALLEL_QUERIES:
            await asyncio.wait(self._queries, return_when=asyncio.FIRST_COMPLETED)
        task = asyncio.create_task(self._answer_query(req_id, metrics))
        self._queries.add(task)
        task.add_done_callback(self._query_done)

    def _query_done(self, task: asyncio.Task) -> None:
        self._queries.discard(task)
        if not task.cancelled() and task.exception():
            logger.debug(f"Client {self.client_id} query failed: {task.exception()!r}")

    async def _answer_query(self, req_id: Any, metrics: list):
        values = []
        rejected = []
        for metric in metrics:
            if not metric_catalog.has(metric):
                rejected.append({"metric": metric, "reason": "not_available"})
                continue
            try:
                value = await metric_catalog.collect(metric)
            except Exception as exc:
                logger.debug(f"Query failed for {metric}: {exc}")
                rejected.append({"metric": metric, "reason": "collection_failed"})
                continue
            values.append(
                {
                    "metric": metric,
                    "value": value,
                    "unit": metric_catalog.unit(metric),
                }
            )

        await self.send_json(
            {
                "type": "query_result",
                "id": req_id,
                "ts_ms": now_ts_ms(),
                "values": values,
                "rejected": rejected,
            }
        )
        logger.debug(
            f"Client {self.client_id} query_result values={len(values)} rejected={len(rejected)}"
        )

    async def handle_subscribe(self, message: Dict[str, Any]):
        req_id = message.get("id")
        subscriptions = message.get("subscriptions", [])
        if not isinstance(subscriptions, list):
            await self.send_error(
                "invalid_request", "subscriptions must be a list", req_id
            )
            return
        if len(subscriptions) > MAX_SUBSCRIPTIONS:
            await self.send_error(
                "too_many_subscriptions",
                "subscription count exceeds limit",
                req_id,
            )
            return

        accepted = []
        rejected = []
        for subscription in subscriptions:
            if not isinstance(subscription, dict):
                rejected.append({"metric": subscription, "reason": "not_available"})
                continue
            metric = subscription.get("metric")
            interval = subscription.get("interval_ms", MIN_INTERVAL_MS)
            if not metric_catalog.has(metric):
                rejected.append({"metric": metric, "reason": "not_available"})
                continue
            if not isinstance(interval, (int, float)) or not 0 < interval < math.inf:
                rejected.append({"metric": metric, "reason": "invalid_interval"})
                continue

            clamped = max(MIN_INTERVAL_MS, min(int(interval), MAX_INTERVAL_MS))
            accepted.append({"metric": metric, "interval_ms": clamped})
            self.subscriptions.add(metric)
            probe_registry.subscribe(
                metric=metric,
                interval_ms=clamped,
                client_id=self.client_id,
                send=self.queue_sample,
            )

        await self.send_json(
            {
                "type": "subscribed",
                "id": req_id,
                "ts_ms": now_ts_ms(),
                "accepted": accepted,
                "rejected": rejected,
            }
        )
        logger.debug(
            f"Client {self.client_id} subscribed accepted={len(accepted)} rejected={len(rejected)}"
        )

    async def handle_unsubscribe(self, message: Dict[str, Any]):
        req_id = message.get("id")
        metrics = message.get("metrics", [])
        if not isinstance(metrics, list):
            await self.send_error("invalid_request", "metrics must be a list", req_id)
            return

        removed = []
        for metric in metrics:
            if not isinstance(metric, str) or metric not in self.subscriptions:
                continue
            self.subscriptions.remove(metric)
            self._samples.pop(metric, None)
            probe_registry.unsubscribe(metric=metric, client_id=self.client_id)
            removed.append(metric)

        await self.send_json(
            {
                "type": "unsubscribed",
                "id": req_id,
                "ts_ms": now_ts_ms(),
                "removed": removed,
            }
        )


@app.websocket("/ws")
async def ws_handle():
    await websocket.accept()
    session = WebSocketSession()

    cookies = parse_cookie_header(websocket.headers.get("Cookie"))
    if not (
        check_auth_cookie(cookies.get(AUTH_COOKIE_NAME))
        or await check_basic_auth(websocket.headers.get("Authorization"))
    ):
        await session.refuse("unauthorized", "Unauthorized", 1008)
        return

    if len(active_client_ids) >= max_clients:
        logger.warning(f"Refused a client: limit of {max_clients} reached")
        await session.refuse(
            "too_many_clients",
            f"Too many clients connected (limit: {max_clients})",
            1013,
        )
        return

    await session.run()


def run_server() -> None:
    host = os.getenv(ENV_HOST) or "0.0.0.0"
    port = int(os.getenv(ENV_PORT) or 8080)

    configure_auth(os.getenv(ENV_USERNAME), os.getenv(ENV_PASSWORD_HASH))
    configure_max_clients(os.getenv(ENV_MAX_CLIENTS))

    if os.getenv(REPORT_ENV):
        print(
            MetricReport(
                {name: meta["unit"] for name, meta in metric_catalog.metrics.items()},
                metric_catalog.unavailable,
            ).to_line(),
            flush=True,
        )

    logger.info(f"Web root: {WEBROOT}")
    logger.info(f"Built-in theme root: {BUILTIN_THEME_ROOT}")
    logger.info(f"User theme root: {USER_THEME_ROOT}")
    install_starter_themes(default_starter_theme_root(), USER_THEME_ROOT)
    logger.info(f"Starting server...")

    config = Config()
    config.accesslog = logger
    config.access_log_format = '%(h)s "%(r)s" %(s)s %(b)s'
    config.errorlog = logger
    config.bind = [f"{host}:{port}"]
    config.websocket_ping_interval = PING_INTERVAL_S

    # Handle graceful shutdown
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    try:
        loop.run_until_complete(serve(app, config))
    except KeyboardInterrupt:
        logger.info("Shutting down server...")
    finally:
        # Stop probe sampling tasks before the generic task-cancel sweep below,
        # since this also clears ProbeRegistry's bookkeeping (subscribers,
        # tasks dict) rather than just cancelling the asyncio.Task objects.
        probe_registry.shutdown()
        shutdown_probe_executor()

        # Clean up tasks
        tasks = asyncio.all_tasks(loop=loop)
        for task in tasks:
            task.cancel()

        # Stop the LHM helper process/connection. An elevated helper runs
        # outside this process's tree (UAC elevation puts it under a
        # separate parent), so an explicit close is needed for a
        # deterministic, prompt shutdown on graceful stops.
        lhm.close()

        # Windows-specific proactor cleanup
        if hasattr(loop, "_proactor"):
            loop._proactor.close()
        loop.close()


if __name__ == "__main__":
    run_server()
