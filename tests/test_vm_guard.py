"""The Guard's vm profile, the bound on every guest command, and the sheet order of the
vm test files (Phase 05.13, plan 04). Hermetic: no VM, no daemon."""

from __future__ import annotations

import ast
import re
import subprocess
from pathlib import Path

import pytest

from scripts import vm_tart
from scripts.vm_tart import HarnessError
from tests.device.guard import Guard, Owned, refusal
from tests.device.vm.session import SHEET_ORDER

ROOT = Path(__file__).resolve().parents[1]
ME = "test" + "@vm.test"
OTHER = "other" + "@vm.test"
MID = "<orig-1@vm.test>"


def vm_owned(**kw) -> Owned:
    owned = Owned(marker="M", address=ME, vm=True, **kw)
    owned.mail.add(MID)
    return owned


def test_index_builders_are_allowed_only_in_the_vm_profile():
    args = {"rebuild": True}
    assert (
        refusal("mail_index_bodies", args, "read", Owned(marker="M", vm=True)) is None
    )
    assert refusal("mail_index_ids", {}, "read", vm_owned()) is None
    assert refusal("mail_index_bodies", args, "read", Owned(marker="M")) == (
        "an index builder writes a sidecar file"
    )


def test_doctor_request_is_refused_in_the_vm_profile_too():
    assert refusal("doctor", {"request": True}, "read", vm_owned())


def test_create_draft_only_to_the_own_address_with_the_marker():
    ok = {"to": ME, "subject": "M draft"}
    assert refusal("create_draft", ok, "additive", vm_owned()) is None
    assert refusal("create_draft", {**ok, "to": OTHER}, "additive", vm_owned())
    assert refusal("create_draft", {**ok, "subject": "x"}, "additive", vm_owned())
    assert refusal("create_draft", ok, "additive", Owned(marker="M", address=ME))


def test_delete_draft_only_of_an_own_draft():
    owned = vm_owned()
    owned.drafts.add("<d1@vm.test>")
    assert refusal("delete_draft", {"id": "<d1@vm.test>"}, "write", owned) is None
    assert refusal("delete_draft", {"id": "<d2@vm.test>"}, "write", owned)


def test_mail_reply_and_a_reply_all_dry_run_only_on_an_owned_original():
    owned = vm_owned()
    reply = {"message_id": MID, "mailbox": "INBOX", "reply_body": "M"}
    assert refusal("mail_reply", reply, "additive", owned) is None
    assert refusal("mail_reply", {**reply, "message_id": "<x>"}, "additive", owned)
    dry = {"message_id": MID, "mailbox": "INBOX", "body": "M"}
    assert refusal("reply_all", dry, "send", owned) is None
    assert refusal("reply_all", {**dry, "dry_run": True}, "send", owned) is None
    assert refusal("reply_all", {**dry, "message_id": "<x>"}, "send", owned)
    assert refusal("mail_reply", reply, "additive", Owned(marker="M", address=ME))


def test_a_real_reply_all_needs_a_preview_of_only_the_own_address():
    real = {"message_id": MID, "mailbox": "INBOX", "body": "M", "dry_run": False}
    owned = vm_owned()
    assert refusal("reply_all", real, "send", owned)  # no recorded preview
    owned.previews[MID] = (ME, OTHER)
    assert refusal("reply_all", real, "send", owned)  # another address too
    owned.previews[MID] = (ME,)
    assert refusal("reply_all", real, "send", owned) is None


def test_the_guard_records_a_reply_all_preview():
    g = Guard(Path("/nonexistent.sock"), "M", ME)
    preview = {
        "dry_run": True,
        "would_send": {"to": [f"Test <{ME.upper()}>"], "cc": [], "bcc": []},
    }
    g._record("reply_all", preview, {"message_id": MID, "dry_run": True})
    assert g.owned.previews[MID] == (ME,)
    g._record("reply_all", {"sent": True, "to": [OTHER]}, {"message_id": "<y>"})
    assert "<y>" not in g.owned.previews


