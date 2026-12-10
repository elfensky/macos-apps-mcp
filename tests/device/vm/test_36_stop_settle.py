"""M16 (D-47, FIX-33): Mail stopped between the paste and the settle. Sheet step F of
plan 05.12-09.

A hand compose window with a marker body (made by the driver, never saved), then up
to 3 tries of `stop-mail 6` with `mail_reply` within 2 s; each try stops Mail later
after the reply window appears (PM-80). A settle refusal with the hand window's hash
unchanged, the window seen and Mail stopped passes. EVERY changed hand window fails
and names the #610 residual (the owner's strict rule, 2026-12-10): a changed hash
after any outcome, in the control too, and a hand window that no longer holds
P0512HAND. 3 tries with no settle refusal read `not exercised`. The control (D-40):
the same call with no stop succeeds.
"""

from __future__ import annotations

import threading
import time

import pytest

from scripts.vm_tart import HarnessError
from tests.device.vm.driver import Driver, _as
from tests.device.vm.mail_helpers import (
    MAIL,
    RESIDUAL,
    call,
    discard_reply,
    drafts_rows,
    m16_try,
    must_call,
    note,
    original,
    outgoing_ids,
    wait_after_write,
    wrote,
)
from tests.device.vm.probe_run import probe
from tests.device.vm.session import ensure_installed, positive_control

pytestmark = [pytest.mark.device, pytest.mark.vm]

HAND = "VMTESTHAND"
HAND_BODY = "P0512HAND VMTESTHAND"  # the probe's hand-hash finds P0512HAND
# PM-80: the delay from the new reply window to the stop, one per try (D-47 keeps
# the 6 s stop and the 3 tries); a stop at 0 s lands before the paste
AFTER_S = (0.4, 0.9, 1.5)


def _hand_hash(vm, bound: float = 30) -> str | None:
    """The hand window's body hash; a Mail that just started lists the window late.
    None when no window holds P0512HAND within the bound (the hand changed)."""
    end = time.monotonic() + bound
    while True:
        out = probe(vm, "hand-hash")
        if out.get("found") == "1" and out.get("hash") not in (None, "none"):
            return out["hash"]
        if time.monotonic() > end:
            return None
        time.sleep(3)


def _mail_runs(vm) -> None:
    """After a stop: Mail runs again (not in state T). A failed read is a
    HarnessError (vm.must), never "runs"."""
    state = vm.must("ps", "-o", "state=", "-p", vm.must("pgrep", "-x", "Mail"))
    if state.startswith("T"):
        raise HarnessError("Mail is still stopped after stop-mail")


def _stop_and_reply(vm, guard, args: dict, n: int, after: float):
    """stop-mail 6 in a host thread, then mail_reply within 2 s."""
    box: dict = {}

    def stop():
        try:
            box["out"] = probe(vm, "stop-mail", "6", "--after", str(after), timeout=150)
        except Exception as exc:  # re-raised in the test thread
            box["exc"] = exc

    th = threading.Thread(target=stop)
    th.start()
    time.sleep(1.5)  # the probe takes its window baseline first
    is_error, _d, text, _s = call(
        guard, "mail_reply", reply_body=f"VMTEST-F-{n}", **args
    )
    wrote(vm)
    th.join(180)
    if th.is_alive():
        raise HarnessError("stop-mail did not end")
    if "exc" in box:
        raise box["exc"]
    _mail_runs(vm)
    return is_error, text, box["out"]


def _tries(vm, guard, orig: dict, args: dict, h0: str) -> str | None:
    """The verdict of up to 3 tries: "passed", a failure text, or None."""
    for n, after in enumerate(AFTER_S, 1):
        before = outgoing_ids(vm)
        try:
            is_error, text, out = _stop_and_reply(vm, guard, args, n, after)
        finally:
            discard_reply(vm, orig, before)  # a late stop: the call succeeded
        h = _hand_hash(vm)
        kind = text.strip()[:40] if is_error else "success"
        note(
            vm,
            "m16",
            f"try {n}: {kind}; window_seen={out.get('window_seen')} "
            f"after_ms={out.get('after_ms')} stopped_ms={out.get('stopped_ms')} "
            f"hand_found={h is not None} hand_changed={h != h0}",
        )
        verdict = m16_try(is_error, text, out, h != h0)
        if verdict:
            return verdict
    return None


def _close_hand(vm, guard, hand_id: str) -> None:
    """Close the hand window unsaved; delete a late autosave of it by its exact id,
    and read the delete back."""
    Driver(vm).osascript(
        f'tell application id "{MAIL}"\n'
        f"  if exists outgoing message id {hand_id} then close "
        f"(outgoing message id {hand_id}) saving no\nend tell"
    )
    wrote(vm)
    wait_after_write(vm)  # D-15: a late autosave lands within 120 s
    rows = drafts_rows(guard)
    gone = set()
    for row in guard.adopt_drafts([r for r in rows if HAND in str(r.get("subject"))]):
        must_call(guard, "delete_draft", 120, id=row["id"], dry_run=True)
        must_call(guard, "delete_draft", 120, id=row["id"], dry_run=False)
        wrote(vm)  # the next test's baseline waits for it
        gone.add(row["id"])
    if gone:
        wait_after_write(vm)  # D-15: the delete + 120 s
        left = [r for r in drafts_rows(guard) if r.get("id") in gone]
        if left:
            raise HarnessError("the hand draft is still in Drafts after its delete")


def test_m16_stop_between_paste_and_settle_leaves_the_hand_window(vm, guard):
    ensure_installed(vm, ("build1",))
    orig = original(vm, guard, "test")
    args = {"message_id": orig["id"], "mailbox": orig["mailbox"]}
    driver = Driver(vm)
    subject = f"{guard.marker} {HAND}"
    hand_id = driver.osascript(
        f'tell application id "{MAIL}"\n'
        "  set m to make new outgoing message with properties "
        f"{{visible:true, subject:{_as(subject)}, content:{_as(HAND_BODY)}}}\n"
        "  return id of m\nend tell"
    )
    wrote(vm)
    try:
        h0 = _hand_hash(vm)
        if h0 is None:
            raise HarnessError("the hand window did not read through Accessibility")
        seen: dict = {}

        def control():
            before = outgoing_ids(vm)
            try:
                is_error, _d, text, _s = call(
                    guard, "mail_reply", reply_body="VMTEST-F-0", **args
                )
                wrote(vm)
            finally:
                discard_reply(vm, orig, before)
            assert not is_error, f"mail_reply refused: {text[:120]}"
            seen["changed"] = _hand_hash(vm) != h0

        positive_control("no stop: the reply succeeds", control)
        note(vm, "m16", f"control: success; hand_changed={seen['changed']}")
        if seen["changed"]:  # the strict rule: a change with no stop fails too
            verdict = f"the hand window changed in the control {RESIDUAL}"
        else:
            verdict = _tries(vm, guard, orig, args, h0)
    finally:
        _close_hand(vm, guard, hand_id)
    if verdict is None:
        pytest.skip(
            "not exercised: no try stopped Mail between the paste and the settle"
        )
    assert verdict == "passed", verdict
