"""The session of the VM checks (Phase 05.13): the environment contract, the session
start, and the helpers that the checks share.

A broken VM, grant or fixture raises `HarnessError` (D-06): a fixture or helper
raises it, so the test ERRORS and the record reads `harness: error`. A check uses
`assert`, so a real miss FAILS. Every guest command has a time bound (D-16).
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from fastmcp import Client
from fastmcp.client.transports import StdioTransport

from macos_apps_mcp import registry
from scripts import vm_golden, vm_tart
from scripts.vm_tart import HarnessError, public_line
from tests.device.guard import Owned, refusal
from tests.device.vm.driver import Driver
from tests.device.vm.probe_run import no_probe_running

# The sheet order: the two-digit file prefix -> the keys of its tests, in order
# (RESEARCH Pattern 1). 05 is the harness smoke, which has no key.
SHEET_ORDER: dict[str, list[str]] = {
    "05": [],
    "10": ["m10", "open-finder", "m12"],
    "20": ["open-dock", "open-spotlight"],
    "30": ["m13"],
    "32": ["m14"],
    "34": ["m15"],
    "36": ["m16"],
    "50": ["m17"],
    "60": ["m11"],
    "70": ["open-first", "open-again"],
    "80": ["m17"],
    "90": ["m19"],
}
HERE = Path(__file__).resolve().parent
GUEST_DIR = "acceptance"  # under the guest home: the probe, the fixtures, the jobs


def vm_gate(env=os.environ) -> None:
    """The gate of every vm test (D-10, D-13, D-38): skip unless MACOS_APPS_VM=1; then
    the target must be a running clone, and the ssh destination must be that clone."""
    if env.get("MACOS_APPS_VM") != "1":
        pytest.skip("vm tests skip unless the runner sets MACOS_APPS_VM=1")
    dest = env.get("MACOS_APPS_DEVICE_SSH") or ""
    if not dest:
        raise HarnessError(
            "MACOS_APPS_VM=1 needs MACOS_APPS_DEVICE_SSH: a vm test never acts on "
            "the Mac that runs pytest"
        )
    name = env.get("MACOS_APPS_VM_NAME") or ""
    if not vm_tart.is_clone_name(name):  # never the golden or its rollback (D-13)
        raise HarnessError(
            "MACOS_APPS_VM_NAME is not a clone named mcp-run-* or mcp-dev-*"
        )
    if vm_tart.dest_of(name) != dest:
        raise HarnessError(
            "MACOS_APPS_DEVICE_SSH is not the address of MACOS_APPS_VM_NAME"
        )


def _need(env, name: str) -> str:
    value = env.get(name) or ""
    if not value:
        raise HarnessError(f"{name} is not set")
    return value


@dataclass
class VmSession:
    """One clone under test. `state` carries facts from an earlier test file to a
    later one (a test that finds its state absent skips as `not exercised`)."""

    dest: str
    name: str
    evidence: Path
    build1: str | None = None
    build2: str | None = None
    home: str = ""
    manifest: dict = field(default_factory=dict)
    state: dict = field(default_factory=dict)

    @classmethod
    def from_env(cls, env=os.environ) -> VmSession:
        return cls(
            dest=_need(env, "MACOS_APPS_DEVICE_SSH"),
            name=_need(env, "MACOS_APPS_VM_NAME"),
            evidence=Path(_need(env, "MACOS_APPS_VM_EVIDENCE")),
            build1=env.get("MACOS_APPS_VM_BUILD1") or None,
            build2=env.get("MACOS_APPS_VM_BUILD2") or None,
        )

    # --- guest commands ---------------------------------------------------------------

    def sh(self, *cmd: str, timeout: int = 120) -> subprocess.CompletedProcess:
        """A guest command over ssh. An expired bound is a HarnessError."""
        return vm_tart.sh(self.dest, *cmd, timeout=timeout)

    def must(self, *cmd: str, timeout: int = 120) -> str:
        """Like `sh`; a non-zero exit is a HarnessError. Returns stripped stdout."""
        done = self.sh(*cmd, timeout=timeout)
        if done.returncode != 0:
            raise HarnessError(f"a guest command exited {done.returncode}: {cmd[0]}")
        return (done.stdout or "").strip()

    @property
    def guest_dir(self) -> str:
        return f"{self.home}/{GUEST_DIR}"

    @property
    def probe_path(self) -> str:
        return f"{self.guest_dir}/probe/vm_probe.py"

    def push(self, src: Path, name: str, timeout: int = 120) -> None:
        """Copy a host folder to `~/acceptance/<name>/` in the guest."""
        rsh = " ".join(
            ["ssh", *(f"-o {o}" for o in vm_tart.SSH_OPTIONS)]
        )  # every option is one word: no quoting needed
        argv = [
            "rsync",
            "-a",
            "--delete",
            "--exclude",
            "__pycache__",
            "-e",
            rsh,
            f"{src}/",
            f"{self.dest}:{GUEST_DIR}/{name}/",
        ]
        if vm_tart._run(argv, timeout).returncode != 0:
            raise HarnessError(f"rsync of {name} to the guest failed")

    # --- the session start (D-06, D-53) -----------------------------------------------

    def start(self) -> VmSession:
        """Check the manifest, stage the probe and the fixtures, start the apps, read
        doctor() 12 of 12, check postfix and the Mail accounts. A miss raises."""
        self.home = self.must("pwd")
        self.manifest = vm_tart.read_manifest(self.dest)
        if self.manifest.get("driver") not in ("ssh", "terminal"):
            raise HarnessError("the image manifest names no driver route")
        self.must("mkdir", "-p", self.guest_dir)
        self.push(HERE / "probe", "probe")
        self.push(HERE / "fixtures", "fixtures")
        vm_tart.start_apps(self.dest)
        report = vm_tart.doctor(self.dest, bound=60)
        if not vm_tart.doctor_ok(report):
            summary = public_line(str(report.get("summary")))
            raise HarnessError(f"doctor() is not 12 of 12: {summary}")
        # D-55: no relayhost, an error: default transport, loopback listeners only.
        # sudo: postfix runs as root, and lsof lists only the caller's own processes.
        lsof = self.sh("sudo", "-n", "lsof", "-nP", "-iTCP:25", "-sTCP:LISTEN").stdout
        problem = vm_golden.postfix_problem(
            self.must("/usr/sbin/postconf", "-h", "relayhost"),
            self.must("/usr/sbin/postconf", "-h", "default_transport"),
            vm_golden.listeners_of(lsof or "", 25),
        )
        if problem:
            raise HarnessError(problem)
        accounts = Driver(self).osascript(
            'tell application id "com.apple.mail" to get email addresses '
            "of every account",
            timeout=90,
        )
        found = re.findall(r"[\w.+-]+@([\w.-]+)", accounts)
        if not found or any(not d.lower().endswith(".test") for d in found):
            raise HarnessError("a Mail account is not on the .test domain")
        return self


# --- the helpers of the checks ----------------------------------------------------

# The build stamp file inside an app bundle (written by scripts/build_app.sh).
STAMP_IN_APP = vm_golden.BUILD_STAMP.removeprefix(vm_tart.APP)
OPEN_LOG = ".local/state/macos-apps-mcp/open.log"  # deploy._OPEN_LOG, under the home
UPGRADE_WAIT_S = 300  # deploy._DAEMON_WAIT: a new bundle's first start can take minutes


def positive_control(name: str, fn):
    """Run the control of a refusal check (D-40). A failed control means a broken
    fixture: a HarnessError, never a failed check."""
    try:
        return fn()
    except Exception as exc:
        why = public_line(str(exc).splitlines()[0] if str(exc) else type(exc).__name__)
        raise HarnessError(f"positive control failed: {name}: {why[:200]}") from None


def identity(vm: VmSession) -> dict:
    """GET /identity from the guest daemon over its socket (bounded curl)."""
    return vm_tart.identity(vm.dest)


def daemon_pid(vm: VmSession) -> int | None:
    """The pid of the daemon's launchd job, or None when it runs no process."""
    uid = vm.must("id", "-u")
    done = vm.sh("launchctl", "print", f"gui/{uid}/{vm_tart.BUNDLE_ID}", timeout=30)
    hit = re.search(r"^\s*pid = (\d+)\s*$", done.stdout or "", re.M)
    return int(hit[1]) if hit else None


