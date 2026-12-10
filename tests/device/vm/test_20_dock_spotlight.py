"""The Dock and Spotlight opens (sheet step B (5) and (6) of plan 05.12-09, D-49).

The driver, not the probe, sends the Dock click and the Spotlight keys (D-49 as
amended): a live probe of the app would turn the open under test into a reopen. With
the installed build serving, an open restarts nothing: no alert, the same daemon pid,
and a new open log line `dashboard opened /`.
"""

from __future__ import annotations

import time

import pytest

from scripts.vm_tart import APP, HarnessError
from tests.device.vm.driver import Driver
from tests.device.vm.probe_run import no_probe_running
from tests.device.vm.session import (
    daemon_pid,
    ensure_installed,
    look,
    open_log_count,
    shot,
    wait_open_line,
)

pytestmark = [pytest.mark.device, pytest.mark.vm]

APP_NAME = "macos-apps-mcp"  # the Dock tile and the Spotlight query
NO_ALERT_S = 20
FRESH_S = 5  # "no alert" needs a reading in the last FRESH_S of the window
INDEX_WAIT_S = 60


def alert_after_open(vm) -> bool:
    """An alert within NO_ALERT_S of the open. A failed look is no reading. "No
    alert" needs a reading in the last FRESH_S of the window: an early reading and
    then only failed looks prove nothing about the rest (HarnessError)."""
    last_read = None
    end = time.monotonic() + NO_ALERT_S
    while time.monotonic() < end:
        seen = look(vm)  # None: a failed read
        if seen is not None:
            if seen[1]:
                return True
            last_read = time.monotonic()
        time.sleep(0.5)
    if last_read is None or last_read < end - FRESH_S:
        raise HarnessError(
            f"no reading of the guest in the last {FRESH_S} s of the {NO_ALERT_S} s "
            "after the open"
        )
    return False


def _open_restarts_nothing(vm, open_it, label: str) -> None:
    ensure_installed(vm, ("build1",))
    pid = daemon_pid(vm)
    if pid is None:
        raise HarnessError("the daemon runs no process before the open")
    before = open_log_count(vm)
    no_probe_running(vm)
    open_it()
    alert = alert_after_open(vm)
    line = wait_open_line(vm, before)
    shot(vm, label)
    assert not alert, f"the {label} open showed an alert"
    assert daemon_pid(vm) == pid, f"the {label} open changed the daemon pid"
    assert line is not None, "the open log has no new line"
    assert line == (True, "/"), f"the open log reads {line}"


def test_open_dock_restarts_nothing(vm):
    driver = Driver(vm)

    def open_it():
        driver.dock_add(APP)
        end = time.monotonic() + 20  # the Dock starts again after `killall`
        while True:
            try:
                return driver.dock_click(APP_NAME)
            except HarnessError:
                if time.monotonic() > end:
                    raise
                time.sleep(1)

    _open_restarts_nothing(vm, open_it, "dock")


def test_open_spotlight_restarts_nothing(vm):
    vm.sh("mdimport", APP, timeout=60)
    end = time.monotonic() + INDEX_WAIT_S
    query = "kMDItemFSName == 'macos-apps-mcp.app'"
    while (
        "/Applications/"
        not in vm.sh("mdfind", "-onlyin", "/Applications", query, timeout=30).stdout
    ):
        if time.monotonic() > end:
            pytest.skip("not available: no Spotlight index for the app")
        time.sleep(2)
    driver = Driver(vm)
    _open_restarts_nothing(vm, lambda: driver.spotlight_open(APP_NAME), "spotlight")
