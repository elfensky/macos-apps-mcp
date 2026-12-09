"""The golden image script: steps, order, rules and fixtures, against a fake guest."""

import email
import json
import plistlib
import re
import subprocess
import tarfile
from pathlib import Path

import pytest

from scripts import vm_golden as vg
from scripts import vm_tart

APPLE_POSTFIX = plistlib.dumps(
    {
        "Label": "com.apple.postfix.master",
        "ProgramArguments": ["/usr/libexec/postfix/master", "-e", "60"],
        "QueueDirectories": ["/var/spool/postfix/maildrop"],
    }
).decode()


@pytest.fixture(autouse=True)
def _acceptance_root(tmp_path, monkeypatch):
    monkeypatch.setattr(vm_tart, "ACCEPTANCE_ROOT", tmp_path / "acceptance")


class FakeGuest:
    """A guest that remembers files and the postfix settings it was given."""

    def __init__(self, ctx, bulk=0):
        self.ctx = ctx
        self.fs: dict[str, str] = {}
        self.pc: dict[str, str] = {}
        self.writes: list[tuple] = []
        self.bulk = bulk
        self.dest = "fake"
        named = [{"id": "1", "name": vg.TEST_CONTAINER}]
        self.tools = {"reminder_lists": named}
        self.ek = "exists"
        self.fail_on: list[str] = []  # a `do` whose text holds one of these raises
        loop = "master 1 root 12u IPv4 0t0 TCP 127.0.0.1:{} (LISTEN)"
        self.lsof = {25: loop.format(25), 143: loop.format(143)}
        self.stop_ok = True
        self.quit_fails = False
        self.mail_before = ""
        self.mail_after = ""
        self.mail_read = "1"

    def has(self, path):
        return path in self.fs

    def text(self, path):
        value = self.fs.get(path)
        return None if value is None else value.strip()

    def out(self, *cmd, timeout=60):
        if cmd[:3] == ("sudo", "-n", "lsof"):
            return self.lsof[int(cmd[4].split(":")[1])]
        if cmd[0] == "sh" and "pgrep" in cmd[-1]:
            return "" if self.stop_ok else None
        if cmd[:2] == ("defaults", "export"):
            return self.mail_after
        if cmd[:3] == ("defaults", "read", "com.apple.mail"):
            return self.mail_read
        if cmd[0] == "osascript" and self.quit_fails:
            raise vm_tart.HarnessError("ssh timed out")
        if cmd[0] == "sh" and "grep -l -F" in cmd[-1]:
            wanted = re.search(r'-F "([^"]+)"', cmd[-1])[1]
            inbox = (v for k, v in self.fs.items() if "/cur/" in k or "/new/" in k)
            return "hit" if any(wanted in v for v in inbox) else ""
        if cmd[0] == "/usr/sbin/postconf":
            return self.pc.get(cmd[-1], "")
        if cmd[0] == "spctl":
            return "assessments enabled"
        if cmd[0] == "defaults":
            return "0"
        if cmd[0] == "pmset":
            return " displaysleep 0\n sleep 0"
        if cmd[0] == "sw_vers":
            return "27.2.1"
        if cmd[0] == "sh" and "wc -l" in cmd[-1]:
            return str(self.bulk)
        return ""  # nc, launchctl print, lsof: success with no output

    def do(self, *cmd, timeout=120):
        self.writes.append(cmd)
        if any(word in " ".join(cmd) for word in self.fail_on):
            raise vm_tart.HarnessError("a guest command failed")
        if cmd[:2] == ("defaults", "export"):
            self.fs[cmd[3]] = self.mail_before
        if cmd[0] == "shasum":
            return f"{self.ctx.kit_sha}  kit"
        if cmd[0] == "plutil":
            return APPLE_POSTFIX
        if "/usr/sbin/postmap" in cmd:
            self.fs[vg.VMAILBOX + ".db"] = "db"
        if "/usr/sbin/postconf" in cmd:
            key, _, value = cmd[-1].partition("=")
            self.pc[key] = value
        if cmd[0] == "tar" and cmd[1] == "-xf":
            name = cmd[2].rsplit("/", 1)[-1]
            with tarfile.open(self.ctx.stage / name) as tar:
                self.bulk += len(tar.getnames())
        return ""

    def put(self, path, text, sudo=False, mode="644"):
        self.writes.append(("put", path))
        self.fs[path] = text

    def eventkit(self, home, code):
        return self.ek

    def tool(self, name, args=None, bound=60):
        if name.startswith("create"):
            self.writes.append(("tool", name))
        return self.tools[name]