def daemon_runs(vm: VmSession) -> int:
    """launchd's count of the daemon's starts (`runs = N`): a restart adds one, so
    two reads count restarts that a pid sampled every 0.5 s can miss."""
    uid = vm.must("id", "-u")
    done = vm.sh("launchctl", "print", f"gui/{uid}/{vm_tart.BUNDLE_ID}", timeout=30)
    hit = re.search(r"^\s*runs = (\d+)\s*$", done.stdout or "", re.M)
    if not hit:
        raise HarnessError("launchctl print shows no run count of the daemon")
    return int(hit[1])


def installed_stamp(vm: VmSession) -> str:
    return vm.must("cat", vm_golden.BUILD_STAMP)


def build_stamp(vm: VmSession, guest_build: str) -> str:
    return vm.must("cat", guest_build.rstrip("/") + STAMP_IN_APP)


def stage_app(vm: VmSession, guest_build: str) -> None:
    """Put a build in /Applications with no kickstart: the installed app moves to a
    folder Spotlight does not index, so `open-spotlight` finds only /Applications."""
    back = f"{vm.guest_dir}/rollback.noindex/{time.strftime('%Y%m%d-%H%M%S')}"
    vm.must("mkdir", "-p", back)
    vm.must("mv", vm_tart.APP, f"{back}/")
    vm.must("ditto", "--noqtn", guest_build, vm_tart.APP, timeout=300)


