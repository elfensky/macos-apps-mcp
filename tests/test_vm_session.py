"""The VM scaffold with fakes (Phase 05.13, plan 04 review): the gate, the session
start, ensure_installed, the screenshot rule, the probe runner and the driver's
Apple-event targets. Hermetic: no VM, no ssh, no daemon."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from scripts import vm_tart
from scripts.vm_tart import HarnessError
from tests.device.vm import driver as drv
from tests.device.vm import probe_run
from tests.device.vm import session as ses

CLONE = "mcp-dev-20261210-120000"
DEST = "admin@192.0.2.10"


def done(out: str = "", rc: int = 0, err: str = "") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess([], rc, out, err)


class FakeVm(ses.VmSession):
    """Every guest command goes through `sh`; `answers` maps a command prefix (the
    joined words) to the result."""

    def __init__(self, answers=None, **kw):
        super().__init__(dest=DEST, name=CLONE, evidence=kw.pop("evidence", Path("/x")))
        self.home = "/guest/home"
        self.manifest = {"driver": "ssh"}
        self.answers = answers or {}
        self.calls: list[tuple[str, ...]] = []
        for k, v in kw.items():
            setattr(self, k, v)

    def sh(self, *cmd, timeout=120):
        self.calls.append(cmd)
        line = " ".join(cmd)
        for prefix, result in self.answers.items():
            if line.startswith(prefix):
                return result(cmd) if callable(result) else result
        return done()


# --- the gate (D-10, D-13, D-38) --------------------------------------------


def env(**kw):
    base = {
        "MACOS_APPS_VM": "1",
        "MACOS_APPS_DEVICE_SSH": DEST,
        "MACOS_APPS_VM_NAME": CLONE,
    }
    return {k: v for k, v in {**base, **kw}.items() if v is not None}


@pytest.fixture
def dest_of(monkeypatch):
    monkeypatch.setattr(vm_tart, "dest_of", lambda name: DEST)


def test_gate_skips_without_the_vm_switch(dest_of):
    for value in (None, "0", "true"):
        with pytest.raises(pytest.skip.Exception, match="skip unless"):
            ses.vm_gate(env(MACOS_APPS_VM=value))


def test_gate_needs_an_ssh_destination(monkeypatch):
    def no_tart(name):
        raise AssertionError("the gate asked tart before it checked the ssh name")

    monkeypatch.setattr(vm_tart, "dest_of", no_tart)
    for value in (None, ""):
        with pytest.raises(HarnessError, match="never acts on the Mac"):
            ses.vm_gate(env(MACOS_APPS_DEVICE_SSH=value))


def test_gate_refuses_a_name_that_is_not_a_clone(dest_of):
    for name in (vm_tart.GOLDEN, vm_tart.PRE_SITTING, "MCP-GOLDEN", "", None):
        with pytest.raises(HarnessError, match="clone"):
            ses.vm_gate(env(MACOS_APPS_VM_NAME=name))


def test_gate_ties_the_ssh_destination_to_the_clone(monkeypatch):
    monkeypatch.setattr(vm_tart, "dest_of", lambda name: "admin@192.0.2.99")
    with pytest.raises(HarnessError, match="not the address"):
        ses.vm_gate(env())


def test_gate_passes_a_running_clone(dest_of):
    assert ses.vm_gate(env()) is None


# --- the session start (D-53, D-55) -------------------------------------------------


@pytest.fixture
def start_fakes(monkeypatch):
    monkeypatch.setattr(vm_tart, "read_manifest", lambda dest: {"driver": "ssh"})
    monkeypatch.setattr(vm_tart, "start_apps", lambda dest: None)
    monkeypatch.setattr(
        vm_tart, "doctor", lambda dest, bound: {"summary": "all 12 surfaces OK"}
    )
    monkeypatch.setattr(ses.VmSession, "push", lambda self, src, name: None)
    accounts = {"text": "test" + "@vm.test, sig" + "@vm.test"}
    monkeypatch.setattr(
        drv.Driver, "osascript", lambda self, s, timeout=60: accounts["text"]
    )
    return accounts


GOOD_POSTFIX = {
    "pwd": done("/guest/home\n"),
    "/usr/sbin/postconf -h relayhost": done("\n"),
    "/usr/sbin/postconf -h default_transport": done("error:no outbound mail\n"),
    "sudo -n lsof": done("master 1 root 13u IPv4 0x1 0t0 TCP 127.0.0.1:25 (LISTEN)\n"),
}


def test_session_start_passes_a_clean_clone(start_fakes):
    vm = FakeVm(dict(GOOD_POSTFIX))
    assert vm.start() is vm and vm.home == "/guest/home"


@pytest.mark.parametrize(
    "key, value, why",
    [
        (
            "/usr/sbin/postconf -h relayhost",
            done("[smtp.example.invalid]\n"),
            "relayhost",
        ),
        (
            "/usr/sbin/postconf -h default_transport",
            done("smtp\n"),
            "default_transport",
        ),
        ("sudo -n lsof", done("m 1 r 13u IPv4 0 TCP *:25 (LISTEN)\n"), "non-loopback"),
        ("sudo -n lsof", done(""), "no listener"),
    ],
)
def test_session_start_refuses_a_postfix_with_a_route_out(start_fakes, key, value, why):
    vm = FakeVm({**GOOD_POSTFIX, key: value})
    with pytest.raises(HarnessError, match=why):
        vm.start()


def test_session_start_refuses_a_mail_account_off_test(start_fakes):
    for text in ("test" + "@vm.test, me" + "@example.com", ""):
        start_fakes["text"] = text
        with pytest.raises(HarnessError, match=".test domain"):
            FakeVm(dict(GOOD_POSTFIX)).start()


def test_session_must_runs_through_sh():
    vm = FakeVm({"false": done(rc=1)})
    with pytest.raises(HarnessError, match="exited 1"):
        vm.must("false")
    assert vm.calls == [("false",)]


# --- ensure_installed --------------------------------------------------------------


@pytest.fixture
def install(monkeypatch):
    """The stamps on disk and the serving stamp; records the upgrade steps."""
    st = {"disk": "OLD", "serving": ["OLD"], "steps": []}
    monkeypatch.setattr(ses, "installed_stamp", lambda vm: st["disk"])
    monkeypatch.setattr(
        ses, "build_stamp", lambda vm, p: "B1" if "build1" in p else "B2"
    )

    def ident(vm):
        value = st["serving"][0] if len(st["serving"]) == 1 else st["serving"].pop(0)
        if value is None:
            raise vm_tart.NoIdentityRoute("no route")
        return {"build": value}

    monkeypatch.setattr(ses, "identity", ident)
    monkeypatch.setattr(ses, "no_probe_running", lambda vm: st["steps"].append("np"))
    monkeypatch.setattr(ses, "stage_app", lambda vm, p: st["steps"].append("stage"))
    monkeypatch.setattr(
        drv.Driver, "finder_open", lambda self, p: st["steps"].append("open")
    )
    monkeypatch.setattr(ses.time, "sleep", lambda s: None)
    return st


def vm_with_builds():
    return FakeVm(build1="/share/build1/a.app", build2="/share/build2/a.app")


def test_ensure_installed_keeps_a_build_that_is_on_disk_and_serving(install):
    install.update(disk="B1", serving=["B1"])
    assert ses.ensure_installed(vm_with_builds(), ("build1",)) == "build1"
    assert install["steps"] == []


def test_ensure_installed_upgrades_when_the_disk_build_is_not_serving(install):
    install.update(disk="B1", serving=["OLD", None, "B1"])
    assert ses.ensure_installed(vm_with_builds(), ("build1",)) == "build1"
    assert install["steps"] == ["np", "stage", "open"]


def test_ensure_installed_upgrades_another_build(install):
    install.update(disk="B2", serving=["B2", "B2", "B1"])  # build2 is not allowed
    assert ses.ensure_installed(vm_with_builds(), ("build1",)) == "build1"
    assert install["steps"] == ["np", "stage", "open"]


def test_ensure_installed_waits_for_the_identity_and_gives_up(install, monkeypatch):
    install.update(disk="OLD", serving=["OLD"])
    clock = iter(range(0, 10_000, 100))
    monkeypatch.setattr(ses.time, "monotonic", lambda: next(clock))
    with pytest.raises(HarnessError, match="did not serve within 300 s"):
        ses.ensure_installed(vm_with_builds(), ("build1",))


# --- the screenshot rule (D-54) -----------------------------------------------------


@pytest.fixture
def shots(monkeypatch, tmp_path):
    st = {"urls": [], "fail": False}

    def capture(name, path):
        if st["fail"]:
            Path(path).write_bytes(b"partial")
            raise HarnessError("screencapture failed")
        Path(path).write_bytes(b"png")

    monkeypatch.setattr(vm_tart, "screenshot", capture)

    def url(self):  # the last URL stays: Safari shows it until it changes
        urls = st["urls"]
        return (urls.pop(0) if len(urls) > 1 else urls[0]) if urls else None

    monkeypatch.setattr(drv.Driver, "safari_url", url)
    clock = iter(range(0, 10_000))
    monkeypatch.setattr(ses.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(ses.time, "sleep", lambda s: None)
    return st


def test_screenshot_with_no_key_lands_in_the_evidence(shots, tmp_path):
    shots["urls"] = ["http://127.0.0.1:1/health", "http://127.0.0.1:1/health"]
    path = ses.screenshot(FakeVm(evidence=tmp_path / "ev"), "s1")
    assert path == tmp_path / "ev" / "s1.png" and path.read_bytes() == b"png"


@pytest.mark.parametrize(
    "urls",
    [
        ["http://127.0.0.1:1/key?to=/health"],  # the redirect never came
        ["http://127.0.0.1:1/health", "http://127.0.0.1:1/key?to=/health"],  # key after
        ["", ""],  # an unread URL fails closed
    ],
)
def test_screenshot_with_a_key_keeps_no_file(shots, tmp_path, urls):
    shots["urls"] = list(urls)
    assert ses.screenshot(FakeVm(evidence=tmp_path / "ev"), "s1") is None
    assert not list((tmp_path / "ev").glob("*")) if (tmp_path / "ev").exists() else True


def test_a_failed_capture_leaves_nothing_in_the_evidence(shots, tmp_path):
    shots["fail"] = True
    with pytest.raises(HarnessError):
        ses.screenshot(FakeVm(evidence=tmp_path / "ev"), "s1")
    assert not (tmp_path / "ev").exists() or not list((tmp_path / "ev").iterdir())


# --- the probe runner ---------------------------------------------------------------


def probe_vm(text: str, err: str = "", rc: int = 0, open_result=None):
    return FakeVm(
        {
            "open": open_result or done(rc=rc),
            "cat /guest/home/acceptance/probe-out/x-": lambda cmd: (
                done(err) if cmd[-1].endswith(".err") else done(text)
            ),
        }
    )


def test_probe_parses_its_lines():
    out = probe_run.probe(probe_vm("ax-selftest: trusted=yes read=match\n"), "x")
    assert out["trusted"] == "yes" and out["ax-selftest"] == "trusted=yes read=match"


@pytest.mark.parametrize(
    "text, err, why",
    [
        ("error: RuntimeError (-1743)\n", "", "error: RuntimeError"),
        ("refused: Accessibility is off for this process\n", "", "refused:"),
        ("open-reply: FAIL no binding, new window ids=0\n", "", "FAIL"),
        ("", "", "printed nothing"),
        (
            "hand-hash: result found=0\n",
            "Traceback (most recent call last):\n",
            "stderr",
        ),
    ],
)
def test_probe_turns_a_bad_run_into_a_harness_error(text, err, why):
    with pytest.raises(HarnessError, match=re.escape(why)):
        probe_run.probe(probe_vm(text, err), "x")


def test_probe_reports_a_timeout_and_keeps_another_ssh_reason():
    def slow(cmd):
        raise HarnessError("ssh did not finish in 120 s")

    vm = probe_vm("", open_result=None)
    vm.answers["open"] = slow
    with pytest.raises(HarnessError, match="probe x did not finish in 120 s"):
        probe_run.probe(vm, "x")
    assert any(c[0] == "pkill" for c in vm.calls)

    def key(cmd):
        raise HarnessError("the ssh host key changed: run ssh-keygen -R 192.0.2.10")

    vm.answers["open"] = key
    with pytest.raises(HarnessError, match="host key"):
        probe_run.probe(vm, "x")


def test_no_probe_running_refuses_a_live_probe():
    with pytest.raises(HarnessError, match="probe process"):
        probe_run.no_probe_running(FakeVm({"pgrep": done("123\n")}))
    probe_run.no_probe_running(FakeVm({"pgrep": done(rc=1)}))


# --- the driver: Apple events only to the five driven apps --------------------------


def scripts_sent(vm) -> list[str]:
    return [c[2] for c in vm.calls if c[:2] == ("osascript", "-e")]


def targets(script: str) -> set[str]:
    return set(re.findall(r'tell application id "([^"]+)"', script))


def test_driver_sends_apple_events_only_to_the_driven_apps():
    vm = FakeVm()
    d = drv.Driver(vm)
    d.finder_open("/Applications/macos-apps-mcp.app")
    d.dock_click("macos-apps-mcp")
    d.spotlight_open("macos-apps-mcp")
    d.focus("com.apple.Notes")
    d.quit("com.apple.Notes")
    d.quit("com.apple.mail")
    d.safari_url()
    d.textedit_new("made-up text")
    sent = scripts_sent(vm)
    assert sent and all(targets(s) for s in sent)
    assert set().union(*map(targets, sent)) <= set(drv.DRIVEN)
    assert set(drv.DRIVEN) == {
        "com.apple.systemevents",
        "com.apple.finder",
        "com.apple.Safari",
        "com.apple.mail",
        "com.apple.TextEdit",
    }


def test_focus_goes_through_system_events():
    vm = FakeVm()
    drv.Driver(vm).focus("com.apple.Notes")
    assert [targets(s) for s in scripts_sent(vm)] == [{"com.apple.systemevents"}]


def test_safari_url_reads_an_error_as_an_empty_url():
    assert (
        drv.Driver(FakeVm({"osascript": done(rc=1, err="(-1743)")})).safari_url() == ""
    )
    assert drv.Driver(FakeVm({"osascript": done("-\n")})).safari_url() is None


# --- the reads of an open (plan 05) -------------------------------------------


def test_look_reads_the_pid_the_alert_and_the_build():
    out = '\tpid = 812\nalert\n{"version": "0.17.0", "build": "ad64a42 T"}\n'
    vm = FakeVm({"sh -c": done(out)})
    assert ses.look(vm) == (812, True, "ad64a42 T")
    assert ses.look(FakeVm({"sh -c": done("\n")})) == (None, False, "")
    script = vm.calls[0][2]
    assert "aler[t]" in script and "display alert" not in script  # not the shell


def test_watch_open_sees_the_restart_the_alert_and_the_answer(monkeypatch):
    looks = iter(
        [(10, False, "old"), (None, True, ""), (11, True, ""), (11, True, "new")]
        + [(11, False, "new")] * 3
    )
    monkeypatch.setattr(ses, "look", lambda vm: next(looks))
    monkeypatch.setattr(ses, "shot", lambda vm, label: label)
    monkeypatch.setattr(ses.time, "sleep", lambda s: None)
    w = ses.watch_open(FakeVm(), "new", ses.time.monotonic(), 10, "m10")
    assert w.pids == [10, 11] and w.start_s is not None
    assert w.alert_seen and w.alert_ended and w.sample_pid is None


def test_wait_open_line_is_none_when_no_line_comes(monkeypatch):
    clock = iter(range(0, 1000, 50))
    monkeypatch.setattr(ses.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(ses.time, "sleep", lambda s: None)
    assert ses.wait_open_line(FakeVm({"sh -c": done("4\n")}), 4) is None
    line = "2026-12-10T10:00:00Z dashboard opened /health\n"
    vm = FakeVm({"sh -c": done("5\n"), "tail": done(line)})
    assert ses.wait_open_line(vm, 4) == (True, "/health")
