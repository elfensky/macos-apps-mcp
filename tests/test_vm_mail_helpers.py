"""The Mail helpers of the VM checks with fakes (Phase 05.13, plan 06): the Drafts
read times of D-15, the read-bound codes and the fixture lookup. Hermetic: no VM, no
ssh, no daemon."""

from __future__ import annotations

import asyncio
import contextlib
import subprocess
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


# --- the probe review of PR 686 -----------------------------------------------------


class ScriptVm(FakeVm):
    """`sh` answers each guest command through `answer(cmd) -> (rc, stdout)` and
    records it."""

    def __init__(self, answer):
        super().__init__()
        self.answer = answer
        self.cmds = []
        self.manifest = {"driver": "ssh", "quote_key": "K", "quote_on": True}

    def sh(self, *cmd, timeout=120):
        self.cmds.append(cmd)
        rc, out = self.answer(cmd)
        return subprocess.CompletedProcess(cmd, rc, out, "")


MAIL_APP = "/System/Applications/Mail.app/Contents"
PS_CACHE_ONLY = (
    f"/sbin/launchd\n{MAIL_APP}/PlugIns/MailCacheDelete.appex/Contents/MacOS/"
    "MailCacheDelete\n/usr/bin/qlmanage\n"
)
PS_QUICK_LOOK = (
    PS_CACHE_ONLY + f"{MAIL_APP}/PlugIns/MailQuickLookExtension.appex/Contents/MacOS/"
    "MailQuickLookExtension\n"
)


PS_SHARE_STORAGE = (
    PS_CACHE_ONLY + f"{MAIL_APP}/PlugIns/MailShareExtension.appex/Contents/MacOS/"
    f"MailShareExtension\n{MAIL_APP}/PlugIns/MailStorageManagement.appex/Contents/"
    "MacOS/MailStorageManagement\n"
)


def test_only_the_quick_look_extension_counts():
    assert mh.quick_look_procs(PS_CACHE_ONLY) == 0
    assert mh.quick_look_procs(f"{MAIL_APP}/MacOS/Mail\n") == 0
    assert mh.quick_look_procs(PS_SHARE_STORAGE) == 0  # they run, but do not count
    assert mh.quick_look_procs(PS_QUICK_LOOK) == 1
    other = "/tmp/MailQuickLookExtension\n"  # the name outside Mail's bundle
    assert mh.quick_look_procs(other) == 0


def _ql_vm(running: str, starts: bool, started: list):
    def answer(cmd):
        if cmd[0] == "/bin/ps":
            return 0, running + (PS_QUICK_LOOK if started and starts else "")
        if cmd[:2] == ("sh", "-c") and "qlmanage -p" in cmd[2]:
            started.append(cmd[2])
            return 0, ""
        raise AssertionError(cmd)

    return ScriptVm(answer)


@pytest.mark.parametrize("running", [PS_CACHE_ONLY, PS_SHARE_STORAGE])
def test_quick_look_is_started_when_it_does_not_run(monkeypatch, running):
    monkeypatch.setattr(mh.time, "sleep", lambda s: None)
    started = []
    assert mh.start_quick_look(_ql_vm(running, True, started)) == 1
    assert len(started) == 1
    assert "/guest/home/acceptance/fixtures/test-original.eml" in started[0]


def test_quick_look_that_cannot_start_reads_zero(monkeypatch):
    clock = iter(range(0, 1000, 5))
    monkeypatch.setattr(mh.time, "monotonic", lambda: float(next(clock)))
    monkeypatch.setattr(mh.time, "sleep", lambda s: None)
    started = []
    assert mh.start_quick_look(_ql_vm(PS_SHARE_STORAGE, False, started)) == 0
    assert len(started) == 1  # tried once, never counted the other two


def test_m13_not_exercised_names_the_quick_look_extension():
    from tests.device.vm import test_30_mail_closed as t30

    assert t30.NOT_RUN == "not exercised: the Quick Look extension did not run"


def test_a_failed_ps_is_a_harness_error():
    vm = ScriptVm(lambda cmd: (255, ""))
    with pytest.raises(HarnessError):
        mh.read_quick_look(vm)