def ensure_installed(vm: VmSession, allowed: tuple[str, ...]) -> str:
    """Make one of the named builds (`build1`, `build2`) the installed one. A check
    run alone installs the first by the upgrade route: stage, Finder open, then the
    identity route reads its stamp within 300 s. Returns the name installed."""
    paths = {}
    for name in allowed:
        paths[name] = getattr(vm, name, None)
        if not paths[name]:
            raise HarnessError(f"{name} is not set")
    have = installed_stamp(vm)
    serving = _serving(vm)
    stamps = {name: build_stamp(vm, path) for name, path in paths.items()}
    for name, stamp in stamps.items():
        # the disk AND the running daemon: a Finder open that did not restart the
        # daemon leaves the new stamp on disk and the old build serving (M10)
        if stamp and stamp == have == serving:
            vm.state["installed"] = name
            return name
    name = allowed[0]
    want = stamps[name]
    if not want:  # an empty stamp would read as served by a daemon with no answer
        raise HarnessError(f"{name} has no build stamp")
    no_probe_running(vm)  # a live probe would turn the open into a reopen
    stage_app(vm, paths[name])
    before = open_log_count(vm)
    Driver(vm).finder_open(vm_tart.APP)
    end = time.monotonic() + UPGRADE_WAIT_S
    while time.monotonic() < end:
        if _serving(vm) == want:
            # the install's own open line: a later open check must not read it, nor
            # reach this open's process while it still runs (a reopen)
            if wait_open_line(vm, before) is None:
                raise HarnessError(f"the open of {name} wrote no open log line")
            vm.state["installed"] = name
            return name
        time.sleep(5)
    raise HarnessError(f"{name} did not serve within {UPGRADE_WAIT_S} s")


def _serving(vm: VmSession) -> str:
    """The build stamp of the running daemon; "" when it has no answer (an old daemon
    with no /identity route, or a new one that is still starting)."""
    try:
        return str(identity(vm).get("build") or "")
    except HarnessError:
        return ""


class GuardedClient:
    """A client whose every tool call passes the Guard's `refusal` first."""

    def __init__(self, client: Client, owned: Owned) -> None:
        self._client = client
        self.owned = owned

    async def list_tools(self):
        return await self._client.list_tools()

    async def call_tool(self, tool: str, args: dict | None = None, **kw):
        args = args or {}
        rec = registry.TOOLS.get(tool)
        why = refusal(tool, args, rec.tier if rec else None, self.owned)
        if why:
            raise AssertionError(f"device guard refused {tool}: {why}")
        return await self._client.call_tool(tool, args, **kw)


SHIM_INIT_S = 60  # the bound of the installed shim's initialize (client side)


