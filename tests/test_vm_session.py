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
    st = {"disk": "OLD", "serving": ["OLD"], "steps": [], "line": (True, "/")}
    st["stamps"] = {"build1": "B1", "build2": "B2"}
    monkeypatch.setattr(ses, "installed_stamp", lambda vm: st["disk"])
    monkeypatch.setattr(
        ses,
        "build_stamp",
        lambda vm, p: st["stamps"]["build1" if "build1" in p else "build2"],
    )
    monkeypatch.setattr(ses, "open_log_count", lambda vm: 0)

    def line(vm, before, bound=90):
        st["steps"].append("line")
        return st["line"]

    monkeypatch.setattr(ses, "wait_open_line", line)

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
    assert install["steps"] == ["np", "stage", "open", "line"]


def test_ensure_installed_upgrades_another_build(install):
    install.update(disk="B2", serving=["B2", "B2", "B1"])  # build2 is not allowed
    assert ses.ensure_installed(vm_with_builds(), ("build1",)) == "build1"
    assert install["steps"] == ["np", "stage", "open", "line"]


def test_ensure_installed_waits_for_the_identity_and_gives_up(install, monkeypatch):
    install.update(disk="OLD", serving=["OLD"])
    clock = iter(range(0, 10_000, 100))
    monkeypatch.setattr(ses.time, "monotonic", lambda: next(clock))
    with pytest.raises(HarnessError, match="did not serve within 300 s"):
        ses.ensure_installed(vm_with_builds(), ("build1",))


def test_ensure_installed_needs_the_disk_and_the_daemon(install):
    install.update(disk="OLD", serving=["B1"])  # serving only: the disk is old
    assert ses.ensure_installed(vm_with_builds(), ("build1",)) == "build1"
    assert install["steps"] == ["np", "stage", "open", "line"]


def test_ensure_installed_reads_no_answer_as_not_serving(install):
    # disk only: no answer yet, before the open and in the wait after it
    install.update(disk="B1", serving=[None, None, "B1", "B1"])
    assert ses.ensure_installed(vm_with_builds(), ("build1",)) == "build1"
    assert install["steps"] == ["np", "stage", "open", "line"]
    assert install["serving"] == ["B1"]  # the wait read on past the empty answer


def test_ensure_installed_keeps_the_second_allowed_build(install):
    install.update(disk="B2", serving=["B2"])
    vm = vm_with_builds()
    assert ses.ensure_installed(vm, ("build1", "build2")) == "build2"
    assert install["steps"] == [] and vm.state["installed"] == "build2"


def test_ensure_installed_never_reads_empty_stamps_as_installed(install):
    install.update(disk="", serving=[None], stamps={"build1": "", "build2": ""})
    with pytest.raises(HarnessError, match="has no build stamp"):
        ses.ensure_installed(vm_with_builds(), ("build1",))
    assert install["steps"] == []


def test_ensure_installed_waits_for_its_own_open_line(install):
    install.update(disk="OLD", serving=["B1"], line=None)
    with pytest.raises(HarnessError, match="wrote no open log line"):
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
    "urls, why",
    [
        (["http://127.0.0.1:1/key?to=/health"], ses.WITHHELD_KEY),  # no redirect came
        (
            ["http://127.0.0.1:1/health", "http://127.0.0.1:1/key?to=/"],
            ses.WITHHELD_KEY,
        ),
        (["", ""], ses.WITHHELD_UNREAD),  # an unread URL fails closed
        (["", "http://127.0.0.1:1/key?to=/"], ses.WITHHELD_KEY),  # a key wins
    ],
)
def test_screenshot_with_a_key_keeps_no_file(shots, tmp_path, urls, why):
    shots["urls"] = list(urls)
    assert ses.screenshot(FakeVm(evidence=tmp_path / "ev"), "s1") == why
    assert not list((tmp_path / "ev").glob("*")) if (tmp_path / "ev").exists() else True


def test_screenshot_withholds_a_key_seen_before_the_capture_only(
    shots, tmp_path, monkeypatch
):
    # the key stays for the whole 10 s wait; the read after the capture is clean
    st = {"captured": False}

    def capture(name, path):
        st["captured"] = True
        Path(path).write_bytes(b"png")

    def url(self):
        return "http://127.0.0.1:1/health" if st["captured"] else "http://h/k?to=/"

    monkeypatch.setattr(vm_tart, "screenshot", capture)
    monkeypatch.setattr(drv.Driver, "safari_url", url)
    assert ses.screenshot(FakeVm(evidence=tmp_path / "ev"), "s1") == ses.WITHHELD_KEY
    assert not (tmp_path / "ev").exists() or not list((tmp_path / "ev").iterdir())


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
    line = "2026-12-10T10:00:00Z dashboard opened /health\n"
    # a line is there, but no line past `before`: the earlier open's line
    assert (
        ses.wait_open_line(FakeVm({"sh -c": done("4\n"), "tail": done(line)}), 4)
        is None
    )
    vm = FakeVm({"sh -c": done("5\n"), "tail": done(line)})
    assert ses.wait_open_line(vm, 4) == (True, "/health")