def test_on_device_is_bound(monkeypatch):
    seen: list = []

    def run(argv, **kw):
        seen.append(kw.get("timeout"))
        raise subprocess.TimeoutExpired(argv, kw.get("timeout"))

    monkeypatch.setattr("tests.device.guard.subprocess.run", run)
    with pytest.raises(HarnessError, match="timed out after 120 s"):
        Guard(Path("/nonexistent.sock"), "M", ME).on_device("true")
    assert seen == [120]


def _pytestmark(tree: ast.Module) -> str:
    return " ".join(
        ast.unparse(n.value)
        for n in tree.body
        if isinstance(n, ast.Assign)
        and any(getattr(t, "id", None) == "pytestmark" for t in n.targets)
    )


def test_vm_sheet_order():
    files = sorted((ROOT / "tests/device/vm").glob("test_*.py"))
    assert files
    for f in files:
        prefix = f.name[len("test_") :][:2]
        assert prefix in SHEET_ORDER, f.name
        tree = ast.parse(f.read_text("utf-8"))
        keys: list[str] = []
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                key = vm_tart.key_of(node.name)
                if key and key not in keys:
                    keys.append(key)
        assert keys == SHEET_ORDER[prefix], f.name
        marks = _pytestmark(tree)
        assert "pytest.mark.device" in marks and "pytest.mark.vm" in marks, f.name
    assert vm_tart.key_of("test_harness_smoke") is None  # ACC-04: no key


def test_sheet_order_covers_every_key():
    keys = {k for ks in SHEET_ORDER.values() for k in ks}
    assert keys == set(vm_tart.KEYS)


def test_positive_control_returns_or_raises_a_harness_error():
    from tests.device.vm.session import positive_control

    assert positive_control("mail open", lambda: 7) == 7

    def fails():
        raise AssertionError("drafts() did not answer")

    def breaks():
        raise RuntimeError("boom")

    for fn in (fails, breaks):
        with pytest.raises(HarnessError) as exc:
            positive_control("mail open", fn)
        assert str(exc.value).startswith("positive control failed: mail open")
        assert not isinstance(exc.value, AssertionError)


def test_ensure_installed_needs_the_build_before_any_guest_command():
    from tests.device.vm.session import VmSession, ensure_installed

    calls: list = []

    class Fake(VmSession):
        def sh(self, *cmd, timeout=120):
            calls.append(cmd)
            raise AssertionError("no guest command may run")

    vm = Fake(dest="d", name="mcp-dev-1", evidence=Path("/nonexistent"))
    with pytest.raises(HarnessError, match="build1 is not set"):
        ensure_installed(vm, ("build1",))
    assert calls == []


def test_the_preview_record_keeps_cc_and_bcc():
    g = Guard(Path("/nonexistent.sock"), "M", ME)
    g.owned.vm = True
    g.owned.mail.add(MID)
    preview = {"dry_run": True, "would_send": {"to": [ME], "cc": [OTHER], "bcc": []}}
    g._record("reply_all", preview, {"message_id": MID})
    assert g.owned.previews[MID] == tuple(sorted((ME, OTHER)))
    real = {"message_id": MID, "mailbox": "INBOX", "body": "M", "dry_run": False}
    assert refusal("reply_all", real, "send", g.owned)


def test_only_a_real_true_counts_as_a_dry_run():
    owned = vm_owned()
    for value in ("false", "true", 0, 1, None):
        args = {"message_id": MID, "mailbox": "INBOX", "body": "M", "dry_run": value}
        assert refusal("reply_all", args, "send", owned), value


def test_the_installed_shim_client_passes_the_guard():
    import asyncio

    from tests.device.vm.session import GuardedClient

    seen: list = []

    class Raw:
        async def call_tool(self, tool, args, **kw):
            seen.append(tool)
            return "ok"

    client = GuardedClient(Raw(), vm_owned())
    assert asyncio.run(client.call_tool("doctor", {"request": False})) == "ok"
    assert asyncio.run(client.call_tool("mail_index_bodies", {"rebuild": True})) == "ok"
    for tool, args in (
        ("doctor", {"request": True}),
        ("trash_mail", {"ids": "<x>", "mailbox": "INBOX", "dry_run": False}),
        ("create_draft", {"to": OTHER, "subject": "M x"}),
    ):
        with pytest.raises(AssertionError, match="device guard refused"):
            asyncio.run(client.call_tool(tool, args))
    assert seen == ["doctor", "mail_index_bodies"]