@contextlib.asynccontextmanager
async def installed_shim(vm: VmSession, owned: Owned):
    """An MCP client over the INSTALLED shim in the guest (`macos-apps-mcp shim` over
    ssh), not the repo's shim code (RESEARCH Q6). Never a help flag of a role (D-17)."""
    opts = [w for o in vm_tart.SSH_OPTIONS for w in ("-o", o)]
    shim = f"{vm.home}/.local/bin/macos-apps-mcp"
    transport = StdioTransport(command="ssh", args=[*opts, vm.dest, shim, "shim"])
    async with contextlib.AsyncExitStack() as stack:
        try:  # a shim that does not come up (an initialize timeout too) is no result
            client = await stack.enter_async_context(
                Client(transport, init_timeout=SHIM_INIT_S)
            )
        except Exception as exc:
            why = public_line(str(exc))[:120]
            raise HarnessError(f"the installed shim did not start: {why}") from None
        yield GuardedClient(client, owned)


def open_log_count(vm: VmSession) -> int:
    """The number of lines in the guest open log (0 when it does not exist)."""
    script = f'cat "$HOME/{OPEN_LOG}" 2>/dev/null | wc -l'
    return int(vm.must("sh", "-c", script, timeout=30) or 0)


def wait_open_line(vm: VmSession, before: int, bound: int = 90):
    """The last open log line once the log has more than `before` lines; None when
    no new line comes within the bound (the open did not reach the browser call)."""
    end = time.monotonic() + bound
    while time.monotonic() < end:
        if open_log_count(vm) > before:
            # the open's process ends right after its line: a next open at once
            # could reach that process and be a reopen
            time.sleep(3)
            return open_log_last(vm)
        time.sleep(1)
    return None


# One guest read per poll of an open: the daemon pid, an alert process of the app
# (`deploy._wait_notice` or `_alert`), and the build the identity route serves. The
# bracket keeps pgrep from matching the shell that runs this script.
_LOOK = (
    f'launchctl print "gui/$(id -u)/{vm_tart.BUNDLE_ID}" 2>/dev/null'
    " | /usr/bin/grep -E '^[[:space:]]*pid = ';"
    " pgrep -f 'display aler[t]' >/dev/null && echo alert;"
    f' /usr/bin/curl -s -m 2 --unix-socket "$HOME/{vm_tart.REMOTE_SOCKET}"'
    " http://localhost/identity; echo"
)


def look(vm: VmSession) -> tuple[int | None, bool, str] | None:
    """(daemon pid or None, an alert shows, the build served or ""); None when the
    read failed (ssh exits 255 with no output): that is no reading, never "no alert"."""
    done = vm.sh("sh", "-c", _LOOK, timeout=30)
    if done.returncode != 0:  # the script ends with `echo`: only ssh fails it
        return None
    out = done.stdout or ""
    pid = re.search(r"^\s*pid = (\d+)", out, re.M)
    build = re.search(r'"build"\s*:\s*"([^"]*)"', out)
    alert = re.search(r"^alert$", out, re.M) is not None
    return (int(pid[1]) if pid else None), alert, (build[1] if build else "")


@dataclass
class OpenWatch:
    """What the host saw from an open until the wanted build served (D-41)."""

    pids: list[int]  # distinct daemon pids, the old one first
    start_s: float | None = None  # seconds from the open to the wanted build
    alert_seen: bool = False
    alert_ended: bool = False
    sample_pid: int | None = None  # the pid that `sample` read (M12)
    late_polls: int = 0  # polls past 30 s before the answer that saw a new pid (M12)


