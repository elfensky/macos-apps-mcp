"""M15 (D-46, FIX-32): with Mail's "Quote the text of the original message" off,
`mail_reply` refuses with the quote text; with it on, the call succeeds and the saved
draft holds Mail's quote below the text. Sheet step E of plan 05.12-09.

The control (D-40) is the setting on: the driver saves the reply (Cmd-S) and closes it
(Cmd-W); at the close + 120 s (D-15) `drafts-since` lists one new row, whose stored
body holds the original's quote below the text; that draft is deleted by its exact id.
The setting is written only while Mail is closed (RESEARCH Pitfall 5), and the test
leaves it on (D-26).
"""

from __future__ import annotations

import pytest

from macos_apps_mcp.text import fold_text
from scripts import vm_golden
from scripts.vm_tart import HarnessError
from tests.device.vm.driver import SYSTEM_EVENTS, Driver
from tests.device.vm.mail_helpers import (
    FIXTURES,
    MAIL,
    baseline,
    call,
    discard_reply,
    drafts_rows,
    must_call,
    original,
    outgoing_ids,
    quote_setting,
    wait_after_write,
    wrote,
)
from tests.device.vm.probe_run import probe
from tests.device.vm.session import ensure_installed, positive_control

pytestmark = [pytest.mark.device, pytest.mark.vm]

REPLY_SUBJECT = "Re: " + vm_golden.SIGNATURE_SUBJECT


def _squash(text: str) -> str:
    return " ".join(fold_text(text or "").split())


def _keys(driver: Driver, key: str) -> None:
    driver.osascript(
        f'tell application id "{SYSTEM_EVENTS}" to keystroke "{key}" using command down'
    )


def _drafts(guard) -> list[dict]:
    return drafts_rows(guard)


def test_m15_quote_setting_off_refuses_on_succeeds(vm, guard):
    ensure_installed(vm, ("build1",))
    orig = original(vm, guard, "signature")
    tail = FIXTURES["signature"][2]
    driver = Driver(vm)
    args = {"message_id": orig["id"], "mailbox": orig["mailbox"]}
    try:
        quote_setting(vm, True)
        token = baseline(vm)  # waits for the last Mail write of the run + 120 s
        known = {r.get("id") for r in _drafts(guard)}

        def control():
            driver.focus(MAIL)
            before = outgoing_ids(vm)
            closed = False
            try:
                is_error, _d, text, _s = call(
                    guard, "mail_reply", reply_body="VMTEST-E-2", **args
                )
                wrote(vm)
                assert not is_error, f"mail_reply refused: {text[:120]}"
                read = probe(vm, "reply-read", "VMTEST-E-2", "--tail", tail)
                assert read.get("quote_follows") == "yes", "quote_follows"
                # save it (Cmd-S), close it (Cmd-W); a save sheet would keep it open
                driver.focus(MAIL)
                _keys(driver, "s")
                wrote(vm)
                _keys(driver, "w")
                wrote(vm)
                closed = not (outgoing_ids(vm) - before)
            finally:
                if not closed:  # a failed control leaves no reply window open
                    discard_reply(vm, orig, before)
            if not closed:
                raise HarnessError("the saved reply window did not close")

        positive_control("setting on: Mail's quote follows the text", control)
        wait_after_write(vm)  # D-15: the close + 120 s
        new = int(probe(vm, "drafts-since", token, "Re:")["new"])
        assert new == 1, f"drafts-since lists {new} new rows after the save, need 1"
        rows = [
            r
            for r in _drafts(guard)
            if r.get("id") not in known and r.get("subject") == REPLY_SUBJECT
        ]
        if len(rows) != 1:
            raise HarnessError(f"{len(rows)} saved reply drafts in drafts(), need 1")
        mid = rows[0]["id"]
        body = _squash(must_call(guard, "mail_body", 120, id=mid, mailbox="drafts"))
        text_at, quote_at = body.find(_squash("VMTEST-E-2")), body.find(_squash(tail))
        assert 0 <= text_at < quote_at, (
            "the saved draft does not hold Mail's quote below the text"
        )
        guard.owned.drafts.add(mid)  # its exact id, read above (no run marker in it)
        must_call(guard, "delete_draft", 120, id=mid, dry_run=True)
        must_call(guard, "delete_draft", 120, id=mid, dry_run=False)
        wrote(vm)
        wait_after_write(vm)  # D-15: the delete + 120 s
        assert mid not in {r.get("id") for r in _drafts(guard)}, (
            "the saved reply draft is still in Drafts at the delete + 120 s"
        )

        quote_setting(vm, False)
        before = outgoing_ids(vm)
        try:
            is_error, _d, text, _s = call(
                guard, "mail_reply", reply_body="VMTEST-E-1", **args
            )
            wrote(vm)
        finally:
            discard_reply(vm, orig, before)  # no-op when no window opened
        assert is_error, "mail_reply succeeded with the quote setting off"
        assert "quote of the original" in text, (
            "mail_reply refused with the setting off, but not with the quote text"
        )
    finally:
        quote_setting(vm, True)  # D-26: later tests and runs need it on