def test_m12_word_reads_the_sample_and_the_policy_log():
    from tests.device.vm.test_10_upgrade_open import m12_word

    py = "  + 12 _PyEval_EvalFrameDefault  (in Python) + 40 [0x1]\n"
    native = "  + 12 dyld4::prepare  (in dyld) + 8 [0x1]\n"
    other_py = "  + 12 PyImport_ImportModule  (in Python) + 8 [0x1]\n"
    policy = "2026-12-10 10:00:00.0 Df syspolicyd[90:1] assessment\n"
    assert m12_word(py, policy) == "no"
    assert m12_word(py + native, "") == "no"
    assert m12_word(native, policy) == "yes"
    assert m12_word(native, "2026-12-10 amfid[3:1] check\n") == "yes"
    assert m12_word(native, "") == "unclear"  # no policy line
    assert m12_word(native + other_py, policy) == "unclear"  # Python, not the eval
    assert m12_word("", policy) == "unclear"  # an empty sample
    assert m12_word("Binary Images:\n 0x1 - 0x2 Python\n", policy) == "unclear"
    tail = "  + 9 _TAIL_CALL_CALL.llvm.34  (in macos-apps-mcp) + 8 [0x1]\n"
    assert m12_word(tail, policy) == "no"  # the 3.14 tail-call interpreter
    vector = "  + 9 _PyEval_Vector  (in macos-apps-mcp) + 8 [0x1]\n"
    assert m12_word(native + vector, policy) == "no"


def test_m11_reading_tells_a_graceful_stop_from_a_restart_between_calls():
    from tests.device.vm.test_60_uncertain_outcome import ENDED, RISK, m11_reading

    refused = "Error calling tool 'mail_index_bodies': [Errno 61] Connection refused"
    risk = f"{ENDED} — the operation {RISK}; check the audit log"
    assert m11_reading(risk, 8.0, [], 100.0) is None  # the real result goes on
    assert m11_reading(risk, 0.1, [(6.5, 90.0)], 100.0) is None
    why = m11_reading(refused, 0.1, [(6.5, 90.0), (12.4, 108.0)], 100.0)
    assert why == (
        "not exercised: the daemon finished the call before it stopped "
        "(graceful stop, 12 s)"
    )
    for returned in ([], [(6.5, 90.0)]):  # no call ended after the open
        with pytest.raises(HarnessError, match="between two calls"):
            m11_reading(refused, 0.1, returned, 100.0)
    gone = "Error calling tool 'mail_index_bodies': [Errno 2] No such file or directory"
    assert m11_reading(gone, 0.1, [(12.4, 108.0)], 100.0).startswith("not exercised")
    with pytest.raises(HarnessError, match="between two calls"):
        m11_reading(gone, 0.1, [], 100.0)


def test_m11_reading_fails_a_call_in_flight_with_no_risk_text():
    from tests.device.vm.test_60_uncertain_outcome import ENDED, m11_reading

    failed = "failed: the call in flight ended without the uncertain-outcome text"
    reset = "Error calling tool 'mail_index_bodies': connection reset"
    after_open = [(6.5, 90.0), (9.0, 108.0)]  # even after a call that returned
    assert m11_reading(reset, 8.0, after_open, 100.0) == failed
    assert m11_reading(reset, 2.1, [], 100.0) == failed  # past the connect bound
    assert m11_reading(ENDED, 8.0, [], 100.0) == failed  # one phrase is not enough


def test_m11_reading_fails_a_short_error_that_is_no_refused_connect():
    from tests.device.vm.test_60_uncertain_outcome import ENDED, m11_reading

    failed = "failed: the call reached the daemon and ended without that text"
    reset = "Error calling tool 'mail_index_bodies': connection reset by peer"
    after_open = [(6.5, 90.0), (8.0, 105.0)]
    assert m11_reading(reset, 1.5, after_open, 100.0) == failed  # not `not exercised`
    assert m11_reading(reset, 1.5, [], 100.0) == failed  # not a harness error
    assert m11_reading(ENDED, 0.1, [], 100.0) == failed  # one phrase is not enough