def watch_open(
    vm: VmSession,
    want: str,
    t0: float,
    old_pid: int | None,
    label: str,
    sample_to: str | None = None,
) -> OpenWatch:
    """Poll every 0.5 s from the open (`t0`, monotonic) until `want` serves, at most
    UPGRADE_WAIT_S; then until the alert ends, at most 30 s more. A screenshot is
    taken at the first sight of the alert. With `sample_to` (a guest path), a start
    later than 30 s gets one `sample` of the new pid (D-43), in a host thread."""
    w = OpenWatch(pids=[old_pid] if old_pid else [])
    sampler: threading.Thread | None = None
    end = t0 + UPGRADE_WAIT_S
    while time.monotonic() < end:
        seen = look(vm)
        now = time.monotonic()
        if seen is None:
            time.sleep(0.5)
            continue
        pid, alert, build = seen
        new = pid is not None and pid != old_pid
        late = now - t0 > 30
        if w.start_s is None and late and new and build != want:
            w.late_polls += 1  # a poll where a sample of the new pid could begin
        if pid and pid not in w.pids:
            w.pids.append(pid)
        if alert and not w.alert_seen:
            w.alert_seen = True
            shot(vm, f"{label}-alert")
        elif w.alert_seen and not alert:
            w.alert_ended = True
        if w.start_s is None and build == want:
            w.start_s = round(now - t0, 1)
            end = min(end, now + 30)  # the alert ends right after the answer
        if sample_to and sampler is None and w.start_s is None and late and new:
            w.sample_pid = pid
            argv = ("sudo", "-n", "sample", str(pid), "10", "-file", sample_to)
            sampler = threading.Thread(target=_quiet, args=(vm, argv), daemon=True)
            sampler.start()
        if w.start_s is not None and (w.alert_ended or not w.alert_seen):
            break
        time.sleep(0.5)
    if sampler is not None:
        sampler.join(200)
    return w


def _quiet(vm: VmSession, argv: tuple[str, ...]) -> None:
    """A guest command whose result the caller reads from the file it writes."""
    with contextlib.suppress(HarnessError):
        vm.sh(*argv, timeout=180)  # symbols take long on a loaded host


WITHHELD_KEY = "screenshot withheld: page key in the URL"
WITHHELD_UNREAD = "screenshot withheld: the Safari URL was not readable"


def shot(vm: VmSession, label: str) -> str:
    """A screenshot under `screens/`, noted in `screens/index.txt`. A page key in the
    Safari URL withholds it: that is a note, not a failure of the open (D-54)."""
    (vm.evidence / "screens").mkdir(parents=True, exist_ok=True)
    got = screenshot(vm, f"screens/{label}")
    note = got.name if isinstance(got, Path) else got  # the reason it acted on
    with (vm.evidence / "screens/index.txt").open("a") as f:
        f.write(f"{label}: {note}\n")
    return note


def guest_now(vm: VmSession, fmt: str = "%Y-%m-%d %H:%M:%S") -> str:
    """The guest clock (local time): `log show --start` and `audit(since=)` read it."""
    return vm.must("date", f"+{fmt}", timeout=30)


def open_log_last(vm: VmSession) -> tuple[bool, str] | None:
    """The last line of the guest open log as (opened, page path); None when empty."""
    done = vm.sh("tail", "-n", "1", f"{vm.home}/{OPEN_LOG}", timeout=30)
    hit = re.fullmatch(r"\S+ dashboard (opened|not opened) (\S*)", done.stdout.strip())
    return (hit[1] == "opened", hit[2]) if hit else None


def _keyed(url: str | None) -> bool:
    """A page key may be in the URL: a query, or an unread URL (fail closed)."""
    return url is not None and vm_tart.has_query(url)


def screenshot(vm: VmSession, label: str) -> Path | str:
    """The host captures the clone's window (D-54). With a page key in the Safari URL
    (a query), wait up to 10 s for the redirect. The capture lands outside the
    evidence folder; the URL is read again after it, and a key before or after means
    the capture is deleted and the reason comes back (WITHHELD_KEY, or WITHHELD_UNREAD
    for a read that failed): no crop can be shown to cover the address bar. Only
    the URL of the FRONT Safari window is read (`safari_url`). The URL is never
    stored."""
    driver = Driver(vm)
    url = driver.safari_url()
    end = time.monotonic() + 10
    while _keyed(url) and time.monotonic() < end:
        time.sleep(1)
        url = driver.safari_url()
    tmp = Path(tempfile.mkdtemp(prefix="vm-shot-"))
    try:
        shot = tmp / "shot.png"
        vm_tart.screenshot(vm.name, shot)
        reads = (url, driver.safari_url())
        if any(map(_keyed, reads)):
            # `safari_url` reads an error as "": that is no key, only no reading
            seen = any(u and vm_tart.has_query(u) for u in reads)
            return WITHHELD_KEY if seen else WITHHELD_UNREAD
        vm.evidence.mkdir(parents=True, exist_ok=True)
        path = vm.evidence / f"{label}.png"
        shutil.move(shot, path)
        return path
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