@pytest.fixture
def ctx(tmp_path):
    stage = tmp_path / "stage"
    stage.mkdir()
    return vg.Ctx("mcp-dev-x", "/guest/home", "501", "20", stage, "ab" * 32, "2.4.5_1")


def kept_lines(capsys):
    return [ln for ln in capsys.readouterr().out.splitlines() if ln]


def test_vm_golden_order_check_shutdown_export(tmp_path):
    class Ops:
        def __init__(self, ok):
            self.ok, self.calls = ok, []

        def __getattr__(self, name):
            def call(*args):
                self.calls.append(name)
                return self.ok if name == "check" else None

            return call

    good, bad = Ops(True), Ops(False)
    assert vg.maintain(good, tmp_path) == 0
    assert [c for c in good.calls if c in ("check", "shutdown", "backup")] == [
        "check",
        "shutdown",
        "backup",
    ]
    assert vg.maintain(bad, tmp_path) == 1
    assert [c for c in bad.calls if c in ("check", "shutdown", "backup")] == [
        "check",
        "shutdown",
    ]


def test_vm_golden_setup_steps_report_kept(ctx, capsys):
    g = FakeGuest(ctx, bulk=ctx.bulk)
    vg.setup(g, ctx, scripted_only=True)
    first = kept_lines(capsys)
    assert any(ln.endswith(": done") for ln in first)
    g.writes.clear()
    vg.setup(g, ctx, scripted_only=True)
    second = kept_lines(capsys)
    names = [s.name for s in vg.steps(ctx) if not s.sitting]
    assert second == [f"{n}: kept" for n in names]
    # the only call of a kept run is the folder the script always makes
    assert all(w[0] == "mkdir" for w in g.writes), g.writes


def test_vm_golden_postfix_asserts():
    ok = "error:no outbound mail from the test VM"
    assert vg.postfix_problem("", ok, ["127.0.0.1:25"]) is None
    assert vg.postfix_problem("", ok, ["[::1]:25"]) is None
    assert "relayhost" in vg.postfix_problem("relay.invalid", ok, [])
    assert "error:" in vg.postfix_problem("", "smtp", [])
    assert "non-loopback" in vg.postfix_problem("", ok, ["*:25"])
    assert "non-loopback" in vg.postfix_problem("", ok, ["127.0.0.1:25", "0.0.0.0:25"])
    lsof = "master 1 root 12u IPv4 0t0 TCP 127.0.0.1:25 (LISTEN)"
    assert vg.listeners_of(lsof, 25) == ["127.0.0.1:25"]


def test_vm_golden_fixtures_are_made_up():
    found = []
    for path in vg.FIXTURES.iterdir():
        found += re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+", path.read_text())
    assert found
    assert all(addr.endswith("@vm.test") for addr in found)
    lines = (vg.FIXTURES / "signature-original.eml").read_text().splitlines()
    assert [ln for ln in lines if ln][-1] == vg.SIGNATURE_TEXT[-1]
    users = (vg.FIXTURES / "users").read_text()
    for token in ("{{HOME}}", "{{UID}}", "{{GID}}"):
        assert token in users
    assert not re.search(r":/", users)  # no absolute path: home is a token


def test_vm_golden_bulk_option(ctx, capsys):
    g = FakeGuest(ctx, bulk=3000)
    ctx.bulk = 6000
    vg.setup(g, ctx, scripted_only=True)
    assert "bulk: done" in kept_lines(capsys)
    assert g.bulk == 6000  # 3000 more, no more
    vg.setup(g, ctx, scripted_only=True)
    assert "bulk: kept" in kept_lines(capsys)


def test_vm_golden_bulk_messages():
    msg = email.message_from_bytes(vg.bulk_message(7))
    assert msg["From"].endswith("<test@vm.test>")
    assert msg["To"].endswith("<test@vm.test>")
    assert msg["Message-ID"] == "<vmbulk-7@vm.test>"
    assert "Made-up test text" in msg.get_payload()


