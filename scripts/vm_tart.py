"""Tart and ssh helpers of the acceptance VM harness (Phase 05.13).

    uv run python scripts/vm_tart.py up --name mcp-dev-<stamp> --share <dir>
    uv run python scripts/vm_tart.py doctor --dest <user@host>
    uv run python scripts/vm_tart.py down --name mcp-dev-<stamp>

D-13: a run never boots the golden image. `up` clones `mcp-golden` and refuses the
names of the golden and its rollback clone; only `vm_golden.py boot` and `maintain`
boot it. Every ssh call uses BatchMode=yes, ConnectTimeout=10 and
StrictHostKeyChecking=accept-new with the default known_hosts: all clones share one
host key, so the socket forward of `tests/device/conftest.py` needs no change. Every
doctor() call has a time bound (D-16).

A record line (a result line that goes into a log, evidence, a SUMMARY or a PR) passes
`public_line`. Operator output (the `dest:` line of `up`) does not: never record it.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

GOLDEN = "mcp-golden"
PRE_SITTING = "mcp-golden-pre-sitting"
GUEST_USER = "admin"
GUEST_SHARE = "/Volumes/My Shared Files/share"
MANIFEST = "/etc/macos-apps-mcp-vm"
MAX_RUNNING = 2  # D-11
BUNDLE_ID = "ren.lav.macos-apps-mcp"
APP = "/Applications/macos-apps-mcp.app"
REMOTE_SOCKET = ".local/state/macos-apps-mcp/daemon/mcp.sock"
ACCEPTANCE_ROOT = Path.home() / "Developer/.acceptance"
KEYS = [
    *("m10", "m11", "m12", "m13", "m14", "m15", "m16", "m17", "m19"),
    *("open-finder", "open-dock", "open-spotlight", "open-first", "open-again"),
]
WITHHELD = "withheld: a line with private text was not printed"
SSH_OPTIONS = (
    "BatchMode=yes",
    "ConnectTimeout=10",
    "StrictHostKeyChecking=accept-new",
)
_HOME_MARKS = [m for m in (str(Path.home()), "/" + "Users" + "/") if len(m) > 1]
_PROCS: dict[str, subprocess.Popen] = {}  # the `tart run` processes this module started


class HarnessError(Exception):
    """A broken VM, grant or fixture (D-06). Never the result of a check."""


class Interrupted(HarnessError):
    """A signal ended the run (`vm_acceptance.on_signal`): no wait loop may read it
    as one missed try."""


# --- pure rules ----------------------------------------------------------------------


def key_of(test_name: str) -> str | None:
    """The key of a test name: `test_m10_x` is m10, `test_open_finder` open-finder."""
    for key in KEYS:
        stem = "test_" + key.replace("-", "_")
        if test_name == stem or test_name.startswith(stem + "_"):
            return key
    return None


def parse_list(text: str) -> list[dict]:
    return json.loads(text)


def golden_problem(vms: list[dict]) -> str | None:
    """Why a clone of the golden cannot start now, or None."""
    golden = next((v for v in vms if v.get("Name") == GOLDEN), None)
    if golden is None:
        return f"{GOLDEN} is missing"
    if golden.get("State") != "stopped":
        return f"{GOLDEN} is not stopped"
    running = sum(
        1 for v in vms if v.get("Source", "local") == "local" and v.get("Running")
    )
    if running >= MAX_RUNNING:
        return f"{running} macOS VMs run already (D-11: at most {MAX_RUNNING})"
    return None


CLONE_NAME = re.compile(r"mcp-(run|dev)-[0-9]{8}-[0-9]{6}")


def is_clone_name(name: str) -> bool:
    """The only VM names this module may start or delete (case-sensitive: the volume
    is not, so `MCP-GOLDEN` must never pass)."""
    return CLONE_NAME.fullmatch(name) is not None


def run_name(now: datetime) -> str:
    return "mcp-run-" + now.strftime("%Y%m%d-%H%M%S")


PAGE_KEY_PARAM = "?" + "k="  # the dashboard page key parameter, split for the scan
# a URL or a path that carries a query: the query can hold the page key (D-54)
_QUERY = re.compile(r"/[^\s]*\?")


def public_line(text: str) -> str:
    """A record line: a line with an at sign, a home path, a page key or a URL or
    path with a query is withheld."""
    private = ("~/", "/private/var/folders", "/var/folders", PAGE_KEY_PARAM)
    if "@" in text or any(m in text for m in (*_HOME_MARKS, *private)):
        return WITHHELD
    if _QUERY.search(text):
        return WITHHELD
    return text


def url_path(url: str) -> str:
    """The path of a URL: the query can hold the page key, so it is dropped."""
    return urlsplit(url).path


def has_query(url: str) -> bool:
    """True when the URL has a query. An unread (empty) URL fails closed."""
    return not url or "?" in url


def doctor_ok(report) -> bool:
    return isinstance(report, dict) and report.get("summary") == "all 12 surfaces OK"


def pick_window(windows: list[dict], name: str) -> int:
    """The id of the one `tart` window whose title holds the clone name."""
    # the window server names the owner "Tart" (seen 2026-12-10), the CLI is `tart`
    hits = [
        w
        for w in windows
        if w["owner"].lower() == "tart" and name in (w["title"] or "")
    ]
    if len(hits) != 1:
        raise HarnessError(f"{len(hits)} tart windows match the clone name, need 1")
    return hits[0]["id"]


# --- processes -----------------------------------------------------------------------


def _run(argv, timeout=120, env=None) -> subprocess.CompletedProcess:
    """The one door to a subprocess. Tests replace it."""
    try:
        return subprocess.run(
            argv, capture_output=True, text=True, timeout=timeout, env=env
        )
    except subprocess.TimeoutExpired:
        raise HarnessError(
            f"{Path(argv[0]).name} did not finish in {timeout} s"
        ) from None


def tart(*args: str, timeout: int = 120) -> subprocess.CompletedProcess:
    env = {**os.environ, "TART_NO_AUTO_PRUNE": "1"}  # a run never prunes the OCI cache
    return _run(["tart", *args], timeout, env)


def ssh_argv(dest: str, *remote: str) -> list[str]:
    argv = ["ssh"]
    for option in SSH_OPTIONS:
        argv += ["-o", option]
    return [*argv, dest, shlex.join(remote)]


def sh(dest: str, *remote: str, timeout: int = 120) -> subprocess.CompletedProcess:
    """Run a command in the guest. Returns the result; ssh failures raise."""
    done = _run(ssh_argv(dest, *remote), timeout)
    err = done.stderr or ""
    if done.returncode == 255 and (
        "Host key verification failed" in err
        or "HOST IDENTIFICATION HAS CHANGED" in err
    ):
        ip = dest.rsplit("@", 1)[-1]
        raise HarnessError(f"the ssh host key changed: run ssh-keygen -R {ip}")
    return done


def must(dest: str, *remote: str, timeout: int = 120) -> str:
    """Like `sh`, but a non-zero exit is a HarnessError. Returns stripped stdout."""
    done = sh(dest, *remote, timeout=timeout)
    if done.returncode != 0:
        raise HarnessError(f"a guest command exited {done.returncode}: {remote[0]}")
    return (done.stdout or "").strip()


def _answers(argv: list[str], timeout: int) -> bool:
    """One try of a wait loop: a try that hangs past its timeout is a miss, not the
    end of the wait (a booting guest can hold an ssh handshake, 2026-12-10)."""
    try:
        return _run(argv, timeout).returncode == 0
    except Interrupted:
        raise
    except HarnessError:
        return False


def _wait_ssh(dest: str, bound: int = 180) -> None:
    end = time.monotonic() + bound
    while time.monotonic() < end:
        if _answers(ssh_argv(dest, "true"), 15):
            return
        time.sleep(3)
    raise HarnessError(f"ssh did not answer within {bound} s")


def _wait_daemon(dest: str, bound: int = 180) -> None:
    """A fresh boot is slow (load above 100): wait until the daemon socket answers."""
    sock = "$HOME/" + REMOTE_SOCKET
    probe = (
        f'/usr/bin/curl -s -m 5 -o /dev/null --unix-socket "{sock}" http://localhost/'
    )
    end = time.monotonic() + bound
    while time.monotonic() < end:
        if _answers(ssh_argv(dest, "sh", "-c", probe), 20):
            return
        time.sleep(5)
    raise HarnessError(f"the daemon socket did not answer within {bound} s")


class NoIdentityRoute(HarnessError):
    """404 for /identity: the daemon is older than #568 (0.16.1 and before)."""