def test_call_stamps_the_connect_before_the_tool_call(monkeypatch):
    seen = []

    class Rec(FakeGuard):
        async def call(self, tool, **args):
            seen.append((dict(stamps), args))  # the stamp is set before the call
            return False, {}, "", 0.1

    stamps = {}
    mh.call(Rec([]), "drafts", 5, stamps=stamps, limit=1)
    assert seen == [({"connect": stamps["connect"]}, {"limit": 1})]


@pytest.mark.parametrize(("rc", "runs"), [(0, True), (1, False)])
def test_mail_running_reads_pgrep(rc, runs):
    assert mh.mail_running(ScriptVm(lambda cmd: (rc, ""))) is runs


@pytest.mark.parametrize("rc", [2, 255])
def test_mail_running_never_reads_a_failed_ssh_as_quit(rc):
    with pytest.raises(HarnessError, match="pgrep Mail"):
        mh.mail_running(ScriptVm(lambda cmd: (rc, "")))
    with pytest.raises(HarnessError):
        mh.quit_mail(ScriptVm(lambda cmd: (rc, "")))


def _quote_vm(read_back: str, events: list):
    def answer(cmd):
        events.append(cmd[:3])
        if cmd[0] == "pgrep":  # Mail is quit until `open` ran
            return (0, "") if ("open", "-g", "-b") in events else (1, "")
        if cmd[:2] == ("defaults", "read"):
            return 0, read_back
        return 0, ""

    return ScriptVm(answer)


@pytest.mark.parametrize(("on", "value"), [(True, "true"), (False, "false")])
def test_quote_setting_quits_writes_reads_back_then_opens(monkeypatch, on, value):
    monkeypatch.setattr(mh.time, "sleep", lambda s: None)
    events = []
    vm = _quote_vm("1" if on else "0", events)
    mh.quote_setting(vm, on)
    kinds = [e[0] if e[0] != "defaults" else e[:2] for e in events]
    write = kinds.index(("defaults", "write"))
    assert kinds.index("pgrep") < write  # Mail is read as quit before the write
    assert write < kinds.index(("defaults", "read")) < kinds.index("open")
    assert vm.cmds[[c[:2] for c in vm.cmds].index(("defaults", "write"))] == (
        "defaults",
        "write",
        mh.MAIL,
        "K",
        "-bool",
        value,
    )
    assert "mail_write_t" in vm.state  # the quit is a Mail write (D-15)


def test_quote_setting_that_does_not_read_back_is_a_harness_error(monkeypatch):
    monkeypatch.setattr(mh.time, "sleep", lambda s: None)
    vm = _quote_vm("0", [])
    with pytest.raises(HarnessError, match="read back"):
        mh.quote_setting(vm, True)
    assert not any(c[0] == "open" for c in vm.cmds)


def test_quote_setting_never_writes_while_mail_runs(monkeypatch):
    clock = iter(range(0, 1000, 10))
    monkeypatch.setattr(mh.time, "monotonic", lambda: float(next(clock)))
    monkeypatch.setattr(mh.time, "sleep", lambda s: None)
    monkeypatch.setattr(mh.Driver, "quit", lambda self, b: None)
    vm = ScriptVm(lambda cmd: (0, ""))  # pgrep: Mail always runs
    with pytest.raises(HarnessError, match="did not quit"):
        mh.quote_setting(vm, True)
    assert not any(c[:2] == ("defaults", "write") for c in vm.cmds)


@pytest.mark.parametrize(
    ("discard", "ok"), [("dead-1728", True), ("alive", False), (None, False)]
)
def test_discard_reply_reads_the_window_gone(monkeypatch, discard, ok):
    seen = iter([{7, 9}])
    monkeypatch.setattr(mh, "outgoing_ids", lambda vm: next(seen))
    calls = []

    def probe(_vm, sub, *args, timeout=120):
        calls.append((sub, *args))
        return {"discard": discard} if discard else {}

    monkeypatch.setattr(mh, "probe", probe)
    orig = {"id": "<a@vm.test>", "mailbox": "imap://ACCT/INBOX"}
    vm = FakeVm()
    if ok:
        assert mh.discard_reply(vm, orig, {7}) is True
    else:
        with pytest.raises(HarnessError, match="discard"):
            mh.discard_reply(vm, orig, {7})
    assert calls[0][:4] == ("discard", "9", "--original", "a@vm.test")
    assert "mail_write_t" in vm.state