def test_vm_golden_backups_keep_two(tmp_path):
    for stamp in ("20261201-100000", "20261202-100000", "20261203-100000"):
        (tmp_path / f"mcp-golden-{stamp}.tvm").write_text("x")
    gone = vg.prune_backups(tmp_path)
    assert gone == ["mcp-golden-20261201-100000.tvm"]
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "mcp-golden-20261202-100000.tvm",
        "mcp-golden-20261203-100000.tvm",
    ]


def test_vm_golden_prompt_count():
    tcc = "2026-12-09 10:00:00.1 Df tccd[88:1] [com.apple.TCC:access] "
    two = f"{tcc}AUTHREQ_PROMPTING a\nother line\n{tcc}AUTHREQ_PROMPTING b\n"
    assert vg.prompt_count(two) == 2
    assert vg.prompt_count(f"{tcc}AUTHREQ_ATTRIBUTION x\n{tcc}AUTHREQ_RESULT y\n") == 0
    assert vg.prompt_count("nothing about permissions here\n") is None
    assert vg.prompt_count("") is None


def test_vm_golden_next_lines_name_the_item():
    ssh = vg.next_text("driver")
    assert "/usr/libexec/sshd-keygen-wrapper" in ssh
    assert "Cmd-Shift-G" in ssh
    terminal = vg.next_text("driver", route="terminal")
    assert "Utilities" in terminal
    assert "Terminal" in terminal
    for target in vg.AUTOMATION_TARGETS:
        assert target in ssh
        assert target in terminal
    assert "Calendar" not in ssh
    assert "Calendar" in vg.next_text("driver", calendar=True)


def test_vm_golden_postfix_plist_is_always_on():
    spec = plistlib.loads(vg.postfix_plist(APPLE_POSTFIX.encode()).encode())
    assert spec["Label"] == "test.vm.postfix"
    assert "-e" not in spec["ProgramArguments"]
    assert "QueueDirectories" not in spec
    assert spec["RunAtLoad"] is True
    assert spec["KeepAlive"] is True


def test_vm_golden_image_check_flags_a_relay(ctx, capsys):
    g = FakeGuest(ctx, bulk=ctx.bulk)
    vg.setup(g, ctx, scripted_only=True)
    capsys.readouterr()
    assert vg.run_check(g, ctx, scripted_only=True) == 0
    assert capsys.readouterr().out.strip() == "image-check: ok"
    g.pc["relayhost"] = "relay.invalid"
    assert vg.run_check(g, ctx, scripted_only=True) == 1
    assert capsys.readouterr().out.startswith("image-check: failed: ")


# --- the fix round: each test pins a rule that a mutation once broke -----------


class RecOps:
    """Records the calls of `maintain`; `fail` names the call that raises."""

    def __init__(self, ok=True, clean=None, fail=None):
        self.ok, self.clean, self.fail, self.calls = ok, clean, fail, []

    def __getattr__(self, name):
        def call(*args):
            self.calls.append(name)
            if name == self.fail:
                raise RuntimeError(name)
            if name == "check":
                return self.ok
            return self.clean if name == "shutdown" else None

        return call


@pytest.mark.parametrize("fail", ["boot", "install", "setup", "check"])
def test_maintain_shuts_down_after_any_failure(tmp_path, fail):
    ops = RecOps(fail=fail)
    with pytest.raises(RuntimeError):
        vg.maintain(ops, tmp_path)
    assert "shutdown" in ops.calls
    assert "backup" not in ops.calls


def test_maintain_does_not_export_after_a_forced_shutdown(tmp_path):
    ops = RecOps(clean=False)
    assert vg.maintain(ops, tmp_path) == 1
    assert "backup" not in ops.calls


def shutdown_world(monkeypatch, states, rc=0):
    stops, sleeps = [], []
    feed = iter(states)
    monkeypatch.setattr(vg, "golden_state", lambda: next(feed, "running"))
    monkeypatch.setattr(
        vm_tart, "sh", lambda *a, **k: subprocess.CompletedProcess(a, rc, "", "")
    )
    monkeypatch.setattr(vm_tart, "stop", stops.append)
    monkeypatch.setattr(vg.time, "sleep", sleeps.append)
    return stops, sleeps


