"""The Mail helpers of the VM checks with fakes (Phase 05.13, plan 06): the Drafts
read times of D-15, the read-bound codes and the fixture lookup. Hermetic: no VM, no
ssh, no daemon."""

from __future__ import annotations

import contextlib
from pathlib import Path

import pytest

from scripts import vm_golden
from scripts.vm_tart import HarnessError
from tests.device.guard import Owned
from tests.device.vm import mail_helpers as mh
from tests.device.vm import session as ses


class FakeVm(ses.VmSession):
    def __init__(self):
        super().__init__(
            dest="admin@192.0.2.10", name="mcp-dev-20261210-120000", evidence=Path("/x")
        )
        self.home = "/guest/home"


class FakeGuard:
    """`call` answers `mail_search` with the given rows."""

    def __init__(self, rows):
        self.rows = rows
        self.owned = Owned(marker="m", address=vm_golden.TEST_ADDRESS, vm=True)
        self.calls = []

    @contextlib.asynccontextmanager
    async def connect(self):
        yield self

    async def call(self, tool, **args):
        self.calls.append((tool, args))
        return False, {"results": self.rows}, "", 0.1


def test_read_due_is_never_early():
    assert mh.read_due(100.0, 120, 220.0) == 0.0
    assert mh.read_due(100.0, 120, 219.5) == 0.5
    assert mh.read_due(100.0, 900, 100.0) == 900.0
    assert mh.read_due(100.0, 120, 500.0) == 0.0
    assert mh.read_due(None, 120, 5.0) == 0.0  # no write yet in the run


def test_wrote_stores_the_return_time(monkeypatch):
    vm = FakeVm()
    monkeypatch.setattr(mh.time, "monotonic", lambda: 42.0)
    assert mh.wrote(vm) == 42.0
    assert vm.state["mail_write_t"] == 42.0


def test_baseline_waits_for_the_last_write(monkeypatch):
    vm = FakeVm()
    vm.state["mail_write_t"] = 1000.0
    events = []
    monkeypatch.setattr(mh.time, "monotonic", lambda: 1030.0)
    monkeypatch.setattr(mh.time, "sleep", lambda s: events.append(("sleep", s)))

    def probe(_vm, sub, *args, timeout=120):
        events.append((sub, *args))
        return {"drafts-baseline": "count=3", "count": "3"}

    monkeypatch.setattr(mh, "probe", probe)
    token = mh.baseline(vm)
    assert events[0] == ("sleep", 90.0)
    assert events[1] == ("drafts-baseline", token)
    assert token.startswith("/guest/home/acceptance/")


def test_wait_and_read_drafts_sleeps_then_counts(monkeypatch):
    vm = FakeVm()
    events = []
    monkeypatch.setattr(mh.time, "monotonic", lambda: 100.0)
    monkeypatch.setattr(mh.time, "sleep", lambda s: events.append(("sleep", s)))

    def probe(_vm, sub, *args, timeout=120):
        events.append((sub, *args))
        return {"new": "0", "rowids": ""}

    monkeypatch.setattr(mh, "probe", probe)
    assert mh.wait_and_read_drafts(vm, "/b.json", 50.0, 900) == 0
    assert events == [("sleep", 850.0), ("drafts-since", "/b.json", "Re:")]


def test_read_bound_codes_are_exact():
    assert {
        "combining_run",
        "header_too_large",
        "message_too_large",
        "too_many_rows",
    } == mh.READ_BOUND_CODES


def _row(mid, folder="imap://ACCT/INBOX"):
    return {"id": mid, "summary": "s", "folder": folder, "account": "ACCT"}


@pytest.mark.parametrize("count", [0, 2])
def test_original_needs_exactly_one_row(count):
    guard = FakeGuard([_row(vm_golden.ORIGINAL_ID)] * count)
    with pytest.raises(HarnessError, match="fixture"):
        mh.original(FakeVm(), guard, "test")
    assert not guard.owned.mail


def test_original_refuses_another_message_id():
    guard = FakeGuard([_row("someone-else@vm.test")])
    with pytest.raises(HarnessError, match="fixture"):
        mh.original(FakeVm(), guard, "test")


def test_original_owns_the_one_fixture_row():
    guard = FakeGuard([_row(vm_golden.SIGNATURE_ID)])
    got = mh.original(FakeVm(), guard, "signature")
    assert got == {"id": vm_golden.SIGNATURE_ID, "mailbox": "imap://ACCT/INBOX"}
    assert guard.owned.mail == {vm_golden.SIGNATURE_ID}
    tool, args = guard.calls[0]
    assert tool == "mail_search"
    assert args["subject"] == vm_golden.SIGNATURE_SUBJECT


def test_outgoing_ids_parse():
    assert mh.parse_ids("") == set()
    assert mh.parse_ids("12, 7,3") == {12, 7, 3}


@pytest.mark.parametrize(
    ("read", "ok"),
    [
        ("127.0.0.1, 127.0.0.1, 25, 25", True),
        ("127.0.0.1, 127.0.0.1:25, 25, 25", False),
        ("127.0.0.1, 127.0.0.1, 0, 25", False),
        ("", False),
    ],
)
def test_repair_smtp_reads_back_host_and_port(monkeypatch, read, ok):
    scripts = []

    def osascript(self, script, timeout=60):
        scripts.append(script)
        return read if "get {server name, port}" in script else ""

    monkeypatch.setattr(mh.Driver, "osascript", osascript)
    vm = FakeVm()
    vm.manifest = {"driver": "ssh"}
    if ok:
        mh.repair_smtp(vm)
    else:
        with pytest.raises(HarnessError, match="SMTP"):
            mh.repair_smtp(vm)
    assert 'set server name of s to "127.0.0.1"' in scripts[0]
    assert "set port of s to 25" in scripts[0]
