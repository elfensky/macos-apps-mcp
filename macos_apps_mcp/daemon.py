"""Deployment plane (#71): the launchd daemon serves the existing FastMCP server over a
unix domain socket (streamable-http), and the shim bridges a client's stdio to it via
a FastMCP proxy. The daemon OWNS the socket bind (perms + single-instance); uvicorn is
handed the sockets, never a path (uvicorn's own bind would create the socket 0666)."""

from __future__ import annotations

import asyncio
import errno
import ipaddress
import logging
import os
import secrets
import socket
import sys
import threading
import uuid
from pathlib import Path

import httpx2
import uvicorn
from fastmcp.client.transports import StreamableHttpTransport as _HttpTransport
from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import get_context
from fastmcp.server.middleware import Middleware
from fastmcp.server.providers.proxy import FastMCPProxy, ProxyClient
from mcp.shared.exceptions import MCPError
from mcp.types import CONNECTION_CLOSED, Implementation
from mcp_types.version import MODERN_PROTOCOL_VERSIONS
from starlette.responses import JSONResponse

from . import tiers
from .audit import SHIM_ID_HEADER
from .text import sanitize_line

log = logging.getLogger(__name__)

DASHBOARD_HOST = "127.0.0.1"
# Tests set this to 0 (an ephemeral port); no override exists for the daemon itself.
DASHBOARD_PORT = 47632
# `http://127.0.0.1:<port>`, `not bound: <reason>`, `not built: <reason>` or
# KEY_UNUSABLE_STATE, set by serve() and read by doctor.
dashboard_state: str | None = None
# shortcut: 30 raw chars keep the worst-case doctor report under its 7000-char
# budget even when every char JSON-escapes to two; raise it together with that budget.
NOT_BUILT_MAX = 30
KEY_UNUSABLE_STATE = (
    "key unusable: pages answer 503; delete dashboard_key, restart daemon"
)


class AlreadyRunning(Exception):
    """A live daemon already owns the socket."""


# Home-relative, NOT via audit.state_dir(): three processes must agree on this path —
# the launchd daemon (no shell env at all), the shell-invoked install-agent, and a
# client-spawned shim (whatever env the client passes) — and XDG_STATE_HOME is not
# guaranteed identical across those three. Rooting the default here instead of on
# state_dir()'s XDG_STATE_HOME lookup keeps the rendezvous point stable regardless of
# what any one of them has exported.
_DEFAULT_SOCKET_DIR = Path.home() / ".local" / "state" / "macos-apps-mcp" / "daemon"


def socket_path() -> Path:
    override = os.environ.get("MACOS_APPS_MCP_SOCKET")
    if override:
        return Path(override)
    _DEFAULT_SOCKET_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    return _DEFAULT_SOCKET_DIR / "mcp.sock"