def test_shutdown_is_clean_when_the_vm_stops_by_itself(monkeypatch):
    stops, _ = shutdown_world(monkeypatch, ["running", "stopped"])
    assert vg.shutdown("x") is True
    assert stops == []


def test_shutdown_forces_a_stop_only_after_the_wait_and_says_so(monkeypatch):
    stops, sleeps = shutdown_world(monkeypatch, [])
    assert vg.shutdown("x") is False
    assert stops == [vm_tart.GOLDEN]
    assert len(sleeps) == 30


def test_shutdown_command_failure_is_not_clean(monkeypatch):
    stops, _ = shutdown_world(monkeypatch, ["stopped"], rc=1)
    assert vg.shutdown("x") is False
    assert stops == [vm_tart.GOLDEN]


def test_backup_removes_a_partial_export_and_prune_ignores_odd_names(
    tmp_path, monkeypatch
):
    def failing(*args, timeout=120):
        Path(args[2]).write_text("partial")
        return subprocess.CompletedProcess(args, 1, "", "")

    monkeypatch.setattr(vm_tart, "tart", failing)
    with pytest.raises(vm_tart.HarnessError):
        vg.backup()
    assert list((vm_tart.ACCEPTANCE_ROOT / "golden-backup").iterdir()) == []
    (tmp_path / "mcp-golden-old.tvm").write_text("x")
    for stamp in ("20261201-100000", "20261202-100000", "20261203-100000"):
        (tmp_path / f"mcp-golden-{stamp}.tvm").write_text("x")
    vg.prune_backups(tmp_path)
    assert (tmp_path / "mcp-golden-old.tvm").exists()


def test_manifest_write_keeps_the_sitting_fields(ctx):
    g = FakeGuest(ctx)
    sitting = {
        "driver": "ssh",
        "quote_key": "K",
        "quote_on": True,
        "quote_off": False,
        "sitting": "t",
        "slow_call_s": 5.0,
    }
    g.fs[vm_tart.MANIFEST] = json.dumps(sitting)
    vg.write_manifest(g, image=vm_tart.GOLDEN)
    have = json.loads(g.fs[vm_tart.MANIFEST])
    assert {k: have[k] for k in sitting} == sitting
    assert have["image"] == vm_tart.GOLDEN


def test_manifest_read_fails_closed_on_an_ssh_failure(monkeypatch):
    monkeypatch.setattr(
        vm_tart, "sh", lambda *a, **k: subprocess.CompletedProcess(a, 255, "", "")
    )
    with pytest.raises(vm_tart.HarnessError):
        vg.read_manifest(vg.Guest("x"))


def test_manifest_missing_counts_false_as_set():
    keys = ("quote_off", "quote_on", "driver")
    assert (
        vg.manifest_missing({"quote_off": False, "quote_on": 0, "driver": "ssh"}, keys)
        == []
    )
    assert vg.manifest_missing({"quote_off": None, "driver": ""}, keys) == list(keys)


@pytest.mark.parametrize(
    ("was", "now", "expected"),
    [
        (None, False, (True, False)),
        (True, False, (True, False)),
        (1, 0, (1, 0)),
        (None, 0, None),
        ("x", "y", None),
    ],
)
def test_quote_values_never_store_the_off_value_as_on(was, now, expected):
    assert vg.quote_values(was, now) == expected


def test_image_check_needs_a_loopback_listener_on_each_port(ctx, capsys):
    g = FakeGuest(ctx, bulk=ctx.bulk)
    vg.setup(g, ctx, scripted_only=True)
    capsys.readouterr()
    assert vg.check_problems(g, ctx, scripted_only=True) == []
    g.lsof[143] = "dovecot 1 root 9u IPv4 0t0 TCP *:143 (LISTEN)"
    assert vg.check_problems(g, ctx, scripted_only=True) == [
        "dovecot listens on a non-loopback address"
    ]
    g.lsof[143] = ""
    assert "dovecot has no listener" in vg.check_problems(g, ctx, scripted_only=True)[0]
    g.lsof[143] = "x TCP 127.0.0.1:143 (LISTEN)"
    g.lsof[25] = ""
    assert "no listener" in vg.check_problems(g, ctx, scripted_only=True)[0]


