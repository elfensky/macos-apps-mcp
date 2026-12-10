"""M14 (D-45, D-28, FIX-31): a `mail_reply` within 2 s of a focus change to another
app (TextEdit) puts the text above Mail's quote or refuses with a `window check:` text.
Sheet step D of plan 05.12-09.

The control (D-40): with Mail frontmost the same call puts the text first. The Drafts
baseline is taken AFTER the control (its last write + 120 s), so only the call under
test can add a row; the read at the last write's return + 120 s reads no new `Re:` row
(D-15). Right before the call, System Events must read TextEdit frontmost, else a
HarnessError. The times from that read to the shim connect and to the call's return
are recorded; D-45's 2 s is not enforced.
"""

from __future__ import annotations

import time

import pytest

from scripts.vm_tart import HarnessError
from tests.device.vm.driver import TEXTEDIT, Driver
from tests.device.vm.mail_helpers import (
    DRAFTS_WAIT_S,
    FIXTURES,
    MAIL,
    baseline,
    call,
    discard_reply,
    note,
    original,
    outgoing_ids,
    wait_and_read_drafts,
    window_check_refusal,
    wrote,
)
from tests.device.vm.probe_run import probe
from tests.device.vm.session import ensure_installed, positive_control

pytestmark = [pytest.mark.device, pytest.mark.vm]


def test_m14_reply_after_focus_change_places_text_or_refuses(vm, guard):
    ensure_installed(vm, ("build1",))
    orig = original(vm, guard, "test")
    tail = FIXTURES["test"][2]
    driver = Driver(vm)
    args = {"message_id": orig["id"], "mailbox": orig["mailbox"]}

    def control():
        driver.focus(MAIL)
        before = outgoing_ids(vm)
        is_error, _d, text, _s = call(
            guard, "mail_reply", reply_body="VMTEST-D-0", **args
        )
        wrote(vm)
        try:
            assert not is_error, f"mail_reply refused: {text[:120]}"
            read = probe(vm, "reply-read", "VMTEST-D-0", "--tail", tail)
        finally:
            discard_reply(vm, orig, before)
        assert read.get("text_first") == "yes", "text_first"

    positive_control("Mail frontmost: the text lands first", control)
    # after the control: its window cannot add a row (the control's last write + 120 s)
    token = baseline(vm)

    before = outgoing_ids(vm)
    driver.textedit_new("VMTEST other")
    try:
        t_focus = time.monotonic()
        driver.focus(TEXTEDIT)
        front = driver.frontmost()
        t_read = time.monotonic()
        if front != TEXTEDIT:
            raise HarnessError(f"System Events reads {front} frontmost, not TextEdit")
        stamps: dict = {}
        is_error, _d, text, _s = call(
            guard, "mail_reply", reply_body="VMTEST-D-1", stamps=stamps, **args
        )
        wrote(vm)
        t_return = time.monotonic()
        read = {}
        try:
            if not is_error:
                read = probe(vm, "reply-read", "VMTEST-D-1", "--tail", tail)
        finally:
            discard_reply(vm, orig, before)
            open_ms = int((time.monotonic() - t_return) * 1000)
    finally:
        driver.textedit_close()
    outcome = "refused: " + text.strip()[:60] if is_error else "placed"
    note(
        vm,
        "m14",
        f"after focus change: {outcome} frontmost=TextEdit"
        f" focus_to_read_ms={int((t_read - t_focus) * 1000)}"
        f" read_to_connect_ms={int((stamps['connect'] - t_read) * 1000)}"
        f" read_to_return_ms={int((t_return - t_read) * 1000)}"
        f" window_open_ms={open_ms}",
    )
    if is_error:
        assert window_check_refusal(text), (
            "mail_reply after a focus change refused without a window check text"
        )
    else:
        assert read.get("text_first") == "yes", (
            "after a focus change the text is not first in the reply"
        )

    new = wait_and_read_drafts(vm, token, vm.state["mail_write_t"], DRAFTS_WAIT_S)
    note(vm, "m14", f"drafts new at +120 s: {new}")
    assert new == 0, f"Drafts holds {new} new reply rows at the last write + 120 s"