def identity(dest: str) -> dict:
    """GET /identity from the guest daemon over its socket: {version, build} (#568)."""
    sock = "$HOME/" + REMOTE_SOCKET
    probe = f'/usr/bin/curl -s -m 5 --unix-socket "{sock}" http://localhost/identity'
    done = sh(dest, "sh", "-c", probe)
    if "Not Found" in (done.stdout or ""):
        raise NoIdentityRoute("the daemon has no /identity route")
    try:
        data = json.loads(done.stdout)
    except ValueError:
        raise HarnessError("the daemon did not answer /identity") from None
    return data if isinstance(data, dict) else {}


def read_manifest(dest: str) -> dict:
    done = sh(dest, "sudo", "-n", "cat", MANIFEST)
    if done.returncode != 0:
        raise HarnessError("the VM has no image manifest")
    return json.loads(done.stdout)


def start(name: str, share_dir: Path) -> str:
    """Run an existing VM with a window; wait for ssh and the daemon. Returns the dest.

    `up` calls it for a clone. `vm_golden.py boot` calls it for the golden (D-13).
    """
    log = Path(share_dir).parent / f"tart-{name}.log"
    with log.open("ab") as out:
        _PROCS[name] = subprocess.Popen(
            ["tart", "run", name, f"--dir=share:{share_dir}:ro"],
            stdout=out,
            stderr=out,
            start_new_session=True,
            env={**os.environ, "TART_NO_AUTO_PRUNE": "1"},
        )
    ip = tart("ip", name, "--wait", "120", timeout=150).stdout.strip()
    if not ip:
        raise HarnessError("the VM got no IP address")
    dest = f"{GUEST_USER}@{ip}"
    _wait_ssh(dest)
    _wait_daemon(dest)
    return dest


