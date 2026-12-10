"""M17 (D-48, D-55, FIX-34, FIX-36), part 1: one `reply_all` to the VM's own test
address after its dry run. Sheet step G of plan 05.12-09.

The dry run must list only the own test address and no cc, else the test fails before
any send; the Guard also refuses a real send without that preview. One real send per
run. postfix in the clone has no route out (D-55). The reply is read back in the test
inbox; Drafts reads no new `Re:` row at the return + 120 s (D-15); test_80 reads it
again at the return + 900 s, with M11 and the first-open checks inside the wait. From
the send to that read no test opens a compose window on the test original.
"""

from __future__ import annotations

import asyncio
import time

import pytest

from scripts import vm_golden
from scripts.vm_tart import HarnessError
from tests.device.guard import _addresses
from tests.device.vm.driver import Driver, _as
from tests.device.vm.mail_helpers import (
    DRAFTS_WAIT_S,
    MAIL,
    READ_BOUND_CODES,
    baseline,
    call,
    note,
    original,
    repair_smtp,
    wait_and_read_drafts,
    wrote,
)
from tests.device.vm.session import ensure_installed, identity

pytestmark = [pytest.mark.device, pytest.mark.vm]


def _send_tools_listed(vm, guard, bound: float = 180) -> None:
    """After `allow-send mail` the daemon restarts: wait until the identity route
    answers and the tool list holds `reply_all`."""

    async def names():
        async with guard.connect():
            return await guard.tool_names()

    end = time.monotonic() + bound
    while time.monotonic() < end:
        try:
            if identity(vm).get("build") and "reply_all" in asyncio.run(
                asyncio.wait_for(names(), 30)
            ):
                return
        except Exception:  # the daemon is restarting: try again
            pass
        time.sleep(5)
    raise HarnessError(f"reply_all was not listed within {bound:g} s of allow-send")


def _reply_in_inbox(vm, guard, bound: float = 120) -> bool:
    """The reply in the test INBOX: a row with the original's subject and another
    Message-ID (Mail's index keeps the `Re:` prefix apart from the subject)."""
    end = time.monotonic() + bound
    while time.monotonic() < end:
        Driver(vm).osascript(f'tell application id "{MAIL}" to check for new mail')
        is_error, data, _t, _s = call(
            guard,
            "mail_search",
            60,
            subject=vm_golden.ORIGINAL_SUBJECT,
            mailbox="INBOX",
        )
        rows = [] if is_error else (data or {}).get("results") or []
        if any(r.get("id", "").strip("<>") != vm_golden.ORIGINAL_ID for r in rows):
            return True
        time.sleep(10)
    return False


def test_m17_reply_all_preview_then_one_send(vm, guard):
    ensure_installed(vm, ("build1",))
    # the role with an argument, never a help flag of a role (D-17)
    vm.must(f"{vm.home}/.local/bin/macos-apps-mcp", "allow-send", "mail", timeout=120)
    _send_tools_listed(vm, guard)
    repair_smtp(vm)  # a fixture of the image, repaired in this clone only
    orig = original(vm, guard, "test")
    token = baseline(vm)  # waits for the last Mail write of the run + 120 s
    args = {"message_id": orig["id"], "mailbox": orig["mailbox"], "body": "VMTEST-G-1"}

    is_error, preview, text, _s = call(guard, "reply_all", 120, dry_run=True, **args)
    assert not is_error, f"the reply_all dry run failed: {text[:120]}"
    would = (preview or {}).get("would_send") or {}
    own = [vm_golden.TEST_ADDRESS]
    assert _addresses(would.get("to")) == own, "the dry run lists another recipient"
    assert not would.get("cc") and not would.get("bcc"), "the dry run lists a cc"

    # the one real send of the run (D-48)
    is_error, sent, text, _s = call(guard, "reply_all", 300, dry_run=False, **args)
    t_return = wrote(vm)
    vm.state["m17"] = {"t": t_return, "baseline": token}
    assert not is_error, f"reply_all failed: {text[:160]}"
    sent = sent or {}
    reason = sent.get("drafts_copy_reason")
    pending = sent.get("outbox_pending")
    problems = []
    if reason in READ_BOUND_CODES:
        problems.append(f"drafts_copy_reason {reason}")
    if sent.get("sent") is not True:
        problems.append("sent is not true")
    if pending != 0:
        problems.append(f"outbox_pending {pending}")
    if sent.get("drafts_copy") not in ("none", "removed"):
        problems.append(f"drafts_copy {sent.get('drafts_copy')} ({reason})")
    inbox = _reply_in_inbox(vm, guard)
    if not inbox:
        problems.append("the reply is not in the test inbox in 120 s")
    # M17's own rows in the outbox: the original's subject (the index keeps `Re:` apart)
    outbox = Driver(vm).osascript(
        f'tell application id "{MAIL}" to count (messages of outbox whose subject '
        f"contains {_as(vm_golden.ORIGINAL_SUBJECT)})"
    )
    if outbox != "0":
        problems.append(f"the outbox holds {outbox} rows of this reply")
    new = wait_and_read_drafts(vm, token, t_return, DRAFTS_WAIT_S)
    if new:
        problems.append(f"Drafts holds {new} new reply rows at the send + 120 s")
    note(
        vm,
        "m17",
        f"sent={sent.get('sent')} outbox_pending={pending} "
        f"drafts_copy={sent.get('drafts_copy')} reason={reason} "
        f"in_inbox={inbox} outbox_after_inbox_read={outbox} drafts_new_120={new}",
    )
    assert not problems, "; ".join(problems)
