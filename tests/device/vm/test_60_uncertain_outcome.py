"""M11: the uncertain outcome through the INSTALLED shim (sheet step H (1) of plan
05.12-09, D-42, D-40).

A slow call is in flight through the installed shim when an open of build 2 restarts
the daemon of build 1. The shim must answer with the uncertain-outcome error, and
nothing may replay the call. The loop goes through the installed shim, which is the
object under test; only `mail_index_bodies` runs in that session. The bound of a call
is on the client side: the shim-to-daemon hop keeps no deadline (AGENTS.md, #170).
"""

from __future__ import annotations

import asyncio
import time

import pytest

from scripts.vm_tart import APP, HarnessError, public_line
from tests.device.vm.driver import Driver
from tests.device.vm.probe_run import no_probe_running
from tests.device.vm.session import (
    UPGRADE_WAIT_S,
    build_stamp,
    daemon_pid,
    ensure_installed,
    guest_now,
    installed_shim,
    open_log_count,
    stage_app,
    wait_open_line,
    watch_open,
)

pytestmark = [pytest.mark.device, pytest.mark.vm]

TOOL = "mail_index_bodies"
ARGS = {"rebuild": True}
CALL_BOUND_S = 600  # client side only
ENDED = "daemon connection ended without a result"
RISK = "MAY HAVE COMPLETED"


def m11_reading(error: str, returned: list[tuple[float, float]], t0: float):
    """What the first error of the loop shows. `returned`: (seconds, end time) of each
    call that returned; `t0`: the time of the open (both monotonic).

    None: the uncertain-outcome text, M11 goes on to its reads. A skip reason: the
    error is a plain refusal and a call returned after the open, so the daemon
    finished that call in its graceful stop on SIGTERM; launchd sends SIGKILL only
    after the exit timeout (5 s in the clone), and a call that ends within it has a
    definite result, not the uncertain one. A HarnessError: anything else, as a
    refusal with no call ending after the open is the restart between two calls."""
    if ENDED in error and RISK in error:
        return None
    if returned and returned[-1][1] > t0:
        ran = returned[-1][0]
        return (
            "not exercised: the daemon finished the call before it stopped "
            f"(graceful stop, {ran:.0f} s)"
        )
    raise HarnessError("the restart landed between two calls")


def _text(result) -> str:
    return " ".join(getattr(b, "text", "") or "" for b in result.content or [])


async def _until_error(client, runs: list[tuple[float, float]]) -> tuple[str, float]:
    """Call again at once while each call returns; stop at the FIRST error and never
    call again (no replay). Returns the error text and how long that call ran; `runs`
    gets (seconds, end time) of each call that returned."""
    while True:
        t = time.monotonic()
        try:
            r = await client.call_tool(
                TOOL, ARGS, raise_on_error=False, timeout=CALL_BOUND_S
            )
        except Exception as exc:  # the session itself ended: also a first error
            return str(exc) or type(exc).__name__, time.monotonic() - t
        if r.is_error:
            return _text(r), time.monotonic() - t
        runs.append((time.monotonic() - t, time.monotonic()))


def test_m11_uncertain_outcome_names_the_risk_and_replays_nothing(vm, guard):
    ensure_installed(vm, ("build1",))
    if not vm.build2:
        raise HarnessError("build2 is not set")
    want = build_stamp(vm, vm.build2)

    async def run():
        async with installed_shim(vm, guard.owned) as client:
            await client.list_tools()
            t = time.monotonic()
            try:  # D-40: the control, with no restart, returns a result
                r = await client.call_tool(
                    TOOL, ARGS, raise_on_error=False, timeout=CALL_BOUND_S
                )
            except Exception as exc:
                why = type(exc).__name__
                raise HarnessError(f"positive control failed: {TOOL}: {why}") from None
            if r.is_error:
                raise HarnessError(f"positive control failed: {TOOL} returned an error")
            runs.append((time.monotonic() - t, time.monotonic()))  # the control
            await asyncio.to_thread(stage_build2)
            loop = asyncio.create_task(_until_error(client, runs))
            await asyncio.sleep(1)
            if loop.done():
                raise HarnessError(f"the {TOOL} loop ended before the open")
            opened = await asyncio.to_thread(open_build2)
            try:  # no error within 300 s of the open: nothing was interrupted
                left = max(1.0, opened["t0"] + UPGRADE_WAIT_S - time.monotonic())
                error = await asyncio.wait_for(loop, left)
                error = (*error, time.monotonic() - opened["t0"])
            except TimeoutError:
                error = None
            return opened, error

    def stage_build2():
        stage_app(vm, vm.build2)  # no daemon restart command: the open must do it

    def open_build2() -> dict:
        old_pid = daemon_pid(vm)
        before = open_log_count(vm)
        since = guest_now(vm, "%Y-%m-%dT%H:%M:%S")  # audit time stamps are local
        no_probe_running(vm)
        t0 = time.monotonic()
        Driver(vm).finder_open(APP)
        w = watch_open(vm, want, t0, old_pid, "m11")
        return {"t0": t0, "w": w, "before": before, "since": since}

    runs: list[tuple[float, float]] = []
    opened, error = asyncio.run(run())
    w = opened["w"]
    line = wait_open_line(vm, opened["before"]) if w.start_s is not None else None

    assert error is not None, "the open did not interrupt the call in flight"
    error, ran, after = error
    head = public_line((error.strip().splitlines() or ["(empty)"])[-1])[:200]
    calls = " ".join(f"{s:.1f}" for s, _ in runs)
    last_end = f"{runs[-1][1] - opened['t0']:.1f}" if runs else "none"
    (vm.evidence / "m11-error.txt").write_text(
        f"error: {head}\nran_s: {ran:.1f}\nafter_open_s: {after:.1f}\n"
        f"returned_calls_s: {calls}\nlast_return_after_open_s: {last_end}\n"
    )
    why = m11_reading(error, runs, opened["t0"])
    if why:
        pytest.skip(why)
    assert w.start_s is not None, "build 2 did not serve within 300 s"
    assert w.alert_seen and w.alert_ended, (
        "the open that restarted the daemon showed no alert"
    )
    assert line is not None, "the open log has no new line"
    assert line == (True, "/"), f"the open log reads {line}"
    entries = guard.run("audit", since=opened["since"])[1] or []
    replays = [e for e in entries if isinstance(e, dict) and e.get("tool") == TOOL]
    assert not replays, f"the audit log holds {len(replays)} {TOOL} entries"