def test_discard_reply_with_no_new_window_does_nothing(monkeypatch):
    monkeypatch.setattr(mh, "outgoing_ids", lambda vm: {7})
    monkeypatch.setattr(mh, "probe", lambda *a, **k: pytest.fail("no discard"))
    assert mh.discard_reply(FakeVm(), {"id": "a", "mailbox": "m"}, {7}) is False


def _tcc_vm(rc, out):
    return ScriptVm(lambda cmd: (rc, out))


def test_tcc_prompts_counts_the_prompting_lines():
    out = (
        "x com.apple.TCC: AUTHREQ_PROMPTING service=Mail\n"
        "x com.apple.TCC: AUTHREQ_RESULT\n"
        "x com.apple.TCC: Prompting for access\n"
    )
    assert mh.tcc_prompts(_tcc_vm(0, out), "2026-12-10 10:00:00") == 2
    assert mh.tcc_prompts(_tcc_vm(0, "x com.apple.TCC: AUTHREQ_RESULT\n"), "t") == 0


def test_tcc_prompts_reads_none_only_when_no_tcc_line_is_found():
    assert mh.tcc_prompts(_tcc_vm(0, "Timestamp\n"), "t") is None


@pytest.mark.parametrize("rc", [1, 255])
def test_a_failed_tcc_read_is_a_harness_error(rc):
    with pytest.raises(HarnessError, match="TCC"):
        mh.tcc_prompts(_tcc_vm(rc, "x com.apple.TCC: Prompting for access\n"), "t")


def test_call_raises_at_its_bound():
    class Slow(FakeGuard):
        async def call(self, tool, **args):
            await asyncio.sleep(5)

    with pytest.raises(HarnessError, match="did not return within 0.05 s"):
        mh.call(Slow([]), "drafts", 0.05)


def test_drafts_rows_refuse_a_truncated_answer():
    guard = FakeGuard([{"id": "a"}])
    assert mh.drafts_rows(guard) == [{"id": "a"}]

    class Truncated(FakeGuard):
        async def call(self, tool, **args):
            return False, {"results": [], "truncated": True}, "", 0.1

    with pytest.raises(HarnessError, match="truncated"):
        mh.drafts_rows(Truncated([]))


def test_window_check_refusal_holds_the_wrapped_text():
    wrapped = (
        "mail_reply did not complete (window check: Mail did not become the active"
    )
    assert mh.window_check_refusal(wrapped)
    assert not mh.window_check_refusal("confirmation: your text did not appear")


@pytest.mark.parametrize(
    ("text", "names"),
    [
        ("drafts: Mail is not running", True),
        ("app_not_running: com.apple.mail", True),
        ("Mail.app did not answer", True),
        ("the Mailbox is missing", False),
        ("email failed", False),
    ],
)
def test_names_mail_needs_the_exact_name(text, names):
    assert mh.names_mail(text) is names


SEEN = {"window_seen": "yes", "stopped_ms": "6003"}
SETTLE_TEXT = "mail_reply did not complete (confirmation: your text did not appear "
SETTLE_TEXT += "in the reply within 1 s. Mail may be busy)"


@pytest.mark.parametrize(
    ("is_error", "text"),
    [(True, SETTLE_TEXT), (True, "window check: x"), (False, "")],
)
def test_m16_every_changed_hand_fails_with_the_residual(is_error, text):
    verdict = mh.m16_try(is_error, text, SEEN, changed=True)
    assert verdict != "passed"
    assert "the #610 residual" in verdict


def test_m16_passes_only_with_a_settle_refusal_and_a_real_stop():
    assert mh.m16_try(True, SETTLE_TEXT, SEEN, changed=False) == "passed"
    unseen = {"window_seen": "no", "stopped_ms": "0"}
    assert mh.m16_try(True, SETTLE_TEXT, unseen, changed=False) is None
    no_stop = {"window_seen": "yes", "stopped_ms": "0"}
    assert mh.m16_try(True, SETTLE_TEXT, no_stop, changed=False) is None
    assert mh.m16_try(False, "", SEEN, changed=False) is None
    assert mh.m16_try(True, "window check: x", SEEN, changed=False) is None