def up(name: str, share_dir: Path, need_manifest: bool = True) -> str:
    """Clone the golden, start it with a window, wait for ssh. Returns the dest."""
    if not is_clone_name(name):  # D-13: never the golden, its rollback or a base image
        raise HarnessError("a run starts only a clone named mcp-run-* or mcp-dev-*")
    problem = golden_problem(parse_list(tart("list", "--format", "json").stdout))
    if problem:
        raise HarnessError(problem)
    if tart("clone", GOLDEN, name, timeout=600).returncode != 0:
        raise HarnessError(f"tart could not clone {GOLDEN}")
    try:
        dest = start(name, share_dir)
        if need_manifest:
            read_manifest(dest)
        return dest
    except Interrupted:
        raise  # D-37: the runner keeps an interrupted run's clone (`down(keep=True)`)
    except BaseException:
        down(name)  # never strand a clone
        raise


def dest_of(name: str) -> str:
    """The ssh destination of a running VM."""
    ip = tart("ip", name, timeout=30).stdout.strip()
    if not ip:
        raise HarnessError(f"{name} has no IP address (is it running?)")
    return f"{GUEST_USER}@{ip}"


def stop(name: str) -> None:
    """Stop a VM (a clone, or the golden from `vm_golden.py`) and reap its process."""
    tart("stop", name, "--timeout", "30", timeout=90)
    proc = _PROCS.pop(name, None)
    if proc is not None:
        try:
            proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            proc.kill()


def down(name: str, keep: bool = False) -> None:
    """Stop a clone and delete it. Only names `mcp-run-*` and `mcp-dev-*` pass."""
    if not is_clone_name(name):
        raise HarnessError(
            "a run stops and deletes only a clone named mcp-run-* or mcp-dev-*"
        )
    stop(name)
    if not keep:
        tart("delete", name)


def start_apps(dest: str) -> None:
    """doctor reads a closed Automation app as `not_running`, so not 12 of 12
    (spike 012; Notes, Messages and Music too, 2026-12-10)."""
    from macos_apps_mcp.runtime import BUNDLE_IDS

    for bundle in BUNDLE_IDS.values():
        sh(dest, "open", "-g", "-b", bundle)
    time.sleep(10)


# --- the daemon ----------------------------------------------------------------------


