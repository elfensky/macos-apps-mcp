"""M16 (D-47, FIX-33): Mail stopped between the paste and the settle. Sheet step F of
plan 05.12-09.

A hand compose window with a marker body (made by the driver, never saved), then up
to 3 tries of `stop-mail 6` with `mail_reply` within 2 s. A settle refusal with the
hand window's hash unchanged passes. A changed hash fails, and the text names the #610
residual (the owner's strict rule, 2026-12-10). 3 tries with no settle refusal read
`not exercised`. The control (D-40): the same call with no stop succeeds.
"""

from __future__ import annotations

import threading
import time

import pytest

from scripts.vm_tart import HarnessError
from tests.device.vm.driver import Driver, _as
from tests.device.vm.mail_helpers import (
    MAIL,
    call,
    discard_reply,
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
SETTLE = "did not appear in the reply within"
RESIDUAL = (
    "the hand window changed after a stop between the paste and the settle "
    "(the #610 residual)"
)


def _hand_hash(vm, bound: float = 30) -> str:
    """The hand window's body hash; a Mail that just started lists the window late."""
    end = time.monotonic() + bound
    while True:
        out = probe(vm, "hand-hash")
        if out.get("found") == "1" and out.get("hash") not in (None, "none"):
            return out["hash"]
        if time.monotonic() > end:
            raise HarnessError("the hand window did not read through Accessibility")
        time.sleep(3)


def _mail_runs(vm) -> None:
    """After a stop: Mail runs again (not in state T)."""
    done = vm.sh("ps", "-o", "state=", "-p", vm.must("pgrep", "-x", "Mail"))
    if done.stdout.strip().startswith("T"):
        raise HarnessError("Mail is still stopped after stop-mail")


def _stop_and_reply(vm, guard, args: dict, n: int):
    """stop-mail 6 in a host thread, then mail_reply within 2 s."""
    box: dict = {}

    def stop():
        try:
            box["out"] = probe(vm, "stop-mail", "6", timeout=150)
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
    for n in range(1, 4):
        before = outgoing_ids(vm)
        is_error, text, out = _stop_and_reply(vm, guard, args, n)
        discard_reply(vm, orig, before)  # a late stop: the call succeeded
        changed = _hand_hash(vm) != h0
        kind = text.strip()[:40] if is_error else "success"
        note(
            vm,
            "m16",
            f"try {n}: {kind}; window_seen={out.get('window_seen')} "
            f"stopped_ms={out.get('stopped_ms')} hand_changed={changed}",
        )
        if is_error and SETTLE in text:
            return RESIDUAL if changed else "passed"
        if changed:
            kind = "a refusal" if is_error else "a reply"
            return f"the hand window changed after {kind} with no settle refusal"
    return None


def _close_hand(vm, guard, hand_id: str) -> None:
    """Close the hand window unsaved; delete a late autosave of it by its exact id."""
    Driver(vm).osascript(
        f'tell application id "{MAIL}" to close (outgoing message id {hand_id}) '
        "saving no"
    )
    wrote(vm)
    wait_after_write(vm)  # D-15: a late autosave lands within 120 s
    rows = must_call(guard, "drafts", 120).get("results") or []
    for row in guard.adopt_drafts([r for r in rows if HAND in str(r.get("subject"))]):
        must_call(guard, "delete_draft", 120, id=row["id"], dry_run=True)
        must_call(guard, "delete_draft", 120, id=row["id"], dry_run=False)
        wrote(vm)  # the next test's baseline waits for it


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

        def control():
            before = outgoing_ids(vm)
            is_error, _d, text, _s = call(
                guard, "mail_reply", reply_body="VMTEST-F-0", **args
            )
            wrote(vm)
            discard_reply(vm, orig, before)
            assert not is_error, f"mail_reply refused: {text[:120]}"
            assert _hand_hash(vm) == h0, "the hand window changed"

        positive_control("no stop: the reply succeeds", control)
        verdict = _tries(vm, guard, orig, args, h0)
    finally:
        _close_hand(vm, guard, hand_id)
    if verdict is None:
        pytest.skip(
            "not exercised: no try stopped Mail between the paste and the settle"
        )
    assert verdict == "passed", verdict
