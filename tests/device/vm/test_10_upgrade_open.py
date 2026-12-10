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
from scripts.vm_tart import APP, HarnessError
from tests.device.vm.driver import Driver
from tests.device.vm.probe_run import no_probe_running
from tests.device.vm.session import (
    build_stamp,
    daemon_pid,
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


def test_m10_upgrade_open_restarts_the_daemon_once(vm):
    old = vm.manifest.get("old_build") or ""
    have = (vm.sh("cat", vm_golden.BUILD_STAMP, timeout=30).stdout or "").strip()
    if not old or have != old:
        raise HarnessError("the installed app is not the image's old build")
    if not vm.build1:
        raise HarnessError("build1 is not set")
    want = build_stamp(vm, vm.build1)
    old_pid = daemon_pid(vm)
    no_probe_running(vm)  # a live probe would turn the open into a reopen
    stage_app(vm, vm.build1)  # no daemon restart command: the open must do it
    before = open_log_count(vm)
    sample = f"{vm.guest_dir}/m12-sample.txt"
    t0 = time.monotonic()
    Driver(vm).finder_open(APP)
    w = watch_open(vm, want, t0, old_pid, "m10", sample_to=sample)
    line = wait_open_line(vm, before) if w.start_s is not None else None
    vm.state["open_finder"] = {"line": line, "dashboard": shot(vm, "m10-dashboard")}
    vm.state["m12"] = {"start_s": w.start_s, "sampled": w.sample_pid is not None}
    (vm.evidence / "m12-start.txt").write_text(
        f"start_s: {w.start_s}\nsampled: {w.sample_pid is not None}\n"
    )
    if w.start_s is not None and w.start_s > SLOW_START_S:
        # D-43: the policy lines of the start, after the answer
        policy = vm.sh(
            *("/usr/bin/log", "show", "--last", "5m", "--style", "compact"),
            *("--predicate", 'process == "syspolicyd" OR process == "amfid"'),
            timeout=170,
        ).stdout
        (vm.evidence / "m12-policy.txt").write_text(policy or "")
        text = vm.sh("cat", sample, timeout=60).stdout if w.sample_pid else ""
        (vm.evidence / "m12-sample.txt").write_text(text or "")

    assert w.start_s is not None, f"build 1 did not serve within 300 s: pids {w.pids}"
    assert old_pid is not None and len(w.pids) == 2, (
        f"the daemon pid did not change exactly once: {len(w.pids)} pids seen"
    )
    assert w.alert_seen, "the upgrade open showed no alert"
    assert w.alert_ended, "the alert of the upgrade open did not end"


def test_open_finder_opens_the_dashboard(vm):
    state = vm.state.get("open_finder")
    if state is None:
        pytest.skip("not exercised: the m10 test did not run")
    assert state["line"] is not None, "the open log has no new line"
    assert state["line"] == (True, "/"), f"the open log reads {state['line']}"
    shots = vm.evidence / "screens"
    assert state["dashboard"].startswith("screenshot withheld") or (
        (shots / state["dashboard"]).stat().st_size > 0
    ), "no dashboard screenshot"


def test_m12_start_delay_evidence(vm):
    state = vm.state.get("m12")
    if state is None or state["start_s"] is None:
        pytest.skip("not exercised: the m10 test did not read a start")
    if state["start_s"] <= SLOW_START_S:  # the bound is LATER than 30 s
        pytest.skip(f"not available: the start took {state['start_s']:g} s")
    sample = vm.evidence / "m12-sample.txt"
    policy = vm.evidence / "m12-policy.txt"
    assert sample.is_file() and sample.stat().st_size > 0, "the sample file is empty"
    assert policy.is_file() and policy.stat().st_size > 0, "the policy file is empty"
    word = m12_word(sample.read_text(), policy.read_text())
    (vm.evidence / "m12-word.txt").write_text(word + "\n")
    assert word in ("yes", "no", "unclear")