def test_calendar_that_was_not_made_is_not_reported_done(ctx, capsys):
    g = FakeGuest(ctx, bulk=ctx.bulk)
    g.ek = "failed"
    vg.setup(g, ctx, scripted_only=True)
    lines = kept_lines(capsys)
    assert "calendar: needs the driver" in lines
    assert "calendar: done" not in lines


def test_seed_check_follows_the_message_id_not_the_file_name(ctx, capsys):
    g = FakeGuest(ctx, bulk=ctx.bulk)
    vg.setup(g, ctx, scripted_only=True)
    capsys.readouterr()
    old = vg._original_paths(ctx)[0]
    g.fs[old + "R"] = g.fs.pop(old)  # Dovecot renamed the flags
    vg.setup(g, ctx, scripted_only=True)
    assert "seed: kept" in kept_lines(capsys)


def make_ops(ctx, g, monkeypatch):
    ops = vg.Ops()
    ops.dest, ops.g, ops.c = "fake", g, ctx
    monkeypatch.setattr(vg, "driver_run", lambda *a, **k: (True, ""))
    monkeypatch.setattr(vm_tart, "_wait_daemon", lambda dest: None)
    return ops


def app_folder(tmp_path, stamp="abc1234 2026-12-09T00:00:00Z"):
    app = tmp_path / "macos-apps-mcp.app"
    folder = app / "Contents/lib/python3.14/site-packages/macos_apps_mcp"
    folder.mkdir(parents=True)
    (folder / "build_stamp").write_text(stamp)
    return app


def test_install_stages_without_quarantine_after_stopping_the_agent(
    ctx, tmp_path, monkeypatch
):
    g = FakeGuest(ctx)
    staged = []
    monkeypatch.setattr(vg, "_copy_app", lambda src, dst: staged.append(dst))
    app = app_folder(tmp_path)
    ops = make_ops(ctx, g, monkeypatch)
    real_do = g.do

    def do(*cmd, **kw):
        if cmd[:2] == ("ditto", "--noqtn"):
            g.fs[vg.BUILD_STAMP] = vg.stamp_of(app)
        return real_do(*cmd, **kw)

    g.do = do
    ops.install(app)
    assert staged == [ctx.stage / "macos-apps-mcp.app"]
    verbs = [w[:2] for w in g.writes]
    assert ("ditto", "--noqtn") in verbs
    assert verbs.index(("sudo", "-n")) < verbs.index(("ditto", "--noqtn"))


def test_install_keeps_a_matching_build(ctx, tmp_path, monkeypatch, capsys):
    g = FakeGuest(ctx)
    app = app_folder(tmp_path)
    g.fs[vg.BUILD_STAMP] = vg.stamp_of(app)
    make_ops(ctx, g, monkeypatch).install(app)
    assert kept_lines(capsys) == ["old-build: kept"]
    assert g.writes == []


def test_install_refuses_a_path_that_could_empty_the_stage(ctx, tmp_path, monkeypatch):
    ops = make_ops(ctx, FakeGuest(ctx), monkeypatch)
    for bad in (tmp_path / "/", tmp_path / ".", tmp_path, tmp_path / "x"):
        with pytest.raises(vm_tart.HarnessError):
            ops.install(bad)


def test_install_stops_when_the_old_daemon_will_not_stop(ctx, tmp_path, monkeypatch):
    g = FakeGuest(ctx)
    g.stop_ok = False
    monkeypatch.setattr(vg, "_copy_app", lambda src, dst: None)
    with pytest.raises(vm_tart.HarnessError, match="did not stop"):
        make_ops(ctx, g, monkeypatch).install(app_folder(tmp_path))
    assert not any(w[:3] == ("sudo", "-n", "rm") for w in g.writes)