def test_open_log_last_reads_a_not_opened_line():
    line = "2026-12-10T10:00:00Z dashboard not opened /health\n"
    assert ses.open_log_last(FakeVm({"tail": done(line)})) == (False, "/health")
    assert ses.open_log_last(FakeVm({"tail": done("")})) is None


def test_look_is_no_reading_when_ssh_fails():
    assert ses.look(FakeVm({"sh -c": done("", rc=255)})) is None


@pytest.fixture
def clock(monkeypatch):
    """A fake clock: `sleep` and each scripted look move it on."""
    st = {"t": 0.0, "looks": [], "calls": 0, "sampled": []}

    def look(vm):
        st["calls"] += 1
        dt, seen = st["looks"].pop(0) if st["looks"] else (0, None)
        st["t"] += dt
        return seen

    def sleep(s):
        st["t"] += s

    monkeypatch.setattr(ses.time, "monotonic", lambda: st["t"])
    monkeypatch.setattr(ses.time, "sleep", sleep)
    monkeypatch.setattr(ses, "look", look)
    monkeypatch.setattr(ses, "shot", lambda vm, label: label)
    monkeypatch.setattr(ses, "_quiet", lambda vm, argv: st["sampled"].append(argv))
    return st


def test_watch_open_reads_a_failed_look_as_no_reading(clock):
    # seen, then only failed reads: the alert never reads as ended
    clock["looks"] = [(0, (10, False, "old")), (1, (11, True, "new"))]
    w = ses.watch_open(FakeVm(), "new", 0.0, 10, "m10")
    assert w.alert_seen and not w.alert_ended and w.start_s == 1.5  # 0.5 s poll + 1 s
    assert clock["calls"] <= 62  # the 30 s bound after the answer, at 0.5 s a poll
    assert clock["t"] < 40


def test_watch_open_ends_the_alert_only_after_it_was_seen(clock):
    clock["looks"] = [(0, (10, False, "old")), (1, (11, False, "new"))]
    w = ses.watch_open(FakeVm(), "new", 0.0, 10, "m10")
    assert (
        not w.alert_seen and not w.alert_ended and w.start_s == 1.5
    )  # 0.5 s poll + 1 s
    assert clock["calls"] == 2  # no alert: the answer ends the watch


def test_watch_open_samples_a_late_new_pid(clock):
    clock["looks"] = [
        (0, (10, False, "old")),
        (31, (11, False, "")),
        (5, (11, False, "new")),
    ]
    w = ses.watch_open(FakeVm(), "new", 0.0, 10, "m12", sample_to="/g/s.txt")
    assert w.sample_pid == 11
    assert clock["sampled"] == [
        ("sudo", "-n", "sample", "11", "10", "-file", "/g/s.txt")
    ]


@pytest.mark.parametrize(
    "looks",
    [
        [
            (0, (10, False, "old")),
            (20, (11, False, "")),
            (5, (11, False, "new")),
        ],  # early
        [
            (0, (10, False, "old")),
            (31, (10, False, "")),
            (5, (11, False, "new")),
        ],  # old pid
        [
            (0, (10, False, "old")),
            (31, (None, False, "")),
            (5, (11, False, "new")),
        ],  # none
        [(0, (10, False, "old")), (31, (11, False, "new"))],  # the answer came first
    ],
)
def test_watch_open_samples_nothing_else(clock, looks):
    clock["looks"] = list(looks)
    w = ses.watch_open(FakeVm(), "new", 0.0, 10, "m12", sample_to="/g/s.txt")
    assert w.sample_pid is None and clock["sampled"] == [] and w.start_s is not None


def test_daemon_runs_reads_the_launchd_count():
    vm = FakeVm({"id -u": done("501\n"), "launchctl": done("\truns = 3\n\tpid = 9\n")})
    assert ses.daemon_runs(vm) == 3
    with pytest.raises(HarnessError, match="run count"):
        ses.daemon_runs(
            FakeVm({"id -u": done("501\n"), "launchctl": done("\tpid = 9\n")})
        )


