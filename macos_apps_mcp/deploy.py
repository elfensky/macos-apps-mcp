"""Agent lifecycle + grant-identity reporting (#71). SMAppService registers plists
from the CALLING bundle — so register/unregister run as argv roles of the bundle
executable; the pip-side install-agent invokes them (never SMAppService directly)."""

from __future__ import annotations

import contextlib
import errno
import io
import json
import os
import re
import secrets
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import webbrowser
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path

from .errors import NativeError

_PLIST = "ren.lav.macos-apps-mcp.plist"
BUNDLE_ID = _PLIST.removesuffix(".plist")  # our signed .app's CFBundleIdentifier
# The agent plist names this path (scripts/build_app.sh), so the agent runs only here.
_APP = Path("/Applications/macos-apps-mcp.app")
_CLI_WRAPPER = "Contents/Resources/bin/macos-apps-mcp"  # packaging/cli.sh
# uv keeps this folder on PATH; tests patch the constant (tests/conftest.py).
_CLI_LINK = Path.home() / ".local/bin/macos-apps-mcp"
# Present from a first open's registration until its dialog pass ends: a first open
# that failed half-way runs again. Tests patch the constant (tests/conftest.py).
_SETUP_PENDING_FILE = Path.home() / ".local/state/macos-apps-mcp/setup_pending"
# One line per open of the app that reaches the browser call. Tests patch the constant.
_OPEN_LOG = Path.home() / ".local/state/macos-apps-mcp/open.log"
_TCC_DB = Path.home() / "Library/Application Support/com.apple.TCC/TCC.db"
# FDA (kTCCServiceSystemPolicyAllFiles) rows live in the SYSTEM db, not the user one
# (#123 — found during #71 acceptance: FDA granted + functional, yet invisible here).
_TCC_SYSTEM_DB = Path("/Library/Application Support/com.apple.TCC/TCC.db")
_SERVICES = [
    "kTCCServiceCalendar",
    "kTCCServiceReminders",
    "kTCCServiceAddressBook",
    "kTCCServiceAppleEvents",
    "kTCCServiceSystemPolicyAllFiles",
]
# SMAppService.status() ints (ServiceManagement.h)
_STATUS = {0: "not-registered", 1: "enabled", 2: "requires-approval", 3: "not-found"}


def _main_bundle_id():
    """The running process's main-bundle CFBundleIdentifier (None off-bundle). A one-
    line seam so the bundle-gate is testable by injection, not by whatever the test
    host's Python reports."""
    import Foundation

    return Foundation.NSBundle.mainBundle().bundleIdentifier()


def _agent_service():
    # Must be OUR signed bundle, not merely SOME bundle: a venv/CI Python can itself be
    # a bundle with an identifier (e.g. org.python.python on the GitHub runner), so an
    # `is None` check let this proceed off-bundle and register the wrong plist. Pin
    # the exact CFBundleIdentifier. Guard BEFORE importing ServiceManagement so the
    # off-bundle error path never depends on that framework.
    if _main_bundle_id() != BUNDLE_ID:
        raise NativeError(
            "not running from the ren.lav.macos-apps-mcp .app bundle — SMAppService "
            "registers plists from the calling bundle. Build with scripts/build_app.sh "
            "and invoke the bundle executable. Do not retry from the venv."
        )
    from ServiceManagement import SMAppService

    return SMAppService.agentServiceWithPlistName_(_PLIST)


def register_agent() -> None:
    ok, err = _agent_service().registerAndReturnError_(None)
    if not ok:
        raise NativeError(f"SMAppService register failed: {err}")


def unregister_agent() -> None:
    ok, err = _agent_service().unregisterAndReturnError_(None)
    if not ok:
        raise NativeError(f"SMAppService unregister failed: {err}")


def agent_status() -> str:
    return _STATUS.get(int(_agent_service().status()), "unknown")


