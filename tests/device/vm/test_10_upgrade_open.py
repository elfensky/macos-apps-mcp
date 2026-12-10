"""The upgrade open from Finder (sheet step B of plan 05.12-09): M10, open-finder, M12.

One open feeds the three keys (D-41, D-43): the M10 test puts build 1 in place over the
running old daemon with no restart command, opens the app through the driver's Finder
`open`, and keeps its reads in `vm.state`; `open-finder` and `m12` read them.
"""

from __future__ import annotations

import re
import time

import pytest

from scripts import vm_golden
from scripts.vm_tart import APP, HarnessError, Interrupted
from tests.device.vm.driver import Driver
from tests.device.vm.probe_run import no_probe_running
from tests.device.vm.session import (
    WITHHELD_KEY,
    build_stamp,
    daemon_pid,
    daemon_runs,
    guest_now,
    open_log_count,
    shot,
    stage_app,
    wait_open_line,
    watch_open,
)

pytestmark = [pytest.mark.device, pytest.mark.vm]

SLOW_START_S = 30  # D-43: evidence only for a start LATER than this
# Frames of running Python code. The bundled 3.14 uses the tail-call interpreter: its
# samples show `_TAIL_CALL_*` and `_PyEval_Vector`, never `_PyEval_EvalFrameDefault`
# (seen in a clone, 2026-12-10).
EVAL_FRAMES = {"_PyEval_EvalFrameDefault", "_PyEval_Vector", "PyEval_EvalCode"}


def m12_word(sample_text: str, policy_text: str) -> str:
    """The sheet's one word for "the delay is before the Python code starts" (D-43).

    `no`: the sample shows Python code running (an eval frame). `yes`: the sample
    holds frames, none of them Python, and the policy log has a `syspolicyd` or
    `amfid` line. `unclear`: every other case, an empty sample included."""
    frames = re.findall(r"(\S+)\s+\(in ", sample_text)
    if any(f in EVAL_FRAMES or f.startswith("_TAIL_CALL_") for f in frames):
        return "no"
    python = any(f.startswith(("Py", "_Py")) for f in frames)
    policy = re.search(r"syspolicyd|amfid", policy_text) is not None
    return "yes" if frames and not python and policy else "unclear"


def m12_skip(start_s: float, sampled: bool, late_polls: int) -> str | None:
    """Why M12 has no evidence to read, or None. The bound is LATER than 30 s. A slow
    start with no poll where a sample could begin (`late_polls` 0: no poll past 30 s
    saw the new daemon pid before the answer) is a gap of the read, not a failure of
    the app; it reads like a fast start (one text, the one RELEASING allows). A late
    start with such a poll and no sample is a HarnessError: the sample did not begin."""
    if start_s <= SLOW_START_S or (not sampled and late_polls == 0):
        return f"not available: the start took {start_s:g} s"
    if sampled:
        return None
    raise HarnessError(
        f"the start took {start_s:g} s and {late_polls} polls past 30 s began no sample"
    )


def m12_read(vm, label: str, *cmd: str, timeout: int) -> tuple[str | None, str | None]:
    """(stdout, None) or (None, why not) of a guest read that only M12 needs. M10
    does not depend on it, so a failed or slow read is no error here (an interrupt
    still ends the run); M12 turns the reason into its harness error."""
    try:
        done = vm.sh(*cmd, timeout=timeout)
    except Interrupted:
        raise
    except HarnessError as exc:  # the bound expired, or ssh failed
        return None, f"{label}: {exc}"
    if done.returncode != 0:
        return None, f"{label} exited {done.returncode}"
    return done.stdout or "", None


def policy_lines(vm, since: str) -> tuple[str | None, str | None]:
    """The syspolicyd and amfid lines since the open (D-43), through `m12_read`."""
    return m12_read(
        vm,
        "log show",
        *("/usr/bin/log", "show", "--start", since, "--style", "compact"),
        *("--predicate", 'process == "syspolicyd" OR process == "amfid"'),
        timeout=170,
    )