class DriverCalls:
    """Records driver_run calls; `answers` maps a target id to (ok, text)."""

    def __init__(self, answers=None, route=(True, "AXApplication")):
        self.calls, self.answers, self.route = [], answers or {}, route

    def __call__(self, g, script, route="ssh", timeout=150, args=()):
        self.calls.append((script, route, args))
        if script == vg.ROUTE_PROOF:
            return self.route
        return self.answers.get(args[0], (True, ""))


def test_prompts_use_the_real_event_probe_for_every_target(ctx, monkeypatch, capsys):
    calls = DriverCalls()
    monkeypatch.setattr(vg, "driver_run", calls)
    g = FakeGuest(ctx)
    g.fs[f"{ctx.home}/acceptance/calendar-needs-driver"] = ""
    monkeypatch.setattr(vg.time, "sleep", lambda s: None)
    assert vg.sitting("driver", g, ctx, phase="prompts") == 0
    probe = [c for c in calls.calls if c[0] != vg.ROUTE_PROOF]
    assert [c[2] for c in probe] == [
        (vg.TARGET_IDS[t],) for t in (*vg.AUTOMATION_TARGETS, "Calendar")
    ]
    for script, _, _ in probe:
        assert "count windows" in script
        assert "application id" in script
        assert "get name" not in script
    assert "driver-targets: all answered" in capsys.readouterr().out


def test_an_unanswered_prompt_does_not_stop_the_loop(ctx, monkeypatch, capsys):
    finder = vg.TARGET_IDS["Finder"]
    calls = DriverCalls({finder: (False, "osascript did not finish in 150 s")})
    monkeypatch.setattr(vg, "driver_run", calls)
    monkeypatch.setattr(vg.time, "sleep", lambda s: None)
    code = vg.sitting("driver", FakeGuest(ctx), ctx, phase="prompts")
    out = capsys.readouterr().out
    assert code == 1
    assert len([c for c in calls.calls if c[0] != vg.ROUTE_PROOF]) == 5
    assert "driver-targets: unanswered: Finder" in out


def test_route_proof_needs_accessibility_not_only_automation(ctx, monkeypatch, capsys):
    assert "AXRole" in vg.ROUTE_PROOF
    assert "get name of first process" not in vg.ROUTE_PROOF
    g = FakeGuest(ctx)
    monkeypatch.setattr(
        vg,
        "driver_run",
        DriverCalls(
            route=(False, "execution error: not allowed assistive access (-25211)")
        ),
    )
    assert vg.driver_route(g, "ssh") is False
    assert capsys.readouterr().out.strip() == "driver-route: ssh failed: accessibility"
    assert vm_tart.MANIFEST not in g.fs
    monkeypatch.setattr(vg, "driver_run", DriverCalls())
    assert vg.driver_route(g, "ssh") is True
    assert json.loads(g.fs[vm_tart.MANIFEST])["driver"] == "ssh"


def test_driver_run_turns_a_timeout_into_a_result(ctx, monkeypatch):
    def boom(*a, **k):
        raise vm_tart.HarnessError("ssh did not finish in 150 s")

    monkeypatch.setattr(vm_tart, "sh", boom)
    ok, body = vg.driver_run(vg.Guest("x"), "script")
    assert ok is False
    assert vg.error_kind(body) == "no answer"


def plist(**keys):
    return plistlib.dumps(keys).decode()


def test_quote_key_is_stored_before_mail_quits_and_on_is_not_the_off_value(
    ctx, monkeypatch, capsys
):
    monkeypatch.setattr(vg.time, "sleep", lambda s: None)
    g = FakeGuest(ctx)
    g.fs[f"{ctx.home}/acceptance/quote-before.plist"] = plist(Other=1)
    g.mail_after = plist(Other=1, SomeQuoteKey=False)
    assert vg._finish_quote(g, ctx) == 0
    have = json.loads(g.fs[vm_tart.MANIFEST])
    assert have["quote_key"] == "SomeQuoteKey"
    assert have["quote_on"] is True
    assert have["quote_off"] is False
    assert capsys.readouterr().out.strip() == "quote: done"
    assert (
        "defaults",
        "write",
        "com.apple.mail",
        "SomeQuoteKey",
        "-bool",
        "true",
    ) in g.writes