@pytest.mark.parametrize(
    "path, url, note",
    [
        ("s.png", "http://127.0.0.1:1/health", "s.png"),
        (None, "http://127.0.0.1:1/key?to=/health", ses.WITHHELD_KEY),
        (None, "", ses.WITHHELD_UNREAD),  # an osascript error is not a key
    ],
)
def test_shot_notes_what_it_kept(monkeypatch, tmp_path, path, url, note):
    vm = FakeVm(evidence=tmp_path)
    monkeypatch.setattr(
        ses, "screenshot", lambda vm, label: tmp_path / path if path else note
    )
    monkeypatch.setattr(drv.Driver, "safari_url", lambda self: url)
    assert ses.shot(vm, "m10-open-finder") == note
    assert (tmp_path / "screens/index.txt").read_text() == f"m10-open-finder: {note}\n"


@pytest.mark.parametrize(
    "urls", [["http://127.0.0.1:1/health"], ["http://127.0.0.1:1/key?to=/"]]
)
def test_screenshot_deletes_its_temporary_folder(shots, tmp_path, monkeypatch, urls):
    tmp = tmp_path / "t"
    monkeypatch.setattr(
        ses.tempfile, "mkdtemp", lambda prefix: (tmp.mkdir(), str(tmp))[1]
    )
    shots["urls"] = urls
    ses.screenshot(FakeVm(evidence=tmp_path / "ev"), "s1")
    assert not tmp.exists()


def test_shot_notes_the_reason_the_screenshot_acted_on(shots, tmp_path, monkeypatch):
    # every read of `screenshot` fails; a later read would show a clean URL
    st = {"captured": False, "after": 0}

    def capture(name, path):
        st["captured"] = True
        Path(path).write_bytes(b"png")

    def url(self):
        if not st["captured"]:
            return ""
        st["after"] += 1
        return "" if st["after"] == 1 else "http://127.0.0.1:1/health"

    monkeypatch.setattr(vm_tart, "screenshot", capture)
    monkeypatch.setattr(drv.Driver, "safari_url", url)
    assert ses.shot(FakeVm(evidence=tmp_path), "m10-dashboard") == ses.WITHHELD_UNREAD


@pytest.mark.parametrize("ok", [True, False])
def test_installed_shim_reads_a_start_failure_as_a_harness_error(monkeypatch, ok):
    import asyncio

    class FakeClient:
        def __init__(self, transport, init_timeout=None):
            assert init_timeout == ses.SHIM_INIT_S

        async def __aenter__(self):
            if not ok:  # FastMCP's text for an initialize that timed out
                raise RuntimeError("Client failed to connect: initialize timed out")
            return self

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(ses, "Client", FakeClient)

    async def enter():
        async with ses.installed_shim(FakeVm(), owned=None) as client:
            return client

    if ok:
        assert isinstance(asyncio.run(enter()), ses.GuardedClient)
    else:
        with pytest.raises(HarnessError, match="installed shim did not start"):
            asyncio.run(enter())


NO = (1, False, "")


@pytest.mark.parametrize(
    "looks, want",
    [
        ([(0, None), (16, NO)], False),  # a reading in the last 5 s
        ([(0, None), (0, None), (0, (1, True, ""))], True),
        ([(0, None)], HarnessError),  # ssh failed for the whole window
        ([(0, None), (0, NO), (0, None)], HarnessError),  # then 19 s of failed looks
        ([(0, NO), (14, NO)], HarnessError),  # the last reading 5.5 s before the end
        ([(0, NO), (15, NO)], False),
    ],
)
def test_alert_after_open_needs_a_reading(clock, monkeypatch, looks, want):
    from tests.device.vm import test_20_dock_spotlight as t20

    monkeypatch.setattr(t20, "look", ses.look)  # the clock's scripted look
    clock["looks"] = list(looks)
    if want is HarnessError:
        with pytest.raises(HarnessError, match="no reading"):
            t20.alert_after_open(FakeVm())
    else:
        assert t20.alert_after_open(FakeVm()) is want


@pytest.mark.parametrize(
    "late, count",
    [
        ([(31, None), (0.5, None)], 0),  # a failed look: no sample could begin
        ([(31, (10, False, "")), (0.5, (None, False, ""))], 0),  # old pid, none
        ([(20, (11, False, "")), (5, (11, False, ""))], 0),  # a new pid before 30 s
        ([(31, (11, False, ""))], 1),
        ([(31, (10, False, "")), (0.5, (11, False, "")), (0.5, (12, False, ""))], 2),
    ],
)
def test_watch_open_counts_the_late_polls_that_saw_a_new_pid(clock, late, count):
    clock["looks"] = [(0, (10, False, "old")), *late, (1, (11, False, "new"))]
    w = ses.watch_open(FakeVm(), "new", 0.0, 10, "m10")
    assert w.late_polls == count and w.start_s is not None


def test_watch_open_answer_in_the_first_late_poll_counts_none(clock):
    clock["looks"] = [(0, (10, False, "old")), (31, (11, False, "new"))]
    w = ses.watch_open(FakeVm(), "new", 0.0, 10, "m10")
    assert w.late_polls == 0 and w.start_s > 30
