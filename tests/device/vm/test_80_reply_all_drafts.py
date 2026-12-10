"""M17 (D-48, D-15), part 2: Drafts holds no new `Re:` row at the last Mail write
of the run (the `reply_all` return or later) + 900 s. Sheet step I of plan 05.12-09.
The file prefix keeps it after test_60 and test_70: M11 and the first-open checks run
inside the wait (D-35)."""

from __future__ import annotations

import pytest

from tests.device.vm.mail_helpers import LATE_WAIT_S, note, wait_and_read_drafts

pytestmark = [pytest.mark.device, pytest.mark.vm]


def test_m17_drafts_clean_after_fifteen_minutes(vm):
    m17 = vm.state.get("m17")
    if not m17:
        pytest.skip("not exercised: no reply_all was sent in this run")
    last = max(m17["t"], vm.state.get("mail_write_t") or m17["t"])
    new = wait_and_read_drafts(vm, m17["baseline"], last, LATE_WAIT_S)
    note(vm, "m17", f"drafts_new_900={new}")
    assert new == 0, f"Drafts holds {new} new reply rows at the send + 900 s"