# C7: the TCC read used to be the one sqlite read bypassing the runtime seam — a raw
# unquoted connect (a `#` in the path truncated at the fragment → "no such table") and
# `except sqlite3.Error: return None`, which swallowed missing-file and chmod-000 alike
# (their OperationalErrors are byte-identical — measured). Only the columns the query
# reads are fingerprinted, same rule as the adapters' stores. auth_reason and
# indirect_object_identifier exist in `access` since macOS 11 / 10.14; the floor is 14.
_TCC_FINGERPRINT = {
    "access": {
        "service",
        "client",
        "auth_value",
        "auth_reason",
        "indirect_object_identifier",
    }
}
# TCC auth_value meanings. `granted` stays the auth==2 bool (wire-stable for existing
# consumers); a non-binary state (limited/prompt/unknown) additionally carries
# `status`, so limited(3) — partial access — stops masquerading as a plain denial.
_TCC_AUTH = {0: "denied", 1: "unknown", 2: "granted", 3: "limited"}
# #318: a consent prompt that nobody answers is stored as a denial with reason 9.
_TCC_REASON = {
    1: "error",
    2: "user-consent",
    3: "user-set",
    4: "system-set",
    5: "service-policy",
    6: "mdm",
    7: "override",
    8: "missing-usage-string",
    9: "prompt-timeout",
    10: "preflight-unknown",
    11: "entitled",
    12: "app-type-policy",
}


def _tcc_rows(db: Path, wanted: list[str]) -> tuple[list | None, str | None]:
    """Rows from ONE TCC db, or ``(None, reason)`` — reason ∈ ``no-full-disk-access |
    absent | schema-drift | error``. Never raises. Borrows runtime's hardened opener
    (percent-quoted URI + the FDA-vs-absent preflight) and the schema fingerprint via
    LAZY import: runtime at module scope would drag EventKit into the four CLI roles
    that never need it (precedent: doctor's lazy server import). NOT routed through
    read_via_sqlite — its raise-on-unavailable contract inverts this module's
    never-raises rule. Values bound; only `?` marks are interpolated."""
    from .errors import FullDiskAccessDenied, SchemaDrift
    from .runtime import _open_sqlite_ro, verify_sqlite_schema

    try:
        conn = _open_sqlite_ro(db)
    except FullDiskAccessDenied:
        return None, "no-full-disk-access"
    except NativeError:  # typed by the opener; classify by what's on disk
        return None, "absent" if not db.exists() else "error"
    try:
        verify_sqlite_schema(conn, _TCC_FINGERPRINT)
        marks = ",".join("?" for _ in wanted)
        return (
            conn.execute(
                "SELECT service, client, auth_value, auth_reason, "  # noqa: S608
                "indirect_object_identifier FROM access "
                f"WHERE service IN ({marks})",
                wanted,
            ).fetchall(),
            None,
        )
    except SchemaDrift:
        return None, "schema-drift"
    except sqlite3.Error:
        return None, "error"
    finally:
        conn.close()


def grant_report(services: list[str] | None = None) -> dict:
    """``grant_identities``' mapping PLUS the classified per-db read reason (C7) —
    doctor prints the reason instead of unconditionally blaming FDA. Never raises.
    #318: an entry also carries ``target`` (AppleEvents' controlled app, when real),
    ``reason`` (TCC's auth_reason, denied rows only) and, for a prompt that timed out,
    the ``remediation`` that clears it."""
    wanted = services or _SERVICES
    u_rows, u_reason = _tcc_rows(_TCC_DB, wanted)
    s_rows, s_reason = _tcc_rows(_TCC_SYSTEM_DB, wanted)
    identities: dict[str, list[dict]] | None = None
    if not (u_rows is None and s_rows is None):
        identities = {}
        for rows in (u_rows, s_rows):
            for service, client, auth, reason, target in rows or []:
                entry = {"client": client}
                if target not in (None, "", "UNUSED"):
                    entry["target"] = target
                entry["granted"] = auth == 2
                if auth not in (0, 2):  # limited/prompt/future values: say which
                    entry["status"] = _TCC_AUTH.get(auth, f"unknown({auth})")
                if auth == 0:
                    entry["reason"] = _TCC_REASON.get(reason, f"unknown({reason})")
                    if reason == 9:  # the why is said once, in doctor's grant note
                        svc = service.removeprefix("kTCCService")
                        entry["remediation"] = f"tccutil reset {svc} {client}"
                identities.setdefault(service, []).append(entry)
    return {"identities": identities, "reasons": {"user": u_reason, "system": s_reason}}