@pytest.mark.parametrize(
    "error",
    [
        # a tool error of the daemon that names a missing file is no refused connect
        "Error calling tool 'mail_index_bodies': [Errno 2] No such file or directory:"
        " '/x/Envelope Index'",
        "Error calling tool 'mail_index_ids': [Errno 61] Connection refused",
        "Error calling tool 'mail_index_bodies': [Errno 61] Connection refused (x)",
        "[Errno 61] Connection refused",
    ],
)
def test_m11_reading_matches_only_the_exact_connect_errors(error):
    from tests.device.vm.test_60_uncertain_outcome import m11_reading

    failed = "failed: the call reached the daemon and ended without that text"
    assert m11_reading(error, 0.1, [(6.5, 108.0)], 100.0) == failed
    assert m11_reading(error + "\n", 0.1, [], 100.0) == failed  # no harness error


def test_m11_reading_takes_the_connect_errors_with_white_space():
    from tests.device.vm.test_60_uncertain_outcome import REFUSED, m11_reading

    for error in REFUSED:
        why = m11_reading(f"{error}\n", 0.1, [(6.5, 108.0)], 100.0)
        assert why.startswith("not exercised")


def test_m12_skip_reads_no_evidence_as_not_available():
    from tests.device.vm.test_10_upgrade_open import m12_skip

    assert m12_skip(30.0, False, 0) == "not available: the start took 30 s"  # LATER
    assert m12_skip(12.5, True, 0) == "not available: the start took 12.5 s"
    # no poll saw the new pid before the answer: one text, the one RELEASING allows
    assert m12_skip(31.0, False, 0) == "not available: the start took 31 s"
    assert m12_skip(30.5, True, 4) is None
    with pytest.raises(HarnessError, match="1 polls past 30 s began no sample"):
        m12_skip(42.0, False, 1)  # one poll could begin a sample: it had to
    with pytest.raises(HarnessError, match="3 polls past 30 s began no sample"):
        m12_skip(42.0, False, 3)


def test_m12_texts_are_the_one_releasing_allows():
    from tests.device.vm import test_10_upgrade_open as t10

    allowed = re.compile(r"^not available: the start took [0-9.]+ s$")
    for args in ((12.5, False, 0), (31.0, False, 0), (30.0, True, 0)):
        assert allowed.match(t10.m12_skip(*args)), args
    rule = (ROOT / "docs/RELEASING.md").read_text()
    assert "`m12` may read `not available: the start took <n> s`" in rule


@pytest.mark.parametrize(
    "result, policy, why",
    [
        (
            subprocess.CompletedProcess([], 0, "a syspolicyd line\n", ""),
            "a syspolicyd line\n",
            None,
        ),
        (subprocess.CompletedProcess([], 1, "", ""), None, "log show exited 1"),
        (
            HarnessError("ssh did not finish in 170 s"),
            None,
            "log show: ssh did not finish in 170 s",
        ),
    ],
)
def test_policy_lines_never_raise_for_m10(result, policy, why):
    from types import SimpleNamespace

    from tests.device.vm.test_10_upgrade_open import policy_lines

    def sh(*cmd, timeout=120):
        assert cmd[0] == "/usr/bin/log" and timeout == 170
        if isinstance(result, Exception):
            raise result
        return result

    assert policy_lines(SimpleNamespace(sh=sh), "2026-12-10 10:00:00") == (policy, why)


def test_policy_lines_pass_an_interrupt_on():
    from types import SimpleNamespace

    from tests.device.vm.test_10_upgrade_open import policy_lines

    def sh(*cmd, timeout=120):
        raise vm_tart.Interrupted("interrupted")

    with pytest.raises(vm_tart.Interrupted):
        policy_lines(SimpleNamespace(sh=sh), "2026-12-10 10:00:00")