def bind_socket(path: Path) -> socket.socket:
    """Bind+listen the daemon socket with single-instance semantics (spec §D):
    EADDRINUSE → connect-probe; live owner → AlreadyRunning; refused → stale file
    from a crash → unlink + rebind. File 0600, parent 0700."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.bind(str(path))
    except OSError as e:
        if e.errno != errno.EADDRINUSE:
            s.close()
            raise
        probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            probe.connect(str(path))
        except (ConnectionRefusedError, FileNotFoundError):
            path.unlink(missing_ok=True)  # stale — crashed owner never unlinked
            s.bind(str(path))
        else:
            s.close()
            raise AlreadyRunning(f"a daemon already owns {path}") from e
        finally:
            probe.close()
    os.chmod(path, 0o600)
    s.listen()
    return s


def assert_loopback(host: str) -> str:
    """Return ``host`` when it is a literal loopback IP; raise ``ValueError`` otherwise.
    A name such as ``localhost`` is refused too: a name can be re-pointed, a literal
    cannot (PLAT-02 criterion 4)."""
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = False
    if not loopback:
        raise ValueError(f"dashboard refuses to bind {host!r}: not a loopback address")
    return host


def bind_dashboard(host: str, port: int) -> socket.socket:
    """Bind+listen the dashboard TCP socket on a loopback address (the `bind_socket`
    shape). SO_REUSEADDR lets a relaunch after a hard exit meet TIME_WAIT."""
    assert_loopback(host)
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((host, port))
        s.listen()
    except OSError:
        s.close()
        raise
    return s


def _not_found_app():
    async def app(scope, receive, send):
        await send(
            {
                "type": "http.response.start",
                "status": 404,
                "headers": [(b"content-type", b"text/plain; charset=utf-8")],
            }
        )
        await send({"type": "http.response.body", "body": b"Not Found"})

    return app


def make_dispatcher(mcp_app, dash_app):
    """One ASGI entry for the one uvicorn Server that listens on both sockets.
    MCP is reachable only on the UDS: lifespan and scopes whose ``server`` is
    ``(path, None)``. Everything else HTTP goes to the dashboard, or 404 when there is
    none. Fail closed (RESEARCH C4): uvicorn can report ``client`` as None on a racing
    TCP reset, so ``client`` is not the discriminator; ``server[1]`` is."""
    dash_app = dash_app or _not_found_app()

    async def dispatcher(scope, receive, send):
        if scope["type"] == "lifespan":
            return await mcp_app(scope, receive, send)  # one startup, one shutdown
        if scope["type"] != "http":
            return  # ws="none"; nothing else is served
        server = scope.get("server")
        if isinstance(server, tuple | list) and len(server) == 2 and server[1] is None:
            return await mcp_app(scope, receive, send)
        return await dash_app(scope, receive, send)

    return dispatcher


# #170: httpx defaults to Timeout(5.0) on ALL four phases, so the shim gave up reading
# the response SSE stream 5s after the POST — device-confirmed cliff: a 4.5s tool call
# returned, a 6s one did not. A tool call's duration is the *daemon's* business (a bulk
# Mail pass is HOURS: a `whose` lookup is an O(mailbox) scan), and this hop is a local
# unix socket with no network to time out on, so the read has no deadline at all. Only
# connect keeps one — the daemon must accept promptly or say why it cannot.
_UDS_TIMEOUT = httpx2.Timeout(None, connect=10.0)


def _drop_cancelled_wait(loop, context):
    """asyncio exception handler that drops ONE benign teardown race (#302) and hands
    every other context to `loop.default_exception_handler`.

    anyio's UNIX socket stream registers the bare `Future.set_result` as the selector
    callback and removes it one loop turn later. A wait cancelled in the same turn in
    which the socket becomes ready makes asyncio log `InvalidStateError` for a future
    nothing awaits, so no result changes; upstream anyio fixed only the `aclose()`
    variant.

    A handler, not a patch of anyio's private I/O methods: anyio is uncapped, so an
    override could silently diverge from a future anyio. This changes logging only,
    and goes inert once anyio guards the callback. It drops only when the exception is
    an `InvalidStateError` raised by the bound `set_result` of a CANCELLED
    `asyncio.Future`."""
    callback = getattr(context.get("handle"), "_callback", None)
    future = getattr(callback, "__self__", None)
    if (
        isinstance(context.get("exception"), asyncio.InvalidStateError)
        and getattr(callback, "__name__", None) == "set_result"
        and isinstance(future, asyncio.Future)
        and future.cancelled()
    ):
        return
    loop.default_exception_handler(context)


def _uds_client_factory(path: Path):
    """httpx2 AsyncClient factory routing all requests over the unix socket. The URL
    host is a dummy — never resolved. It also installs `_drop_cancelled_wait` on the
    client's running loop, unless the loop already has a handler (#302)."""

    def factory(**kwargs):
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:  # no running loop: nothing to install on
            pass
        else:
            if loop.get_exception_handler() is None:
                loop.set_exception_handler(_drop_cancelled_wait)
        kwargs.pop("transport", None)
        kwargs["timeout"] = _UDS_TIMEOUT
        return httpx2.AsyncClient(
            transport=httpx2.AsyncHTTPTransport(uds=str(path)), **kwargs
        )

    return factory


class _InterruptedToolWarning(Middleware):
    """Warn when dispatch may have succeeded but its response was lost. Never retry."""

    async def on_call_tool(self, context, call_next):
        try:
            return await call_next(context)
        except ToolError as error:
            cause = error.__cause__
            # Modern calls can execute before sending response headers. A lost
            # connection then raises httpx2 directly, before an SSE stream exists.
            # Connect failures remain definite refusals and must not match here.
            interrupted = isinstance(cause, MCPError) and (
                cause.error.code == CONNECTION_CLOSED
            )
            if interrupted or isinstance(
                cause,
                httpx2.RemoteProtocolError
                | httpx2.ReadError
                | httpx2.ReadTimeout
                | httpx2.WriteError
                | httpx2.WriteTimeout,
            ):
                raise ToolError(
                    "daemon connection ended without a result — "
                    "the operation MAY HAVE COMPLETED; check the audit log "
                    "before retrying anything destructive"
                ) from error
            raise


class _ReadOnlyShim(Middleware):
    """Hold MACOS_APPS_READ_ONLY in the shim. A client config's "env" object reaches
    only this process, never the launchd daemon (#130), so the daemon's own gate cannot
    see it. Serve the daemon's read tier only, by its readOnlyHint; a tool with no hint
    counts as a write."""

    @staticmethod
    def _read(tool) -> bool:
        return bool(tool.annotations and tool.annotations.read_only_hint)

    async def on_list_tools(self, context, call_next):
        return [t for t in await call_next(context) if self._read(t)]

    async def on_call_tool(self, context, call_next):
        name = context.message.name
        tool = await context.fastmcp_context.fastmcp.get_tool(name)
        if tool is None or not self._read(tool):
            raise ToolError(
                f"{name} is not served: MACOS_APPS_READ_ONLY is set for this client, "
                "so only read tools are available"
            )
        return await call_next(context)


_restart_armed = (
    False  # one watchdog per process: a second restart only repeats the first
)


def restart(server, *, timer=threading.Timer, delay: float = 3.0) -> bool:
    """Make this daemon exit so launchd starts it again (D-16): the dashboard's restart.

    Sets uvicorn's ``should_exit`` and ``force_exit`` (the Server skips the wait for
    open connections and tasks) and arms a watchdog that calls ``os._exit(0)`` after
    ``delay`` seconds. The watchdog exists because a sync tool thread, or the native
    worker (a non-daemon thread ``concurrent.futures`` joins at exit), keeps the process
    alive forever otherwise (RESEARCH C2). ``os._exit`` skips ``serve()``'s ``finally``;
    ``bind_socket`` removes the stale socket file on the next start. launchd's
    ``KeepAlive`` relaunches the exited daemon: nothing here runs ``launchctl``.
    Returns False when a restart is already under way."""
    global _restart_armed
    if _restart_armed:
        return False
    _restart_armed = True
    server.should_exit = True
    server.force_exit = True
    watchdog = timer(delay, os._exit, (0,))
    watchdog.daemon = True
    watchdog.start()
    return True


def add_identity_route(mcp) -> None:
    """Register ``GET /identity`` on the FastMCP app: the version and the build this
    process captured at its start (#574), as JSON. It is for ``deploy.launch``, which
    compares the answer with the opened app and restarts an older daemon (#568). The
    route reads no store and needs no grant, MCP session, tool or native worker, so it
    answers while a tool runs. ``make_dispatcher`` serves it on the unix socket only."""
    from . import doctor  # late: doctor pulls the native layer, which the shim skips

    @mcp.custom_route("/identity", methods=["GET"], include_in_schema=False)
    async def identity(request):
        return JSONResponse(
            {"version": doctor.version(), "build": doctor.build_stamp()}
        )


def serve() -> None:
    """Run the FastMCP server as the daemon: streamable-http over the owned UDS.
    One MCP session per client connection (fork resolution, spec)."""
    os.environ["MACOS_APPS_MCP_ROLE"] = (
        # Registration already ran when the package was first imported, and the
        # outbound gate reads argv (deploy.is_daemon_role()), not this variable —
        # setting it here is for embedders/tests only, not the gate itself.
        "daemon"
    )
    from . import audit, registry
    from .server import mcp  # late: importing server pulls the adapter tree

    audit.gate_record(registry.outbound_status()["registered"])
    global dashboard_state
    add_identity_route(mcp)
    path = socket_path()
    s = bind_socket(path)
    tcp = None
    try:
        try:
            tcp = bind_dashboard(DASHBOARD_HOST, DASHBOARD_PORT)  # read at call time
        except OSError as e:  # a taken port must not take MCP down (T-05-13)
            log.warning("dashboard not bound: %s", e)
            dashboard_state = f"not bound: {sanitize_line(str(e))}"
        dash_app = None
        if tcp is not None:
            port = tcp.getsockname()[1]
            try:
                # late: the stdio server never imports it
                from . import dashboard, deploy

                key = deploy.dashboard_key(create=True)
                dash_app = dashboard.build_app(
                    port=port,
                    token=secrets.token_urlsafe(32),
                    key=key,
                    restart=lambda: restart(server),  # `server` is assigned below
                )
            except Exception as e:  # noqa: BLE001 — a dashboard fault must not take MCP down (WR-05)
                log.warning("dashboard not built: %s", e, exc_info=True)
                msg = (sanitize_line(str(e)) or type(e).__name__)[:NOT_BUILT_MAX]
                dashboard_state = f"not built: {msg}"
                tcp.close()
                tcp = None
            else:
                # IN-04: with no usable key every page answers 503, so name no URL.
                dashboard_state = (
                    f"http://{DASHBOARD_HOST}:{port}"
                    if key is not None
                    else KEY_UNUSABLE_STATE
                )
        # ws="none": streamable-http is POST/SSE only — skipping uvicorn's websocket
        # autodetection avoids importing the deprecated websockets.legacy stack.
        # One Server for both sockets: two Servers on one loop overwrite each other's
        # SIGTERM handler. Proxy headers stay off: none may rewrite client or server.
        config = uvicorn.Config(
            make_dispatcher(mcp.http_app(), dash_app),
            log_level="warning",
            ws="none",
            proxy_headers=False,
            # the link's query string carries the page key, and an access line prints it
            access_log=False,
        )
        server = uvicorn.Server(config)
        server.run(sockets=[s] + ([tcp] if tcp else []))
    finally:
        s.close()
        if tcp is not None:
            tcp.close()
        path.unlink(missing_ok=True)


def shim_check(path: Path) -> None:
    """Fail FAST when no daemon is serving — a hanging shim looks like a wedged
    client (spec §C). One actionable stderr line, exit 2."""
    probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        probe.connect(str(path))
    except OSError:
        print(
            f"macos-apps-mcp: daemon not running (no socket at {path}) — "
            "run `macos-apps-mcp install-agent`",
            file=sys.stderr,
        )
        raise SystemExit(2) from None
    finally:
        probe.close()


_SHIM_NAME = "macos-apps-mcp-shim"
_SHIM_VERSION = "0"


def _shim_client_factory(transport):
    """Forward public client identity and mirror the frontend protocol era.

    Initialization can precede client_params. Legacy ping has no FastMCP request
    context. Both use the shim identity and a legacy backend by default. Modern
    requests pin their exact public protocol version; modern MCP has no ping.
    """

    def factory():
        info = Implementation(name=_SHIM_NAME, version=_SHIM_VERSION)
        mode = "legacy"
        try:
            ctx = get_context()
        except RuntimeError:
            ctx = None
        if ctx is not None:
            try:
                front = ctx.session.client_params.client_info
                info = Implementation(name=front.name, version=front.version)
            except (AttributeError, RuntimeError):
                pass
            request = ctx.request_context
            if (
                request is not None
                and request.protocol_version in MODERN_PROTOCOL_VERSIONS
            ):
                mode = request.protocol_version
        return ProxyClient(
            transport, client_info=info, mode=mode, forward_incoming_headers=False
        )

    return factory


def build_shim(path: Path) -> FastMCPProxy:
    """Build one shim with a stable advisory ID and the local transport policy."""
    transport = _HttpTransport(
        "http://daemon/mcp",
        httpx_client_factory=_uds_client_factory(path),
        headers={SHIM_ID_HEADER: uuid.uuid4().hex},
        # This is our own daemon over a restricted UDS. Keep large local responses.
        max_sse_event_size=None,
    )
    return FastMCPProxy(
        client_factory=_shim_client_factory(transport),
        # One upstream: failed discovery must not become an empty catalogue.
        provider_error_strategy="raise",
        middleware=[
            *([_ReadOnlyShim()] if tiers.read_only() else []),
            _InterruptedToolWarning(),
        ],
    )


def run_shim() -> None:
    """Bridge the client's stdio to the daemon. No native app access in this process."""
    path = socket_path()
    shim_check(path)
    build_shim(path).run()