def test_quote_key_survives_a_failing_mail_quit(ctx, monkeypatch):
    monkeypatch.setattr(vg.time, "sleep", lambda s: None)
    g = FakeGuest(ctx)
    g.quit_fails = True
    g.fs[f"{ctx.home}/acceptance/quote-before.plist"] = plist()
    g.mail_after = plist(SomeQuoteKey=False)
    with pytest.raises(vm_tart.HarnessError):
        vg._finish_quote(g, ctx)
    assert json.loads(g.fs[vm_tart.MANIFEST])["quote_key"] == "SomeQuoteKey"


@pytest.mark.parametrize("after", [{}, {"A": 1, "B": 2}])
def test_quote_diff_that_is_not_one_key_names_the_keys_for_the_operator(
    ctx, monkeypatch, capsys, after
):
    g = FakeGuest(ctx)
    g.fs[f"{ctx.home}/acceptance/quote-before.plist"] = plist()
    g.mail_after = plist(**after)
    assert vg._finish_quote(g, ctx) == 1
    out = capsys.readouterr().out
    assert f"quote: {len(after)} keys changed, need 1" in out
    assert ("changed keys: A, B" in out) == (len(after) == 2)
    assert vm_tart.MANIFEST not in g.fs


def test_quote_manual_phase_needs_the_click_snapshot(ctx):
    with pytest.raises(vm_tart.HarnessError, match="snapshot"):
        vg.quote(FakeGuest(ctx), ctx, "manual")


def test_quote_click_phase_snapshots_then_presses_then_diffs(ctx, monkeypatch, capsys):
    monkeypatch.setattr(vg.time, "sleep", lambda s: None)
    monkeypatch.setattr(vg, "stage_proof", lambda c: None)
    g = FakeGuest(ctx)
    g.mail_before = plist()
    g.mail_after = plist(SomeQuoteKey=False)
    seen = []

    def proof(g_, c_, sub, *args):
        seen.append(args[0])
        return (
            "quote-box: found value=1"
            if args[0] == "open"
            else "quote-click: before=1 after=0"
        )

    monkeypatch.setattr(vg, "run_proof", proof)
    assert vg.quote(g, ctx, "click") == 0
    assert seen == ["open", "press"]
    assert "quote-click: before=1 after=0" in capsys.readouterr().out


def test_quote_click_that_finds_no_box_hands_over_to_the_owner(
    ctx, monkeypatch, capsys
):
    monkeypatch.setattr(vg, "stage_proof", lambda c: None)
    monkeypatch.setattr(vg, "run_proof", lambda *a: "quote-box: not found")
    assert vg.quote(FakeGuest(ctx), ctx, "click") == 1
    out = capsys.readouterr().out
    assert "next: Mail Settings is open at Composing" in out
    assert "untick" in out
    assert "re-tick" not in out


def test_prompt_count_sees_an_automation_prompt():
    tccd = "2026-12-09 10:00:00.1 Df tccd[367:1] [com.apple.TCC:access] "
    shown = (
        f"{tccd}Prompting for access to indirect object Finder by sshd-keygen-wrapper"
    )
    assert vg.prompt_count(shown + "\n" + shown) == 2


def test_automation_requests_are_counted_per_target():
    head = "2026-12-09 10:00:00.1 Df "
    ask = "[com.apple.TCC:access] TCCAccessRequestIndirect with pid 9"
    text = "\n".join(
        [
            f"{head}Finder[393:1] {ask}",
            f"{head}Finder[393:2] {ask}",
            f"{head}System Events[2048:1] {ask}",
            f"{head}Finder[393:3] [com.apple.TCC:access] setting up keys",
        ]
    )
    assert vg.automation_requests(text, "Finder") == 2
    assert vg.automation_requests(text, "System Events") == 1
    assert vg.automation_requests(text, "Safari") == 0


def test_lines_until_cuts_later_stamps_and_keeps_unstamped_lines():
    text = "\n".join(
        [
            "Filtering the log data using predicate",
            "2026-12-09 22:39:34.069 Df tccd[367:1] early",
            "2026-12-09 22:48:19.684 Df tccd[367:2] late",
        ]
    )
    cut = vg.lines_until(text, "2026-12-09 22:40:00")
    assert "early" in cut and "late" not in cut
    assert "Filtering" in cut
