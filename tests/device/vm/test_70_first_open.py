"""The first open and the open after a stopped first open (sheet step H (2) and (3) of
plan 05.12-09, D-50).

`uninstall-agent` unregisters the agent and removes the CLI link; the next open is a
first open: it registers the agent, runs the dialog pass and lands on `/health`. A
setup marker left by a stopped first open makes the next open run it once more.
"""

from __future__ import annotations

import contextlib
import time

import pytest

from scripts import vm_golden, vm_tart
from scripts.vm_tart import APP, HarnessError
from tests.device.vm.driver import Driver
from tests.device.vm.probe_run import no_probe_running
from tests.device.vm.session import (
    UPGRADE_WAIT_S,
    ensure_installed,
    guest_now,
    identity,
    open_log_count,
    wait_open_line,
)

pytestmark = [pytest.mark.device, pytest.mark.vm]

LINK = ".local/bin/macos-apps-mcp"  # deploy._CLI_LINK, under the home
WRAPPER = f"{APP}/Contents/Resources/bin/macos-apps-mcp"  # deploy._CLI_WRAPPER
MARKER = ".local/state/macos-apps-mcp/setup_pending"  # deploy._SETUP_PENDING_FILE


def _agent_listed(vm) -> bool:
    uid = vm.must("id", "-u")
    target = f"gui/{uid}/{vm_tart.BUNDLE_ID}"
    return vm.sh("launchctl", "print", target, timeout=30).returncode == 0


def _answers(vm) -> bool:
    with contextlib.suppress(HarnessError):
        return bool(identity(vm).get("build"))
    return False


def _open(vm) -> int:
    """The Finder open with no probe alive; returns the open log count before it."""
    before = open_log_count(vm)
    no_probe_running(vm)
    Driver(vm).finder_open(APP)
    return before


def test_open_first_registers_and_lands_on_health(vm):
    ensure_installed(vm, ("build1", "build2"))
    link = f"{vm.home}/{LINK}"
    try:
        vm.must(link, "uninstall-agent", timeout=120)
        end = time.monotonic() + 30
        while _agent_listed(vm):
            if time.monotonic() > end:
                raise HarnessError("uninstall-agent left the agent listed")
            time.sleep(1)
        since = guest_now(vm)
        before = _open(vm)
        end = time.monotonic() + UPGRADE_WAIT_S
        while not (_agent_listed(vm) and _answers(vm)):
            if time.monotonic() > end:
                break
            time.sleep(2)
        listed, answers = _agent_listed(vm), _answers(vm)
        line = wait_open_line(vm, before, bound=300)  # the dialog pass runs first
        target = vm.sh("readlink", link, timeout=30).stdout.strip()
        tcc = vm.sh(
            *("/usr/bin/log", "show", "--start", since, "--style", "compact"),
            *("--predicate", 'subsystem == "com.apple.TCC"'),
            timeout=170,
        ).stdout
        prompts = vm_golden.prompt_count(tcc or "")
        note = (
            "tcc: not readable" if prompts is None else f"tcc-prompt-lines: {prompts}"
        )
        (vm.evidence / "open-first-tcc.txt").write_text(note + "\n")

        assert listed, "the first open did not register the agent"
        assert answers, "the identity route did not answer after the first open"
        assert line is not None, "the open log has no new line"
        assert line == (True, "/health"), f"the open log reads {line}"
        assert target.startswith(APP + "/"), "the CLI link does not point into the app"
        assert prompts in (None, 0), f"the first open logged {prompts} prompting lines"
    finally:
        if not _agent_listed(vm):  # later checks need a daemon (T-05.13-25)
            have = vm.sh("test", "-e", link, timeout=30).returncode == 0
            vm.sh(link if have else WRAPPER, "install-agent", timeout=400)


def test_open_again_runs_the_first_open_once_more(vm):
    ensure_installed(vm, ("build1", "build2"))
    marker = f"{vm.home}/{MARKER}"
    vm.must("touch", marker)
    line = wait_open_line(vm, _open(vm), bound=300)  # the dialog pass runs again
    marker_gone = vm.sh("test", "-e", marker, timeout=30).returncode != 0
    assert line is not None, "the open log has no new line"
    assert line == (True, "/health"), f"the open with the marker logs {line}"
    assert marker_gone, "the open left the setup marker"
    line = wait_open_line(vm, _open(vm))
    assert line == (True, "/"), f"the next open logs {line}"