def grant_identities(services: list[str] | None = None) -> dict | None:
    """Which identity holds each TCC grant — merged from the USER db and the SYSTEM
    db (FDA rows live only in the latter, #123). None when NEITHER is readable
    (reading either needs FDA for OUR responsible process: the spec §E
    chicken-and-egg). Never raises; a wrong claim is worse than no claim."""
    return grant_report(services)["identities"]


def _run_bundle_role(app: Path, role: str) -> None:
    # -E -s -P: ignore PYTHON* env vars, skip user site-packages, no unsafe
    # sys.path[0] prepend. Runtime must honor the same env-free guarantee that
    # scripts/build_app.sh smoke-tests with `env -i` — the bundled interpreter
    # must not let a caller's PYTHONPATH/PYTHONHOME/user-site shadow the
    # bundled macos_apps_mcp package or break getpath.
    exe = app / "Contents/MacOS/macos-apps-mcp"
    subprocess.run(
        [str(exe), "-E", "-s", "-P", "-m", "macos_apps_mcp", role],
        check=True,
        timeout=60,
    )


_IDENTITY_TIMEOUT = 2.0  # seconds for one WHOLE identity read; a test shortens it


def _daemon_identity() -> tuple[str, str] | None:
    """``(version, build)`` of the daemon that answers ``GET /identity`` on the socket
    (#568). ``("", "")`` for any other HTTP answer: a daemon without the route (every
    one up to 0.16.1 answers 404), or a 200 with a bad body. ``None`` when no HTTP
    answer comes, which is every transport error (no file, a refused connect, a read
    timeout, a read error) and a read that passes its total bound.
    ``daemon.bind_socket()`` listens before uvicorn serves, so a daemon in its start
    accepts the connect and stays silent, and it must not read as "another daemon".
    The answer is untrusted, and it is compared, never run. One request through its
    own client: the shim hop (``_uds_client_factory``) and its unlimited read are not
    used here."""
    import asyncio

    import httpx2

    from .daemon import socket_path

    async def read():
        async with httpx2.AsyncClient(
            transport=httpx2.AsyncHTTPTransport(uds=str(socket_path())),
            timeout=_IDENTITY_TIMEOUT,  # for each socket read, so not a bound
        ) as client:
            return await client.get("http://daemon/identity")

    try:
        # The bound of the whole read: a peer that drips one byte now and then passes
        # every per-read timeout, and the caller checks its deadline between reads.
        answer = asyncio.run(asyncio.wait_for(read(), _IDENTITY_TIMEOUT))
    except (httpx2.TransportError, TimeoutError):
        return None
    except httpx2.DecodingError:  # an HTTP answer whose body does not decode
        return "", ""
    if answer.status_code != 200:
        return "", ""
    try:
        data = answer.json()
        return str(data["version"]), str(data["build"])
    except (ValueError, KeyError, TypeError):
        return "", ""


def _kickstart() -> subprocess.CompletedProcess:
    """The one restart of the agent: launchd kills the running daemon and starts it
    again. A call in flight ends with the shim's uncertain-outcome answer."""
    return subprocess.run(
        ["launchctl", "kickstart", "-k", f"gui/{os.getuid()}/{BUNDLE_ID}"],
        capture_output=True,
        text=True,
    )


# Calculated: at least twice the largest observed first start of a new bundle (about
# 2 min 20 s). The acceptance sitting on a Mac checks it.
_DAEMON_WAIT = 300  # seconds
_RESTART_HINT = (
    "Check that macos-apps-mcp is turned on in System Settings → General → "
    f"Login Items, and check `launchctl print gui/$(id -u)/{BUNDLE_ID}` and the "
    "logs. Then restart it in Terminal: "
    f"launchctl kickstart -k gui/$(id -u)/{BUNDLE_ID}"
)