def call(dest: str, tool: str, args: dict, bound: float):
    """Call a tool of the guest daemon through a forwarded socket and `build_shim`.

    The bound is client side: the shim hop has no read deadline (AGENTS.md, #170).
    Returns (is_error, data, text).
    """
    from fastmcp import Client

    from macos_apps_mcp import daemon

    home = must(dest, "pwd")
    there = f"{home}/{REMOTE_SOCKET}"

    async def go(sock: Path):
        async with Client(daemon.build_shim(sock)) as client:
            r = await asyncio.wait_for(
                client.call_tool(tool, args, raise_on_error=False), bound
            )
        data = r.structured_content or {}
        if set(data) == {"result"}:
            data = data["result"]
        text = "".join(getattr(c, "text", "") for c in (r.content or []))
        return bool(r.is_error), data, text

    # /tmp: a unix socket path has a 104-byte limit
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        here = Path(tmp) / "mcp.sock"
        argv = ["ssh"]
        for option in (*SSH_OPTIONS, "ExitOnForwardFailure=yes"):
            argv += ["-o", option]
        tunnel = subprocess.Popen([*argv, "-N", "-L", f"{here}:{there}", dest])
        try:
            for _ in range(75):  # at most 15 s
                if here.exists() or tunnel.poll() is not None:
                    break
                time.sleep(0.2)
            if not here.exists():
                raise HarnessError("no daemon socket was forwarded from the VM")
            try:
                return asyncio.run(go(here))
            except TimeoutError:
                raise HarnessError(
                    f"{tool} did not answer within {bound:g} s"
                ) from None
        finally:
            tunnel.terminate()
            tunnel.wait()


def doctor(dest: str, bound: float = 60) -> dict:
    """doctor() with a time bound (D-16). A hang is a harness error, never a pass."""
    try:
        is_error, data, _ = call(dest, "doctor", {"request": False}, bound)
    except HarnessError as exc:
        raise HarnessError(f"grants missing or a prompt is pending: {exc}") from None
    except Exception as exc:  # the shim could not reach the daemon
        raise HarnessError(f"doctor() failed: {type(exc).__name__}") from None
    if is_error or not isinstance(data, dict):
        raise HarnessError("doctor() returned an error")
    return data


# --- the window ----------------------------------------------------------------------


def _windows() -> list[dict]:
    import objc

    ns: dict = {}
    cg = objc.loadBundle(
        "CoreGraphics",
        {},
        bundle_path="/System/Library/Frameworks/CoreGraphics.framework",
    )
    objc.loadBundleFunctions(cg, ns, [("CGWindowListCopyWindowInfo", b"@II")])
    # every window but the desktop: a clone window on another Space of the host is
    # not "on screen", and screencapture -l still captures it (2026-12-10)
    raw = ns["CGWindowListCopyWindowInfo"](16, 0) or []
    return [
        {
            "owner": str(w.get("kCGWindowOwnerName") or ""),
            "title": str(w.get("kCGWindowName") or ""),
            "id": int(w["kCGWindowNumber"]),
        }
        for w in raw
    ]


def window_id(name: str) -> int:
    return pick_window(_windows(), name)


def screenshot(name: str, path: Path) -> None:
    """The host captures the Tart window of the clone: no grant inside the guest."""
    done = _run(["screencapture", "-x", "-l", str(window_id(name)), str(path)], 30)
    if done.returncode != 0:
        raise HarnessError("screencapture failed")


# --- CLI -----------------------------------------------------------------------------


def say(line: str) -> None:
    """Print a record line."""
    print(public_line(line))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("up")
    p.add_argument("--name", required=True)
    p.add_argument("--share", required=True, type=Path)
    p.add_argument("--no-manifest", action="store_true")
    p = sub.add_parser("down")
    p.add_argument("--name", required=True)
    p.add_argument("--keep", action="store_true")
    p = sub.add_parser("doctor")
    p.add_argument("--dest", required=True)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "up":
            dest = up(args.name, args.share, need_manifest=not args.no_manifest)
            print(f"dest: {dest}")  # operator output: the next command needs it
            return 0
        if args.cmd == "down":
            down(args.name, keep=args.keep)
            return 0
        start_apps(args.dest)
        report = doctor(args.dest)
        say(f"doctor: {report.get('summary')}")
        return 0 if doctor_ok(report) else 1
    except HarnessError as exc:
        say(f"harness: error: {exc}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