def test_m10_upgrade_open_restarts_the_daemon_once(vm):
    old = vm.manifest.get("old_build") or ""
    have = (vm.sh("cat", vm_golden.BUILD_STAMP, timeout=30).stdout or "").strip()
    if not old or have != old:
        raise HarnessError("the installed app is not the image's old build")
    if not vm.build1:
        raise HarnessError("build1 is not set")
    want = build_stamp(vm, vm.build1)
    old_pid = daemon_pid(vm)
    if old_pid is None:
        raise HarnessError("the daemon runs no process before the open")
    runs = daemon_runs(vm)
    no_probe_running(vm)  # a live probe would turn the open into a reopen
    stage_app(vm, vm.build1)  # no daemon restart command: the open must do it
    before = open_log_count(vm)
    sample = f"{vm.guest_dir}/m12-sample.txt"
    since = guest_now(vm)
    t0 = time.monotonic()
    Driver(vm).finder_open(APP)
    w = watch_open(vm, want, t0, old_pid, "m10", sample_to=sample)
    line = wait_open_line(vm, before) if w.start_s is not None else None
    restarts = daemon_runs(vm) - runs  # counted by launchd, not sampled
    vm.state["open_finder"] = {"line": line, "dashboard": shot(vm, "m10-dashboard")}
    sampled = w.sample_pid is not None
    m12 = {"start_s": w.start_s, "sampled": sampled, "late_polls": w.late_polls}
    vm.state["m12"] = m12
    (vm.evidence / "m12-start.txt").write_text(
        f"start_s: {w.start_s}\nsampled: {sampled}\nlate_polls: {w.late_polls}\n"
    )
    if w.start_s is not None and w.start_s > SLOW_START_S:
        # D-43: the policy lines of the start, after the answer
        policy, why = policy_lines(vm, since)
        if policy is not None:
            (vm.evidence / "m12-policy.txt").write_text(policy)
        text = ""
        if w.sample_pid:
            text, why_sample = m12_read(
                vm, "cat of the sample", "cat", sample, timeout=60
            )
            why = why or why_sample
        if why:  # M12 reads it; M10 does not depend on it
            m12["read_error"] = why
        (vm.evidence / "m12-sample.txt").write_text(text or "")

    assert w.start_s is not None, f"build 1 did not serve within 300 s: pids {w.pids}"
    assert restarts == 1, f"the daemon started {restarts} times, not once"
    assert len(w.pids) == 2, f"{len(w.pids)} daemon pids seen, not 2"
    assert w.alert_seen, "the upgrade open showed no alert"
    assert w.alert_ended, "the alert of the upgrade open did not end"


def test_open_finder_opens_the_dashboard(vm):
    state = vm.state.get("open_finder")
    if state is None:
        pytest.skip("not exercised: the m10 test did not run")
    assert state["line"] is not None, "the open log has no new line"
    assert state["line"] == (True, "/"), f"the open log reads {state['line']}"
    note = state["dashboard"]
    if note != WITHHELD_KEY:  # D-41: a page key withholds it; nothing else may
        assert note.endswith(".png"), f"no dashboard screenshot: {note}"
        assert (vm.evidence / "screens" / note).stat().st_size > 0, "empty screenshot"


def test_m12_start_delay_evidence(vm):
    state = vm.state.get("m12")
    if state is None or state["start_s"] is None:
        pytest.skip("not exercised: the m10 test did not read a start")
    why = m12_skip(state["start_s"], state["sampled"], state["late_polls"])
    if why:
        pytest.skip(why)
    if state.get("read_error"):
        raise HarnessError(state["read_error"])  # never an `unclear` from no read
    sample = vm.evidence / "m12-sample.txt"
    if not sample.is_file() or sample.stat().st_size == 0:
        raise HarnessError("sample ran and wrote nothing")  # a tool fault, not the app
    policy = vm.evidence / "m12-policy.txt"  # no policy line is a fact, not a fault
    word = m12_word(sample.read_text(), policy.read_text() if policy.is_file() else "")
    (vm.evidence / "m12-word.txt").write_text(word + "\n")