def _wait_notice(message: str) -> subprocess.Popen:
    """Start ONE alert that says why nothing opens yet, and return its child at once:
    the caller ends the child when the wait is over. The text travels as an argument,
    never spliced into the AppleScript source. The alert also ends by itself, so a
    lost parent leaves no dialog for ever."""
    return subprocess.Popen(
        [
            "osascript",
            "-e",
            "on run argv",
            "-e",
            'display alert "macos-apps-mcp" message (item 1 of argv) '
            f"giving up after {_DAEMON_WAIT + 10}",
            "-e",
            "end run",
            message,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _end_notice(notice: subprocess.Popen) -> None:
    """End the alert of the wait and reap its child. A child that ignores the signal
    is killed, so it cannot hold the exit."""
    notice.terminate()
    try:
        notice.wait(2)
    except subprocess.TimeoutExpired:
        notice.kill()


def _wait_for_daemon(
    want: tuple[str, str] | None = None, timeout: float | None = None
) -> None:
    """Wait until the daemon ANSWERS on the socket, for at most ``_DAEMON_WAIT``
    seconds. A socket file proves nothing: a killed daemon leaves its file.

    With ``want`` (`launch`): the answer must be that identity. A daemon that answers
    with another one is restarted, once, and the person sees one alert until the wait
    ends. Nothing is ever restarted while nothing answers: that is a daemon in its
    start, or none at all, and a restart would kill the start.

    Without ``want`` (`install-agent`, whose caller can be another Python than the
    bundle): any answer ends the wait, and nothing is compared or restarted."""
    deadline = time.monotonic() + (_DAEMON_WAIT if timeout is None else timeout)
    notice = None
    first, kicked = True, False
    try:
        while True:
            restarted = kicked  # before this read
            seen = _daemon_identity()
            if seen is not None and (want is None or seen == want):
                return
            if want is not None and seen is not None and not kicked:
                kicked = True
                kick = _kickstart()
                if kick.returncode != 0:
                    raise NativeError(
                        "launchctl did not restart the background service: "
                        f"{kick.stderr.strip()}"
                    )
            if first and want is None:
                print(
                    f"waiting for the daemon to answer (up to {_DAEMON_WAIT} s): the "
                    "first start can take a few minutes",
                    file=sys.stderr,
                )
            elif first:
                # After the restart, so the text is true. It stays true when a
                # restart comes later in this wait: it shows ONE alert.
                message = (
                    "Waiting for the background service to answer. The first start "
                    "after an install or an update can take a few minutes. The "
                    "dashboard opens when the service answers."
                )
                if kicked:
                    message = (
                        "The background service was another version or build than "
                        f"this app, so it was restarted. {message} Reconnect your "
                        "MCP clients afterwards."
                    )
                with contextlib.suppress(OSError):  # optional: the wait goes on
                    notice = _wait_notice(message)
            first = False
            if time.monotonic() >= deadline:
                if restarted and seen is not None:
                    # Text from a socket: named only when it is short and plain.
                    plain = all(0 < len(s) <= 40 and s.isprintable() for s in seen)
                    named = f" (version {seen[0]}, build {seen[1]})" if plain else ""
                    raise NativeError(
                        "Another copy of the background service answers on the "
                        f"socket and does not stop after a restart{named}. Quit "
                        f"that copy when you started it by hand. {_RESTART_HINT}"
                    )
                raise NativeError(
                    f"The background service did not answer in time. {_RESTART_HINT}"
                )
            time.sleep(0.5)
    finally:
        if notice is not None:
            _end_notice(notice)


def _request_grants_via_daemon() -> None:
    """Fire every consent prompt FROM the daemon process (bundle identity — prompts
    from this terminal would attach to the terminal instead). doctor(request=True)
    is the existing proactive-prompt pass."""
    import asyncio

    from fastmcp import Client
    from fastmcp.client.transports import StreamableHttpTransport

    from .daemon import _uds_client_factory, socket_path

    async def go():
        transport = StreamableHttpTransport(
            "http://daemon/mcp", httpx_client_factory=_uds_client_factory(socket_path())
        )
        async with Client(transport) as c:
            await c.call_tool("doctor", {"request": True}, timeout=200)

    try:
        # Hard ceiling (#123): the streamable-http client can hang in TEARDOWN after
        # the doctor call already completed (seen once during #71 acceptance). The
        # prompts fired server-side by then, so a timeout here is a note, not a
        # failure — never leave install-agent wedged on a cosmetic close.
        asyncio.run(asyncio.wait_for(go(), timeout=240))
    except TimeoutError:
        print(
            "note: prompt pass finished but the connection close timed out "
            "(harmless); continuing.",
            file=sys.stderr,
        )


def _quarantine_guard(app: Path) -> None:
    q = subprocess.run(
        ["xattr", "-p", "com.apple.quarantine", str(app)], capture_output=True
    )
    if q.returncode == 0:  # quarantined download — verify, then strip (translocation)
        try:
            subprocess.run(["spctl", "-a", str(app)], check=True)
        except subprocess.CalledProcessError:
            raise NativeError(
                "bundle failed Gatekeeper assessment — sign and notarize it "
                "(scripts/build_app.sh --sign … --notarize …), or remove the "
                "quarantine manually. Do not retry."
            ) from None
        subprocess.run(["xattr", "-dr", "com.apple.quarantine", str(app)], check=True)


def _is_app_link(link: Path) -> bool:
    """True for a link into any app's CLI wrapper, broken or not. Anything else at that
    name (`uv tool install macos-apps-mcp` writes the same name) is never ours."""
    return link.is_symlink() and os.readlink(link).endswith("/" + _CLI_WRAPPER)


def _link_cli(app: Path) -> str:
    """Link the bundle's CLI wrapper into ~/.local/bin and say what happened. An app
    link to another bundle is moved to this one; any other file stays untouched. Never
    raises: a missing link must not stop the dashboard."""
    target = str(app.resolve() / _CLI_WRAPPER)
    link = _CLI_LINK
    try:
        if not Path(target).exists():
            return "CLI not linked: this build of the app has no CLI wrapper"
        if os.path.lexists(link) and not _is_app_link(link):
            return f"CLI not linked: {link} is not an app link; left as is"
        if not (link.is_symlink() and os.readlink(link) == target):
            link.parent.mkdir(parents=True, exist_ok=True)
            link.unlink(missing_ok=True)
            link.symlink_to(target)
    except OSError as e:
        return f"CLI not linked: {e}"
    on_path = str(link.parent) in os.environ.get("PATH", "").split(os.pathsep)
    hint = "" if on_path else f" ({link.parent} is not on PATH: uv tool update-shell)"
    return f"CLI: {link} -> {target}{hint}"


def _note_open(path: str, opened: bool) -> None:
    """One line in the open log: the UTC time, whether a browser opened the dashboard,
    and the page PATH. The path only, because the URL query holds the page key (D-54).
    Never raises: a log must not stop the dashboard."""
    # shortcut: an unbounded append of one short line per open; rotate it if opens
    # ever number in the thousands.
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    line = f"{stamp} dashboard {'opened' if opened else 'not opened'} {path}\n"
    with contextlib.suppress(OSError):
        _OPEN_LOG.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with _OPEN_LOG.open("a") as f:
            f.write(line)


def _alert(message: str) -> None:
    """A dialog, for a start that has no Terminal to print to. The text travels as an
    argument, never spliced into the AppleScript source."""
    subprocess.run(
        [
            "osascript",
            "-e",
            "on run argv",
            "-e",
            'display alert "macos-apps-mcp" message (item 1 of argv) as critical',
            "-e",
            "end run",
            message.strip()[:2000],
        ],
        capture_output=True,
    )


def launch() -> None:
    """`launch` — what opening the .app in Finder, the Dock or Spotlight does: the
    bundle's sitecustomize runs this role on a start with no arguments. The first open
    registers the agent, shows the permission dialogs once (the Health page itself
    never prompts, D-14) and opens Health. A first open that failed half-way runs
    again. Later opens go to the dashboard home. Every open links the CLI. Such a start
    has no visible stderr, so a failure is an alert."""
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err):
            app = Path(sys.executable).parents[2]
            if app != _APP:  # a Downloads start runs translocated, at a random path
                raise NativeError(
                    f"The app runs from {app}. Move it to /Applications with "
                    "Finder, then open it again."
                )
            status = agent_status()
            if status == "requires-approval":
                raise NativeError(
                    "macOS stopped the background service. Turn on macos-apps-mcp in "
                    "System Settings → General → Login Items, then open it again."
                )
            from . import doctor  # lazy: it pulls the native layer

            # #568: launchd keeps the old daemon process after the bundle is replaced.
            mine = (doctor.version(), doctor.build_stamp())
            first = status != "enabled" or _SETUP_PENDING_FILE.exists()
            if first:
                _SETUP_PENDING_FILE.parent.mkdir(
                    mode=0o700, parents=True, exist_ok=True
                )
                _SETUP_PENDING_FILE.touch()
                if status != "enabled":  # this process IS the bundle: in-process
                    register_agent()
                _wait_for_daemon(mine)
                _request_grants_via_daemon()
                _SETUP_PENDING_FILE.unlink()
            else:  # returns at once when the daemon is this app's own
                _wait_for_daemon(mine)
            _link_cli(app)
            page = ["health"] if first else []
            opened = dashboard(page)
            _note_open("/" + page[0] if page else "/", opened)
            if not opened:
                raise NativeError(
                    "No browser opened the dashboard. Run `macos-apps-mcp dashboard` "
                    "in Terminal to get its link."
                )
    except SystemExit:  # dashboard() wrote the reason to stderr
        _alert(err.getvalue())
        raise
    except Exception as e:
        _alert(f"{err.getvalue()}{e}")
        raise SystemExit(1) from None


def install_agent(argv: list[str]) -> None:
    app = _APP
    if argv[:1] == ["--app"]:
        if len(argv) < 2:
            print("usage: install-agent [--app <path-to.app>]", file=sys.stderr)
            raise SystemExit(2)
        app = Path(argv[1]).resolve()  # the printed command and the link need it
    if not (app / "Contents/MacOS/macos-apps-mcp").exists():
        print(
            f"no bundle at {app} — build one with scripts/build_app.sh "
            "(then copy to /Applications)",
            file=sys.stderr,
        )
        raise SystemExit(2)
    _quarantine_guard(app)
    _run_bundle_role(app, "register")
    _wait_for_daemon()  # any answer: an update keeps its documented kickstart
    _request_grants_via_daemon()
    exe = app / "Contents/MacOS/macos-apps-mcp"
    snippet = {
        "command": str(exe),
        "args": ["-E", "-s", "-P", "-m", "macos_apps_mcp", "shim"],
    }
    print(_link_cli(app))
    print(
        "Full Disk Access must be granted by hand — opening the pane:\n"
        "  open 'x-apple.systempreferences:com.apple.preference.security"
        "?Privacy_AllFiles'\n"
        f"Point each MCP client at the shim:\n{json.dumps(snippet, indent=2)}"
    )


# Home-relative, and deliberately NOT audit.state_dir() — same rationale as the daemon
# socket (see the comment above daemon._DEFAULT_SOCKET_DIR): three processes must agree
# on this path — the launchd daemon that READS it (no shell env at all), the
# shell-invoked `allow-send` that WRITES it, and a client-spawned shim — and
# XDG_STATE_HOME is not guaranteed identical across them. Routing this through
# state_dir() (as #141 briefly did) makes the consent gate fail OPEN: an operator with
# XDG_STATE_HOME exported runs `macos-apps-mcp allow-send off`, the write and the
# confirming read both land in the XDG dir, and the daemon keeps reading the home path
# and keeps send_mail/reply_all/forward_mail registered while telling the operator the
# gate is closed. Tests isolate this by monkeypatching the constant itself (see
# tests/conftest.py), never by moving the path.
_ALLOW_SEND_FILE = Path.home() / ".local/state/macos-apps-mcp/allow_send"
# The adapter deny-list file: same three-process reason as the comment above (home-
# pinned, never state_dir()); tests patch the constant (tests/conftest.py), never HOME.
_ADAPTERS_OFF_FILE = Path.home() / ".local/state/macos-apps-mcp/adapters_off"
# What an adapters_off file that exists but cannot be read means: every adapter OFF
# (owner, 2026-10-22 — the deny-list fails closed, never open). No adapter has it.
ADAPTERS_ALL_OFF = "*"
# The dashboard page key (D-19): home-pinned for the same three-process reason as the
# constants above (the daemon writes it, the `dashboard` CLI role reads it), in the
# daemon's 0700 socket folder; tests patch the constant (tests/conftest.py).
_DASHBOARD_KEY_FILE = Path.home() / ".local/state/macos-apps-mcp/daemon/dashboard_key"


def is_daemon_role() -> bool:
    """True when THIS process is the launchd daemon.

    Reads **argv first**, and that is the whole point. ``daemon.serve()`` sets
    ``MACOS_APPS_MCP_ROLE`` before its own ``from .server import mcp`` — but
    ``macos_apps_mcp/__init__.py`` already did ``from .server import mcp`` when the
    package was imported, several frames earlier, so by the time the env var is set
    every tool has ALREADY been registered and the gate has already been read. The flag
    therefore never influenced registration in the daemon, and the outbound tier could
    not be enabled there at all: ``outbound_status()`` reported
    ``{"registered": [], "configured": ["mail"]}`` on a freshly restarted daemon whose
    toggle plainly said ``mail``, and ``doctor`` blamed it on a stale restart —
    permanently, because a restart could never fix it.

    ``sys.argv`` is available at the earliest possible moment and is what ``cli.main()``
    dispatches on, so it is the honest source of truth. The env var stays supported: it
    is how a test (or anything embedding the server) says the same thing.
    """
    return os.environ.get("MACOS_APPS_MCP_ROLE") == "daemon" or sys.argv[1:2] == [
        "daemon"
    ]


def _read_small(path: Path, *, follow: bool = True, limit: int = 4096) -> str:
    """A small regular state file's text, read without ever blocking: a FIFO, device or
    directory at ``path`` (or, with ``follow=False``, a symlink) raises ``OSError``
    instead of hanging or flooding the daemon before it serves (review of #415).
    Absent raises ``FileNotFoundError``; a stray byte is replaced."""
    flags = os.O_RDONLY | os.O_NONBLOCK | (0 if follow else os.O_NOFOLLOW)
    fd = os.open(path, flags)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(errno.EINVAL, "not a regular file", str(path))
        return os.read(fd, limit).decode("utf-8", "replace")
    finally:
        os.close(fd)


def allow_send_file() -> str:
    """The persisted outbound opt-in (``""`` when absent or unreadable: closed) — see
    tiers.allow_send. A stray byte is replaced: it can never name an adapter."""
    try:
        return _read_small(_ALLOW_SEND_FILE)
    except OSError:
        return ""


def adapters_off_file() -> str:
    """The persisted adapter deny-list (``""`` when absent) — see tiers.adapters_off.
    A file that exists but cannot be read is ``ADAPTERS_ALL_OFF``. A stray byte is
    replaced, so it costs one name (doctor lists it as unknown), never the import."""
    try:
        return _read_small(_ADAPTERS_OFF_FILE)
    except FileNotFoundError:
        return ""
    except OSError:
        return ADAPTERS_ALL_OFF


def write_adapters_off(names: Iterable[str]) -> None:
    """Replace the persisted deny-list with ``names`` (sorted, de-duplicated).

    Temp file in the same directory, fsync, then ``os.replace``: a daemon killed
    mid-write must not leave a truncated file, which would read as "everything on"
    (RESEARCH "Don't Hand-Roll"). Any failure removes the temp file and re-raises,
    and the previous file stays as it was."""
    _atomic_write(_ADAPTERS_OFF_FILE, ",".join(sorted(set(names))))


def _atomic_write(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` through a temp file in the same folder (mode 0600),
    fsync, then ``os.replace``; any failure removes the temp file and re-raises."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


# An empty key would match an empty cookie, and a short one is guessable.
_KEY_RE = re.compile(r"[A-Za-z0-9_-]{32,}")


def dashboard_key(*, create: bool = False) -> str | None:
    """The dashboard page key (D-19), or None when there is none to use.

    The daemon calls it once at start with ``create=True``: the file is written, from
    ``secrets.token_urlsafe(32)``, only when it is absent. The CLI role calls it
    without ``create``, so it never writes. Fail closed: a file that exists but cannot
    be read, or holds anything but a urlsafe token of 32 or more characters, is None
    and is never rewritten or repaired; any ``OSError`` is None too."""
    path = _DASHBOARD_KEY_FILE
    try:
        if create:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.chmod(path.parent, 0o700)  # mkdir's mode skips an existing folder
        try:
            # never a symlink: the daemon owns this file, and chmod would follow one
            key = _read_small(path, follow=False).strip()
        except FileNotFoundError:  # the only case that leads to a write
            if not create:
                return None
            key = secrets.token_urlsafe(32)
            _atomic_write(path, key)
        if not _KEY_RE.fullmatch(key):
            return None
        if create:
            os.chmod(path, 0o600)
    except OSError:
        return None
    return key


def dashboard(argv: list[str]) -> bool:
    """`dashboard [page]` — print the dashboard link with its page key and open it
    (D-19), on ``page`` (for example ``health``) when one is named. True when a
    browser opened it.

    A CLI role, not an MCP tool, for the `allow-send` reason: the key is the operator's.
    The boundary is the account (the model's shell runs as the same account and could
    read the file), so the key stays out of `doctor`, logs and pages, where it would
    reach a transcript by accident. It reads the key file only: it never writes it,
    binds a socket or starts a server. The opener hands the URL to `osascript` on
    stdin: other macOS accounts can read every process's arguments (`ps -axo
    user,args`), and a set `BROWSER` variable would route a plain open through a
    subprocess with the URL as an argument."""
    key = dashboard_key()
    if key is None:
        print(
            f"macos-apps-mcp: no usable dashboard key at {_DASHBOARD_KEY_FILE}. The "
            "daemon writes it when it starts: remove the file if it exists, then "
            f"restart the daemon (launchctl kickstart -k gui/$(id -u)/{BUNDLE_ID}), "
            "or install it (macos-apps-mcp install-agent).",
            file=sys.stderr,
        )
        raise SystemExit(2)
    from .daemon import DASHBOARD_HOST, DASHBOARD_PORT  # lazy: see uninstall_agent

    # "/key" is the Guard's KEY_PATH, written out: deploy does not import the dashboard.
    url = f"http://{DASHBOARD_HOST}:{DASHBOARD_PORT}/key?k={key}"
    if argv:  # the Guard's _PAGE_RE decides whether the link follows it
        url += f"&to=/{argv[0]}"
    print(url)
    opened = webbrowser.MacOSXOSAScript("default").open(url)
    if not opened:
        print("no browser opened: open the link above in your browser", file=sys.stderr)
    return opened


def allow_send(argv: list[str]) -> None:
    """`allow-send [mail|messages|all|off]` — show or set the outbound gate, then
    restart the daemon so it re-registers. Deliberately NOT an MCP tool: the gate is the
    operator's consent, so the model must not be able to grant itself sending (and the
    restart would drop the caller's own connection)."""
    current = allow_send_file().strip()
    if not argv:
        print(current or "off")
        return
    value = "" if argv[0] in ("off", "none", "") else argv[0]
    _ALLOW_SEND_FILE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _ALLOW_SEND_FILE.write_text(value)
    # Registration happens at import, so the running daemon still has the old gate.
    # No agent registered (stdio-only user) → nothing to restart, and that is fine.
    kick = _kickstart()
    print(
        f"outbound: {value or 'off'}"
        + (
            "\ndaemon restarted — reconnect your MCP client"
            if kick.returncode == 0
            else f"\nno daemon restarted ({kick.stderr.strip()}); restart your "
            "stdio server for this to take effect"
        )
    )


def uninstall_agent() -> None:
    from .daemon import socket_path

    app = _APP
    if (app / "Contents/MacOS/macos-apps-mcp").exists():
        _run_bundle_role(app, "unregister")
    socket_path().unlink(missing_ok=True)
    if _is_app_link(_CLI_LINK):  # never uv tool install's file of the same name
        _CLI_LINK.unlink()
    print(
        "agent unregistered. To wipe grants: tccutil reset All ren.lav.macos-apps-mcp"
    )
