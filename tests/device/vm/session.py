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
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

from fastmcp import Client
from fastmcp.client.transports import StdioTransport

from scripts import vm_golden, vm_tart
from scripts.vm_tart import HarnessError, public_line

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
        return vm_tart.must(self.dest, *cmd, timeout=timeout)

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
        from tests.device.vm.driver import Driver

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
        if self.must("/usr/sbin/postconf", "-h", "relayhost"):
            raise HarnessError("postfix has a relayhost")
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
# shortcut: a fixed band for the menu bar and the Safari toolbar at the top of the
# window capture; measure the real band if a crop ever cuts page content.
TOOLBAR_PX = 320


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
    for name, path in paths.items():
        if build_stamp(vm, path) == have:
            vm.state["installed"] = name
            return name
    from tests.device.vm.driver import Driver
    from tests.device.vm.probe_run import no_probe_running

    name = allowed[0]
    want = build_stamp(vm, paths[name])
    no_probe_running(vm)  # a live probe would turn the open into a reopen
    stage_app(vm, paths[name])
    Driver(vm).finder_open(vm_tart.APP)
    end = time.monotonic() + UPGRADE_WAIT_S
    while time.monotonic() < end:
        try:
            if identity(vm).get("build") == want:
                vm.state["installed"] = name
                return name
        except HarnessError:
            pass  # the old daemon has no route, or the new one is starting
        time.sleep(5)
    raise HarnessError(f"{name} did not serve within {UPGRADE_WAIT_S} s")


@contextlib.asynccontextmanager
async def installed_shim(vm: VmSession):
    """An MCP client over the INSTALLED shim in the guest (`macos-apps-mcp shim` over
    ssh), not the repo's shim code (RESEARCH Q6). Never a help flag of a role (D-17)."""
    opts = [w for o in vm_tart.SSH_OPTIONS for w in ("-o", o)]
    shim = f"{vm.home}/.local/bin/macos-apps-mcp"
    transport = StdioTransport(command="ssh", args=[*opts, vm.dest, shim, "shim"])
    async with Client(transport) as client:
        yield client


def open_log_last(vm: VmSession) -> tuple[bool, str] | None:
    """The last line of the guest open log as (opened, page path); None when empty."""
    done = vm.sh("tail", "-n", "1", f"{vm.home}/{OPEN_LOG}", timeout=30)
    hit = re.fullmatch(r"\S+ dashboard (opened|not opened) (\S*)", done.stdout.strip())
    return (hit[1] == "opened", hit[2]) if hit else None


def screenshot(vm: VmSession, label: str) -> Path:
    """The host captures the clone's window (D-54). With a page key in the Safari URL
    (a query), wait up to 10 s for the redirect; still there, the top band with the
    toolbar is cropped away. The URL itself is never printed or stored."""
    from tests.device.vm.driver import Driver

    driver = Driver(vm)
    url = driver.safari_url()
    end = time.monotonic() + 10
    while url is not None and vm_tart.has_query(url) and time.monotonic() < end:
        time.sleep(1)
        url = driver.safari_url()
    vm.evidence.mkdir(parents=True, exist_ok=True)
    path = vm.evidence / f"{label}.png"
    vm_tart.screenshot(vm.name, path)
    if url is not None and vm_tart.has_query(url):
        size = vm_tart._run(["sips", "-g", "pixelHeight", "-g", "pixelWidth", path], 30)
        h = int(re.search(r"pixelHeight: (\d+)", size.stdout)[1])
        w = int(re.search(r"pixelWidth: (\d+)", size.stdout)[1])
        crop = [
            *("sips", "--cropToHeightWidth", str(h - TOOLBAR_PX), str(w)),
            *("--cropOffset", str(TOOLBAR_PX), "0", str(path)),
        ]
        if vm_tart._run(crop, 30).returncode != 0:
            path.unlink(missing_ok=True)  # never keep an uncropped page key
            raise HarnessError("the screenshot crop failed")
    return path
