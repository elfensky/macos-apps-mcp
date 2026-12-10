"""M13 (D-44, FIX-30): with Mail quit and its Quick Look extension running, the Mail
tools reach Mail by its bundle id. Sheet step C of plan 05.12-09.

The control (D-40): with Mail open, `drafts()` answers. Then Mail quits; `drafts()`
answers or refuses with a text that names Mail; a scratch draft to the own test
address is created and deleted by its exact id (dry run first); the TCC log holds 0
prompting lines. Both `drafts()` reads come before any write of the run's Mail tests
(D-15). Last, `doctor(request=True)` reads the six automation surfaces `ok`, and one
read each of Safari, Music and Contacts is recorded.
"""

from __future__ import annotations

import re

import pytest

from macos_apps_mcp.doctor import _AUTOMATION_APPS
from scripts import vm_golden, vm_tart
from scripts.vm_tart import HarnessError, public_line
from tests.device.vm.driver import Driver, _as
from tests.device.vm.mail_helpers import (
    MAIL,
    call,
    guest_time,
    mail_running,
    must_call,
    open_mail,
    quit_mail,
    tcc_prompts,
    wait_after_write,
    wrote,
)
from tests.device.vm.session import ensure_installed, positive_control

pytestmark = [pytest.mark.device, pytest.mark.vm]

SCRATCH = "VMTEST-SCRATCH"
MAIL_APP = "/System/Applications/Mail.app/"
QL_FILE = "acceptance/fixtures/test-original.eml"  # under the guest home


def _ext_procs(vm) -> int:
    """Processes from inside Mail's bundle that are not Mail itself."""
    out = vm.sh("/bin/ps", "-axww", "-o", "comm=", timeout=30).stdout or ""
    paths = [ln.strip() for ln in out.splitlines()]
    main = MAIL_APP + "Contents/MacOS/"
    return sum(1 for p in paths if p.startswith(MAIL_APP) and not p.startswith(main))


def _kind(text: str) -> str:
    """The error kind of a tool error: an exception-like word, never the text."""
    hit = re.search(r"\b([A-Z][A-Za-z]*(?:Error|Denied|Timeout|Refused))\b", text)
    if hit:
        return hit[1]
    hit = re.search(
        r"\b([a-z]+_[a-z_]+)\b", text
    )  # a fixed code such as app_not_running
    return hit[1] if hit else "unknown"


def _scratch_rows(guard) -> list[dict]:
    rows = must_call(guard, "drafts", 120).get("results") or []
    return [r for r in rows if SCRATCH in str(r.get("subject") or "")]


def test_m13_mail_closed_tools_answer_by_bundle_id(vm, guard):
    ensure_installed(vm, ("build1",))
    driver = Driver(vm)
    lines: list[str] = []

    # the control (D-40): Mail open, drafts() answers
    open_mail(vm)
    positive_control("Mail open: drafts() answers", lambda: must_call(guard, "drafts"))

    quit_mail(vm)
    if _ext_procs(vm) == 0:  # A17: a Quick Look preview starts Mail's extension
        vm.sh(
            "sh",
            "-c",
            f'qlmanage -p "$HOME/{QL_FILE}" >/dev/null 2>&1 </dev/null & sleep 5',
            timeout=60,
        )
    try:
        if _ext_procs(vm) == 0:
            pytest.skip("not exercised: no Mail extension process ran")
        if mail_running(vm):
            raise HarnessError("Mail started during the Quick Look preview")
        since = guest_time(vm)

        # the read with Mail closed
        is_error, _data, text, secs = call(guard, "drafts", 120)
        lines.append(f"drafts: {'error ' + _kind(text) if is_error else 'ok'} {secs}s")
        assert not is_error or "Mail" in text, (
            f"drafts() with Mail closed refused without naming Mail: {_kind(text)}"
        )
    finally:
        vm.sh("pkill", "-x", "qlmanage", timeout=30)

    # one scratch draft to the own address, deleted by its exact id
    subject = f"{guard.marker} {SCRATCH}"
    address = vm_golden.TEST_ADDRESS
    is_error, _d, text, _s = call(
        guard,
        "create_draft",
        120,
        to=address,
        subject=subject,
        body="VMTEST",
        from_address=address,
    )
    wrote(vm)
    assert not is_error, f"create_draft failed: {_kind(text)}"
    # the window holds no Message-ID until it is saved (facts section 3), and
    # `close ... saving yes` saves nothing: save it, then close it
    driver.osascript(
        f'tell application id "{MAIL}"\n'
        f"  set ms to every outgoing message whose subject is {_as(subject)}\n"
        "  repeat with m in ms\n    save m\n  end repeat\n  delay 3\n"
        f"  close (every outgoing message whose subject is {_as(subject)}) saving no\n"
        "end tell"
    )
    wrote(vm)
    wait_after_write(vm)  # D-15
    mine = guard.adopt_drafts(_scratch_rows(guard))
    assert mine, "the scratch draft did not reach Drafts"
    ids = {r["id"] for r in mine}
    for mid in sorted(ids):
        is_error, _d, text, _s = call(guard, "delete_draft", 120, id=mid, dry_run=True)
        assert not is_error, f"delete_draft dry run failed: {_kind(text)}"
        is_error, _d, text, _s = call(guard, "delete_draft", 120, id=mid, dry_run=False)
        wrote(vm)
        assert not is_error, f"delete_draft failed: {_kind(text)}"
    wait_after_write(vm)  # D-15: the delete's return + 120 s
    rows = must_call(guard, "drafts", 120).get("results") or []
    left = [r for r in rows if r.get("id") in ids or SCRATCH in str(r.get("subject"))]
    lines.append(f"scratch: created={len(ids)} left={len(left)}")
    assert not left, "the scratch draft is still in Drafts at the delete + 120 s"

    # sheet step C: doctor(request=True), bound 60 s (D-16), through vm_tart.call: the
    # Guard refuses it on every Mac; in a clone with every grant it is the read itself
    try:
        is_error, report, _t = vm_tart.call(vm.dest, "doctor", {"request": True}, 60)
    except HarnessError as exc:
        if "did not answer" in str(exc):
            pytest.fail("doctor(request=True) did not return within 60 s")
        raise
    assert not is_error and isinstance(report, dict), "doctor(request=True) failed"
    rows = {
        s.get("surface"): s.get("status")
        for s in report.get("surfaces") or []
        if s.get("kind") == "automation"
    }
    for app in _AUTOMATION_APPS:
        lines.append(f"automation {app.lower()}: {rows.get(app.lower())}")
    bad = [a for a in _AUTOMATION_APPS if rows.get(a.lower()) != "ok"]

    reads = []  # sheet step C: one line per read tool, `ok` or the error kind
    for tool, args in (
        ("safari_tabs", {}),
        ("music_search", {"query": "a"}),
        ("contacts", {"name": "VMTEST"}),
    ):
        is_error, _d, text, _s = call(guard, tool, 120, **args)
        reads.append(f"{tool}: {'error ' + _kind(text) if is_error else 'ok'}")

    tcc = tcc_prompts(vm, since)
    lines.append(f"tcc: {'not readable' if tcc is None else tcc}")
    vm.evidence.mkdir(parents=True, exist_ok=True)
    for name, rows_out in (("m13-reads.txt", reads), ("m13-record.txt", lines)):
        text = "\n".join(public_line(ln) for ln in rows_out) + "\n"
        (vm.evidence / name).write_text(text)

    assert not bad, f"doctor(request=True): automation not ok for {', '.join(bad)}"
    assert not tcc, f"the TCC log holds {tcc} prompting lines since Mail quit"
