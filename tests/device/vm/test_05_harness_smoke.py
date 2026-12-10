"""The harness smoke (no key): the scaffold itself works in the clone. A failure here
maps to `harness: error`, never to a key line."""

from __future__ import annotations

import asyncio

import pytest

from scripts import vm_tart
from scripts.vm_tart import HarnessError
from tests.device.vm.driver import Driver
from tests.device.vm.probe_run import probe
from tests.device.vm.session import (
    build_stamp,
    ensure_installed,
    identity,
    screenshot,
)

pytestmark = [pytest.mark.device, pytest.mark.vm]


def test_harness_smoke(vm, guard):
    assert vm.manifest.get("driver") in ("ssh", "terminal")

    async def doctor():
        async with guard.connect():
            return await guard.call("doctor", request=False)

    try:
        is_error, data, _text, _secs = asyncio.run(asyncio.wait_for(doctor(), 60))
    except TimeoutError:
        raise HarnessError("doctor() through the Guard: no answer in 60 s") from None
    assert not is_error and vm_tart.doctor_ok(data), data

    assert probe(vm, "selftest")["selftest"].startswith("ok "), "probe selftest"

    front = Driver(vm).osascript(
        'tell application id "com.apple.systemevents" to get name of first '
        "application process whose frontmost is true"
    )
    assert front, "the driver read no System Events process"

    # D-60: the bundle reads a window through AX and posts keys to one pid
    ax = probe(vm, "ax-selftest")
    assert (ax.get("trusted"), ax.get("read")) == ("yes", "match"), "ax-selftest"
    assert probe(vm, "key-selftest").get("changed") == "yes", "key-selftest"

    # the upgrade route to build 1 (last: it restarts the daemon)
    assert ensure_installed(vm, ("build1",)) == "build1"
    assert identity(vm).get("build") == build_stamp(vm, vm.build1)

    # the host captures the clone's window; no page key may be in it (D-54)
    shot = screenshot(vm, "harness-smoke")
    assert shot is not None and shot.stat().st_size > 0, "screenshot"
