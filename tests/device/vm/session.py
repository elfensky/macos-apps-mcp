"""The session of the VM checks (Phase 05.13): the environment contract, the session
start, and the helpers that the checks share.

A broken VM, grant or fixture raises `HarnessError` (D-06): a fixture or helper
raises it, so the test ERRORS and the record reads `harness: error`. A check uses
`assert`, so a real miss FAILS. Every guest command has a time bound (D-16).
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from scripts import vm_tart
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