@pytest.mark.parametrize(
    "result, text, why",
    [
        (
            subprocess.CompletedProcess([], 0, "Call graph:\n", ""),
            "Call graph:\n",
            None,
        ),
        (
            subprocess.CompletedProcess([], 1, "", ""),
            None,
            "cat of the sample exited 1",
        ),
        (
            HarnessError("ssh did not finish in 60 s"),
            None,
            "cat of the sample: ssh did not finish in 60 s",
        ),
    ],
)
def test_m12_read_of_the_sample_never_raises_for_m10(result, text, why):
    from types import SimpleNamespace

    from tests.device.vm.test_10_upgrade_open import m12_read

    def sh(*cmd, timeout=120):
        assert cmd == ("cat", "/g/s.txt") and timeout == 60
        if isinstance(result, Exception):
            raise result
        return result

    got = m12_read(
        SimpleNamespace(sh=sh), "cat of the sample", "cat", "/g/s.txt", timeout=60
    )
    assert got == (text, why)


def test_m12_read_passes_an_interrupt_on():
    from types import SimpleNamespace

    from tests.device.vm.test_10_upgrade_open import m12_read

    def sh(*cmd, timeout=120):
        raise vm_tart.Interrupted("interrupted")

    with pytest.raises(vm_tart.Interrupted):
        m12_read(SimpleNamespace(sh=sh), "cat of the sample", "cat", "/g", timeout=60)


def test_m12_reads_a_failed_log_show_as_a_harness_error(tmp_path):
    from types import SimpleNamespace

    from tests.device.vm.test_10_upgrade_open import test_m12_start_delay_evidence

    state = {"start_s": 40.0, "sampled": True, "late_polls": 5}
    vm = SimpleNamespace(evidence=tmp_path, state={"m12": state})
    (tmp_path / "m12-sample.txt").write_text("Call graph:\n  _start\n")
    state["read_error"] = "log show exited 1"
    with pytest.raises(HarnessError, match="log show exited 1"):
        test_m12_start_delay_evidence(vm)


def _deploy_rel(name: str) -> str:
    """The home-relative path of a deploy.py constant, from its SOURCE (the suite
    patches the live constants to temporary paths)."""
    src = (ROOT / "macos_apps_mcp/deploy.py").read_text("utf-8")
    hit = re.search(rf'^{name} = Path\.home\(\) / "([^"]+)"', src, re.M)
    assert hit, name
    return hit[1]


def test_vm_paths_match_deploy():
    from tests.device.vm import session
    from tests.device.vm import test_70_first_open as first

    src = (ROOT / "macos_apps_mcp/deploy.py").read_text("utf-8")
    assert _deploy_rel("_OPEN_LOG") == session.OPEN_LOG
    assert _deploy_rel("_SETUP_PENDING_FILE") == first.MARKER
    assert _deploy_rel("_CLI_LINK") == first.LINK
    wrapper = re.search(r'^_CLI_WRAPPER = "([^"]+)"', src, re.M)[1]
    assert f"{vm_tart.APP}/{wrapper}" == first.WRAPPER
    wait = re.search(r"^_DAEMON_WAIT = (\d+)", src, re.M)[1]
    assert int(wait) == session.UPGRADE_WAIT_S


def test_replays_counts_the_calls_past_the_sent_ones():
    from tests.device.vm.test_60_uncertain_outcome import replays

    assert replays(40, 47, 7) == 0
    assert replays(40, 48, 7) == 1  # one replay
    with pytest.raises(HarnessError, match="fewer calls"):
        replays(40, 46, 7)


def test_served_reads_the_tool_count_from_usage():
    from tests.device.vm.test_60_uncertain_outcome import TOOL, _served

    class G:
        def __init__(self, answer):
            self.answer = answer

        def run(self, tool):
            assert tool == "usage"
            return self.answer

    data = {"tools": [{"tool": "x", "count": 9}, {"tool": TOOL, "count": 4}]}
    assert _served(G((False, data, "", 0.1))) == 4
    assert _served(G((False, {"tools": []}, "", 0.1))) == 0
    with pytest.raises(HarnessError):
        _served(G((True, None, "error", 0.1)))
