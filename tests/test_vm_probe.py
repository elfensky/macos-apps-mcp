"""The promoted probe of the VM checks (Phase 05.13, D-39): its pure helpers, loaded by
path like the probe loads its sibling. Hermetic: no PyObjC call, no guest."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import signal
import sys
from pathlib import Path

import pytest

PROBE = Path(__file__).resolve().parents[1] / "tests/device/vm/probe/vm_probe.py"


@pytest.fixture(scope="module")
def vp():
    spec = importlib.util.spec_from_file_location("vm_probe_under_test", PROBE)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    yield mod
    sys.modules.pop(spec.name, None)


def test_public_withholds_an_address_and_the_home_mark(vp):
    assert vp._public("to=a" + "@" + "x.invalid").startswith("withheld:")
    assert vp._public(f"path={Path.home()}/x").startswith("withheld:")
    assert vp._public("path=/" + "Users" + "/x").startswith("withheld:")
    assert vp._public("count=3 hash=ba7816bf8f01") == "count=3 hash=ba7816bf8f01"


def test_kv_reads_the_tokens_of_a_result_line(vp):
    assert vp._kv("a=1 b=two") == {"a": "1", "b": "two"}


def test_etime_in_seconds(vp):
    assert vp._etime_s("01:02:03") == 3723
    assert vp._etime_s("x") is None


def test_mail_stopped_continues_in_its_finally(vp, monkeypatch):
    sent: list = []
    monkeypatch.setattr(vp, "_KILL", lambda pid, sig: sent.append((pid, sig)))
    with contextlib.suppress(RuntimeError), vp.mail_stopped(4242, arm=False):
        raise RuntimeError("the body failed")
    assert sent == [(4242, signal.SIGSTOP), (4242, signal.SIGCONT)]


def test_the_command_table(vp):
    names = vp._parser()[1]
    for name in ("reply-read", "windows-of-pid", "ax-selftest", "key-selftest"):
        assert name in names, name
    assert "send" not in names and "send" not in vp.FORWARDED


def test_reply_read_prints_verdicts_and_a_count_never_the_text(vp):
    secret = "Secret reply text"
    res = vp._reply_verdict(f"{secret}\n\nOn x wrote:\n> quoted", secret, None)
    line = vp._line(res)
    assert line == "text_first=yes quote_follows=yes chars=38"
    assert "Secret" not in line and "quoted" not in line
    assert vp._reply_verdict("other", secret, None)["text_first"] == "no"


def _stop_rig(vp, monkeypatch):
    """stop-mail with fakes: one new window after the baseline; the sleeps and the
    stop are recorded in order, never slept or sent."""
    events: list = []
    lists = iter([[], [{"num": 9, "pid": 42, "layer": 0}]])
    monkeypatch.setattr(vp.P, "_mail_pid", lambda: 42)
    monkeypatch.setattr(vp.P, "_cg_windows", lambda: next(lists, []))
    monkeypatch.setattr(vp, "_PRINT", lambda line: events.append(("say", line)))
    monkeypatch.setattr(
        vp,
        "_sleep_until",
        lambda end: events.append(("sleep", round(end - vp.time.monotonic(), 1))),
    )

    @contextlib.contextmanager
    def stopped(pid, arm=True):
        events.append(("stop", pid))
        yield

    monkeypatch.setattr(vp, "mail_stopped", stopped)
    return events


def _stop_args(vp, *argv):
    return vp._parser()[0].parse_args(["stop-mail", *argv])


def test_stop_mail_waits_after_before_the_stop(vp, monkeypatch):
    events = _stop_rig(vp, monkeypatch)
    assert vp.cmd_stop_mail(_stop_args(vp, "6", "--after", "1.5")) == 0
    steps = [e for e in events if e[0] != "say"]
    assert steps == [("sleep", 1.5), ("stop", 42), ("sleep", 6.0)]
    assert "after_ms=" in events[-1][1] and "window_seen=yes" in events[-1][1]


def test_stop_mail_after_defaults_to_no_delay(vp, monkeypatch):
    events = _stop_rig(vp, monkeypatch)
    vp.cmd_stop_mail(_stop_args(vp, "6"))
    assert [e for e in events if e[0] != "say"][0] == ("sleep", 0.0)


@pytest.mark.parametrize(
    ("after", "ok"), [("0", True), ("3", True), ("3.01", False), ("-0.1", False)]
)
def test_stop_mail_after_is_bounded_0_to_3(vp, monkeypatch, after, ok):
    events = _stop_rig(vp, monkeypatch)
    args = _stop_args(vp, "6", f"--after={after}")
    if ok:
        assert vp.cmd_stop_mail(args) == 0
    else:
        monkeypatch.setattr(vp.P, "_mail_pid", lambda: pytest.fail("no pid read"))
        with pytest.raises(vp.P.Refuse, match="--after"):
            vp.cmd_stop_mail(args)
        assert not events


def test_vm_probe_selftest_ok(vp):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert vp.main(["selftest"]) == 0
    assert out.getvalue().splitlines()[-1].startswith("selftest: ok")


def test_no_prompting_form_of_an_api_in_the_probe():
    """A prompt in the clone waits for a person who is not there (D-10)."""
    banned = (
        "TrustedWithOptions",
        "kAXTrustedCheckOptionPrompt",
        "CGRequestScreenCaptureAccess",
        "CGRequestPostEventAccess",
        "CGRequestListenEventAccess",
        "requestAccess",
    )
    for f in (PROBE, PROBE.with_name("reply_gui_probe.py")):
        text = f.read_text("utf-8")
        for name in banned:
            assert name not in text, (f.name, name)
