"""The golden image script: steps, order, rules and fixtures, against a fake guest."""

import argparse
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
        self.kick_ok = True
        self.mail_before = ""
        self.mail_after = ""
        self.mail_read = "1"
        self.mail_up = False
        self.imap = "* OK [CAPABILITY IMAP4rev1] Dovecot ready."
        self.smtp = "127.0.0.1:25, 127.0.0.1, 0, 25"  # what the account sheet stored

    def has(self, path):
        return path in self.fs

    def text(self, path):
        value = self.fs.get(path)
        return None if value is None else value.strip()

    def out(self, *cmd, timeout=60):
        if cmd[:2] == ("osascript", "-e") and cmd[2] == vg.SMTP_READ:
            return self.smtp
        if cmd[:3] == ("sudo", "-n", "lsof"):
            return self.lsof[int(cmd[4].split(":")[1])]
        if cmd[0] == "sh" and "kickstart" in cmd[-1]:
            return "" if self.kick_ok else None
        if cmd[0] == "sh" and "nc -w" in cmd[-1]:
            return self.imap
        if cmd[:2] == ("defaults", "export"):
            return self.mail_after
        if cmd[:3] == ("defaults", "read", "com.apple.mail"):
            return self.mail_read
        if cmd[0] == "pgrep":
            return "123" if self.mail_up else None
        if cmd[0] == "sh" and "grep -l" in cmd[-1]:
            wanted = re.search(r"\^Message-ID: (<[^>]+>)", cmd[-1])[1]
            header = re.compile("^Message-ID: " + re.escape(wanted), re.M)
            inbox = (v for k, v in self.fs.items() if "/cur/" in k or "/new/" in k)
            return "hit" if any(header.search(v) for v in inbox) else ""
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
        if cmd[:3] == ("osascript", "-e", vg.SMTP_SET):
            self.smtp = "127.0.0.1, 127.0.0.1, 25, 25"
        if any(word in " ".join(cmd) for word in self.fail_on):
            raise vm_tart.HarnessError("a guest command failed")
        if cmd[0] == "sh" and "defaults export com.apple.mail -" in cmd[2]:
            self.fs[cmd[-1]] = self.mail_before
        if cmd[0] == "mv":
            self.fs[cmd[2]] = self.fs.pop(cmd[1])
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
    assert len(sleeps) == 100  # 300 s


def test_shutdown_command_failure_still_polls_before_any_forced_stop(monkeypatch):
    stops, sleeps = shutdown_world(monkeypatch, ["running", "stopped"], rc=1)
    assert vg.shutdown("x") is True  # it stopped while polled: nothing forced
    assert stops == []
    stops, sleeps = shutdown_world(monkeypatch, [], rc=1)
    assert vg.shutdown("x") is False
    assert stops == [vm_tart.GOLDEN]
    assert len(sleeps) == 100


def ops_for_shutdown(monkeypatch, state="running", ips=None):
    ops = vg.Ops()
    calls = []
    monkeypatch.setattr(vg, "golden_state", lambda: state)
    monkeypatch.setattr(vg, "shutdown", lambda dest: calls.append(("shutdown", dest)))
    monkeypatch.setattr(vm_tart, "stop", lambda name: calls.append(("stop", name)))
    feed = iter(ips or [])

    def dest_of(name):
        ip = next(feed, None)
        if ip is None:
            raise vm_tart.HarnessError("no IP")
        return ip

    monkeypatch.setattr(vm_tart, "dest_of", dest_of)
    monkeypatch.setattr(vg.time, "sleep", lambda s: None)
    return ops, calls


def test_ops_shutdown_leaves_a_golden_that_this_run_did_not_boot(monkeypatch):
    ops, calls = ops_for_shutdown(monkeypatch)
    assert ops.shutdown() is True
    assert calls == []


def test_ops_shutdown_waits_for_an_ip_before_it_stops_anything(monkeypatch):
    ops, calls = ops_for_shutdown(monkeypatch, ips=[None, None, "admin@vm.test"])
    ops.booted = True
    ops.shutdown()
    assert calls == [("shutdown", "admin@vm.test")]


def test_ops_shutdown_forces_only_after_the_whole_wait_for_an_ip(monkeypatch):
    ops, calls = ops_for_shutdown(monkeypatch)
    ops.booted = True
    assert ops.shutdown() is False
    assert calls == [("stop", vm_tart.GOLDEN)]


def test_ops_boot_records_a_launch_even_when_the_wait_fails(monkeypatch):
    ops = vg.Ops()
    monkeypatch.setattr(vm_tart, "_PROCS", {})

    def refused():
        raise vm_tart.HarnessError("golden is not stopped")

    monkeypatch.setattr(vg, "boot", refused)
    with pytest.raises(vm_tart.HarnessError):
        ops.boot()
    assert ops.booted is False

    def launched_then_failed():
        vm_tart._PROCS[vm_tart.GOLDEN] = object()
        raise vm_tart.HarnessError("no IP")

    monkeypatch.setattr(vg, "boot", launched_then_failed)
    with pytest.raises(vm_tart.HarnessError):
        ops.boot()
    assert ops.booted is True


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
    odd = ("mcp-golden-old.tvm", "xmcp-golden-20261201-100000.tvm")
    odd += ("mcp-golden-20261201-100000.tvm.bak", "mcp-golden-20261201-100000.tvmx")
    for name in odd:
        (tmp_path / name).write_text("x")
    for stamp in ("20261201-100000", "20261202-100000", "20261203-100000"):
        (tmp_path / f"mcp-golden-{stamp}.tvm").write_text("x")
    gone = vg.prune_backups(tmp_path)
    assert gone == ["mcp-golden-20261201-100000.tvm"]
    assert all((tmp_path / name).exists() for name in odd)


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
        (1, 0, None),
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


def test_dovecot_with_an_open_port_and_no_greeting_is_not_in_place(ctx, capsys):
    g = FakeGuest(ctx, bulk=ctx.bulk)
    vg.setup(g, ctx, scripted_only=True)
    capsys.readouterr()
    g.imap = ""  # the port accepts, the login process is dead
    assert "dovecot-daemon is not in place" in vg.check_problems(
        g, ctx, scripted_only=True
    )
    with pytest.raises(vm_tart.HarnessError, match="no IMAP greeting"):
        vg.dovecot_apply(g, ctx)
    g.imap = "* BYE Server shutting down."  # an answer, but not the greeting
    assert not vg._imap_ready(g)


def test_new_dovecot_config_unloads_the_running_daemon(ctx):
    g = FakeGuest(ctx)
    vg.conf_apply(g, ctx)
    unload = re.compile(r"launchctl bootout system/test\.vm\.dovecot(\s|$)")
    texts = [" ".join(w) for w in g.writes]
    first = next(i for i, w in enumerate(texts) if unload.search(w))
    assert first < next(i for i, w in enumerate(texts) if "doveconf" in w)
    assert re.search(
        r"^default_vsz_limit = unlimited$", vg.fixture("dovecot.conf"), re.M
    )


def test_doctor_opens_every_automation_app_first(monkeypatch):
    from macos_apps_mcp.runtime import BUNDLE_IDS

    opened = []

    def sh(dest, *cmd, **kw):
        opened.append(cmd[-1])
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(vm_tart, "sh", sh)
    monkeypatch.setattr(vm_tart.time, "sleep", lambda s: None)
    monkeypatch.setattr(vm_tart, "doctor", lambda dest, bound=60: {})
    vg.Guest("fake").doctor()
    assert opened == list(BUNDLE_IDS.values())


def test_updates_hold_without_the_check_key_that_macos_removes(ctx):
    g = FakeGuest(ctx)
    assert "AutomaticCheckEnabled" not in vg.HELD_UPDATE_KEYS
    reads = {k: "0" for k in vg.HELD_UPDATE_KEYS}
    g.out = lambda *cmd, **kw: reads.get(cmd[-1])  # AutomaticCheckEnabled is gone
    assert vg.updates_check(g, ctx)
    reads["AutomaticDownload"] = "1"
    assert not vg.updates_check(g, ctx)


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
    monkeypatch.setattr(vg.time, "sleep", lambda s: None)
    ops.reported = {"build": None}
    monkeypatch.setattr(
        vm_tart, "identity", lambda dest: {"build": ops.reported["build"]}
    )
    return ops


def app_folder(tmp_path, stamp="abc1234 2026-12-09T00:00:00Z"):
    app = tmp_path / "macos-apps-mcp.app"
    folder = app / "Contents/lib/python3.14/site-packages/macos_apps_mcp"
    folder.mkdir(parents=True)
    (folder / "build_stamp").write_text(stamp)
    return app


def install_events(ctx, g, monkeypatch, app):
    """Run `install` and return the ordered guest and driver events."""
    events = []
    real_do, real_out = g.do, g.out

    def do(*cmd, **kw):
        events.append(" ".join(cmd))
        if cmd[:2] == ("ditto", "--noqtn"):
            g.fs[vg.BUILD_STAMP] = vg.stamp_of(app)
        return real_do(*cmd, **kw)

    g.do = do
    g.out = lambda *cmd, **kw: events.append(" ".join(cmd)) or real_out(*cmd, **kw)
    monkeypatch.setattr(vg, "_copy_app", lambda src, dst: events.append("copy"))
    ops = make_ops(ctx, g, monkeypatch)
    monkeypatch.setattr(
        vg, "driver_run", lambda *a, **k: events.append("finder open") or (True, "")
    )
    ops.reported["build"] = vg.stamp_of(app)
    ops.install(app)
    return events


def position(events, word):
    return next(i for i, e in enumerate(events) if word in e)


def test_install_replaces_the_app_first_then_restarts_the_daemon(
    ctx, tmp_path, monkeypatch
):
    events = install_events(ctx, FakeGuest(ctx), monkeypatch, app_folder(tmp_path))
    gone, put, kick = (
        position(events, "rm -rf"),
        position(events, "ditto --noqtn"),
        position(events, "kickstart -k"),
    )
    assert position(events, "copy") < gone < put < kick
    assert "finder open" not in events  # the kickstart answered
    assert not any("bootout" in e or "pkill" in e for e in events)


def test_install_opens_the_app_when_the_kickstart_fails(ctx, tmp_path, monkeypatch):
    g = FakeGuest(ctx)
    g.kick_ok = False
    events = install_events(ctx, g, monkeypatch, app_folder(tmp_path))
    assert position(events, "kickstart") < position(events, "finder open")


def test_install_reads_the_build_through_doctor_when_identity_is_404(
    ctx, tmp_path, monkeypatch
):
    app = app_folder(tmp_path)
    g = FakeGuest(ctx)
    asked = []

    def no_route(dest):
        raise vm_tart.NoIdentityRoute("404")

    def doctor(dest, bound=60):
        asked.append(bound)
        return {"version": "0.16.1", "build": vg.stamp_of(app)}

    monkeypatch.setattr(vm_tart, "doctor", doctor)
    ops = make_ops(ctx, g, monkeypatch)
    monkeypatch.setattr(vm_tart, "identity", no_route)
    monkeypatch.setattr(vg, "_copy_app", lambda src, dst: None)
    real_do = g.do
    g.do = lambda *c, **k: (
        (
            g.fs.__setitem__(vg.BUILD_STAMP, vg.stamp_of(app)),
            real_do(*c, **k),
        )[1]
        if c[:2] == ("ditto", "--noqtn")
        else real_do(*c, **k)
    )
    ops.install(app)
    assert asked == [60]  # time-bound
    monkeypatch.setattr(
        vm_tart, "doctor", lambda dest, bound=60: {"version": "0.16.1", "build": "old"}
    )
    with pytest.raises(vm_tart.HarnessError, match="does not report"):
        ops._wait_build(vg.stamp_of(app), polls=2)


def test_identity_404_is_its_own_error(monkeypatch):
    monkeypatch.setattr(
        vm_tart,
        "_run",
        lambda *a, **k: subprocess.CompletedProcess(a, 0, "Not Found", ""),
    )
    with pytest.raises(vm_tart.NoIdentityRoute):
        vm_tart.identity("admin@vm.test")


def test_install_fails_when_the_running_daemon_reports_another_build(
    ctx, tmp_path, monkeypatch
):
    g = FakeGuest(ctx)
    monkeypatch.setattr(vg, "_copy_app", lambda src, dst: None)
    ops = make_ops(ctx, g, monkeypatch)
    ops.reported["build"] = "an old build"
    g.fs[vg.BUILD_STAMP] = "the new stamp"  # the file is right, the process is old
    with pytest.raises(vm_tart.HarnessError, match="does not report"):
        ops.install(app_folder(tmp_path))


def test_install_refuses_an_app_inside_the_stage(ctx, monkeypatch):
    inside = app_folder(ctx.stage)
    monkeypatch.setattr(vg, "_copy_app", lambda src, dst: pytest.fail("copied"))
    with pytest.raises(vm_tart.HarnessError, match="outside the stage"):
        make_ops(ctx, FakeGuest(ctx), monkeypatch).install(inside)
    assert inside.exists()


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


def test_quote_key_survives_a_mail_that_will_not_quit_and_is_not_written(
    ctx, monkeypatch
):
    monkeypatch.setattr(vg.time, "sleep", lambda s: None)
    g = FakeGuest(ctx)
    g.mail_up = True
    g.fs[f"{ctx.home}/acceptance/quote-before.plist"] = plist()
    g.mail_after = plist(SomeQuoteKey=False)
    with pytest.raises(vm_tart.HarnessError, match="did not quit"):
        vg._finish_quote(g, ctx)
    assert json.loads(g.fs[vm_tart.MANIFEST])["quote_key"] == "SomeQuoteKey"
    assert not any(w[:2] == ("defaults", "write") for w in g.writes)


def test_quote_quits_mail_without_an_apple_event(ctx, monkeypatch):
    monkeypatch.setattr(vg.time, "sleep", lambda s: None)
    g = FakeGuest(ctx)
    g.fs[f"{ctx.home}/acceptance/quote-before.plist"] = plist()
    g.mail_after = plist(SomeQuoteKey=False)
    assert vg._finish_quote(g, ctx) == 0
    assert ("sh", "-c", "pkill -x Mail; true") in g.writes
    quit_at = g.writes.index(("sh", "-c", "pkill -x Mail; true"))
    write_at = next(i for i, w in enumerate(g.writes) if w[:2] == ("defaults", "write"))
    assert quit_at < write_at
    assert not any("osascript" in w for w in g.writes)


def test_quote_problem_compares_the_live_setting_with_the_manifest(ctx):
    g = FakeGuest(ctx)
    have = {"quote_key": "K", "quote_on": True}
    g.mail_read = "1"
    assert vg.quote_problem(g, have) is None
    g.mail_read = "0"
    assert "differs" in vg.quote_problem(g, have)
    assert "differs" in vg.quote_problem(g, {"quote_key": "K", "quote_on": 1})
    assert vg.quote_problem(g, {"quote_key": "K", "quote_on": 0}) is None
    assert vg.quote_problem(g, {}) is None


def test_quote_only_a_bool_key_is_a_candidate():
    changed = {
        "NSWindow Frame Settings": (None, 3),
        "NSToolbar": (None, True),
        "LastTab": ("a", "b"),
        "Blob": (None, b"x"),
        "SomeQuoteKey": (None, False),
        "TabIndex": (1, 2),
        "FlagAsInt": (0, 1),
    }
    assert sorted(vg.quote_candidates(changed)) == ["SomeQuoteKey"]


def test_candidates_print_name_and_old_to_new_values_only():
    text = vg.candidate_text(
        {"B": (True, False), "A": (None, True), "C": (b"x", False)}
    )
    assert text == "A: unset->True, B: True->False, C: ?->False"


def test_quote_manual_ignores_window_noise_and_takes_a_named_key(
    ctx, monkeypatch, capsys
):
    monkeypatch.setattr(vg.time, "sleep", lambda s: None)
    g = FakeGuest(ctx)
    g.fs[f"{ctx.home}/acceptance/quote-before.plist"] = plist()
    g.mail_after = plist(**{"NSWindow Frame": "1 2", "A": False, "B": True, "Tab": 3})
    assert vg.quote(g, ctx, "manual") == 1
    out = capsys.readouterr().out
    assert "quote: 2 keys changed, need 1" in out
    assert "changed keys: A: unset->False, B: unset->True" in out
    assert "Tab" not in out
    assert "NSWindow" not in out
    assert vg.quote(g, ctx, "manual", key="Q") == 1  # a key that did not change
    assert vg.quote(g, ctx, "manual", key="Tab") == 1  # an int key is no checkbox
    assert vm_tart.MANIFEST not in g.fs
    assert vg.quote(g, ctx, "manual", key="A") == 0
    assert json.loads(g.fs[vm_tart.MANIFEST])["quote_key"] == "A"


@pytest.mark.parametrize("after", [{}, {"A": True, "B": False}])
def test_quote_diff_that_is_not_one_key_names_the_keys_for_the_operator(
    ctx, monkeypatch, capsys, after
):
    g = FakeGuest(ctx)
    g.fs[f"{ctx.home}/acceptance/quote-before.plist"] = plist()
    g.mail_after = plist(**after)
    assert vg._finish_quote(g, ctx) == 1
    out = capsys.readouterr().out
    assert f"quote: {len(after)} keys changed, need 1" in out
    assert ("changed keys: A: unset->True, B: unset->False" in out) == (len(after) == 2)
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


def test_quote_click_that_finds_no_box_saves_the_snapshot_for_the_manual_phase(
    ctx, monkeypatch, capsys
):
    monkeypatch.setattr(vg.time, "sleep", lambda s: None)
    monkeypatch.setattr(vg, "stage_proof", lambda c: None)
    monkeypatch.setattr(vg, "run_proof", lambda *a: "quote-box: not found")
    g = FakeGuest(ctx)
    g.mail_before = plist(Other=1)
    assert vg.quote(g, ctx, "click") == 1
    out = capsys.readouterr().out
    assert "next: Open Mail, then Settings, then Composing" in out
    assert "is open at Composing" not in out  # the open failed
    assert "untick" in out
    assert "re-tick" not in out
    assert g.fs[f"{ctx.home}/acceptance/quote-before.plist"] == plist(Other=1)
    g.mail_after = plist(Other=1, SomeQuoteKey=False)  # the owner unticked
    assert vg.quote(g, ctx, "manual") == 0
    assert json.loads(g.fs[vm_tart.MANIFEST])["quote_key"] == "SomeQuoteKey"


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


def test_lines_until_cuts_later_stamps_and_their_continuation_lines():
    text = "\n".join(
        [
            "Filtering the log data using predicate",
            "2026-12-09 22:39:34.069 Df tccd[367:1] early",
            "    early continuation",
            "2026-12-09 22:48:19.684 Df tccd[367:2] late",
            "    late continuation",
        ]
    )
    cut = vg.lines_until(text, "2026-12-09 22:40:00")
    assert "early" in cut and "early continuation" in cut
    assert "late" not in cut
    assert "Filtering" in cut


def test_lines_until_keeps_the_boundary_second_and_cuts_the_next():
    on = "2026-12-09 22:40:00.500 Df tccd[1:1] on the second"
    after = "2026-12-09 22:40:01.000 Df tccd[1:1] one second later"
    cut = vg.lines_until(on + "\n" + after, "2026-12-09 22:40:00")
    assert cut == on


@pytest.mark.parametrize("bad", ["2026-12-09T22:40:00", "22:40:00", "2026-12-09 22:40"])
def test_guest_time_refuses_a_stamp_that_is_not_the_guest_clock_form(bad):
    with pytest.raises(argparse.ArgumentTypeError):
        vg.guest_time(bad)
    assert vg.guest_time("2026-12-09 22:40:00") == "2026-12-09 22:40:00"


def test_prompts_record_names_lines_not_prompts(ctx, monkeypatch, capsys):
    tcc = "2026-12-09 10:00:00.1 Df tccd[88:1] [com.apple.TCC:access] "
    text = f"{tcc}AUTHREQ_PROMPTING a\n{tcc}Prompting for access to indirect object X\n"

    class G:
        dest = "x"

        def out(self, *cmd, timeout=60):
            return text

    vg.prompts(G(), "2026-12-09 09:00:00")
    assert capsys.readouterr().out.strip() == "tcc-prompt-lines: 2"


def test_seed_check_ignores_a_reply_that_only_quotes_the_message_id(ctx, capsys):
    g = FakeGuest(ctx, bulk=ctx.bulk)
    vg.setup(g, ctx, scripted_only=True)
    capsys.readouterr()
    for path in vg._original_paths(ctx):
        g.fs[path] = (
            "In-Reply-To: <"
            + vg.ORIGINAL_ID
            + ">\nReferences: <"
            + vg.SIGNATURE_ID
            + ">\n"
        )
    assert vg.seed_check(g, ctx) is False


def test_guest_put_writes_a_temp_file_then_moves_it(monkeypatch):
    seen = []
    monkeypatch.setattr(
        vm_tart, "must", lambda dest, *cmd, timeout=120: seen.append(cmd)
    )
    vg.Guest("x").put("/a/b", "text", sudo=True, mode="600")
    script = seen[0][2]
    assert 'tee "$2.tmp"' in script
    assert script.index("chmod") < script.index("mv")
    assert 'mv "$2.tmp" "$2"' in script
    assert seen[0][-3:] == ("text", "/a/b", "600")


def test_prompts_until_leaves_out_the_later_prompts(capsys):
    stamp = "2026-12-09 {} Df tccd[88:1] [com.apple.TCC:access] "
    text = (
        stamp.format("10:00:00.1")
        + "Prompting for access to indirect object A\n"
        + stamp.format("10:30:00.1")
        + "Prompting for access to indirect object B\n"
    )

    class G:
        dest = "x"

        def out(self, *cmd, timeout=60):
            return text

    vg.prompts(G(), "2026-12-09 09:00:00", until="2026-12-09 10:10:00")
    assert capsys.readouterr().out.strip() == "tcc-prompt-lines: 1"


def test_full_image_check_flags_a_quote_setting_that_is_not_the_stored_one(ctx):
    g = FakeGuest(ctx, bulk=ctx.bulk)
    vg.setup(g, ctx, scripted_only=True)
    g.doctor = lambda: {}
    have = json.loads(g.fs[vm_tart.MANIFEST])
    have.update(quote_key="K", quote_on=True, quote_off=False, driver="ssh")
    g.fs[vm_tart.MANIFEST] = json.dumps(have)
    g.mail_read = "1"
    assert "Mail quote setting differs from the manifest" not in vg.check_problems(
        g, ctx
    )
    g.mail_read = "0"
    assert "Mail quote setting differs from the manifest" in vg.check_problems(g, ctx)


def test_snapshot_is_xml_text_in_a_guest_file(ctx):
    g = FakeGuest(ctx)
    g.mail_before = plist(A=1)
    vg._snapshot(g, "/guest/before.plist")
    assert g.fs["/guest/before.plist"] == plist(A=1)
    script = g.writes[-1][2]
    assert "export com.apple.mail -" in script and '> "$1"' in script


def test_quote_manual_refuses_a_named_key_that_did_not_change(ctx, monkeypatch, capsys):
    monkeypatch.setattr(vg.time, "sleep", lambda s: None)
    g = FakeGuest(ctx)
    g.fs[f"{ctx.home}/acceptance/quote-before.plist"] = plist()
    g.mail_after = plist(Only=False)
    assert vg.quote(g, ctx, "manual", key="Other") == 1
    assert "quote: the named key is not a changed bool key" in capsys.readouterr().out
    assert vm_tart.MANIFEST not in g.fs


def click_world(ctx, monkeypatch, press_line):
    monkeypatch.setattr(vg.time, "sleep", lambda s: None)
    monkeypatch.setattr(vg, "stage_proof", lambda c: None)
    g = FakeGuest(ctx)
    g.mail_before = plist()
    g.mail_after = plist(QuoteKey=False, OtherFlag=True)  # two bool candidates
    monkeypatch.setattr(
        vg,
        "run_proof",
        lambda g_, c_, sub, *a: (
            "quote-box: found value=1" if a[0] == "open" else press_line
        ),
    )
    return g


def test_click_that_unticked_the_box_asks_nothing_of_the_owner_when_the_diff_is_vague(
    ctx, monkeypatch, capsys
):
    g = click_world(ctx, monkeypatch, "quote-click: before=1 after=0")
    assert vg.quote(g, ctx, "click") == 1
    out = capsys.readouterr().out
    assert "the box is already unticked: do not click it" in out
    assert "please untick" not in out
    assert "--key NAME" in out


@pytest.mark.parametrize("line", ["quote-click: before=1 after=1", "", "garbage"])
def test_click_that_changed_nothing_still_asks_the_owner_to_untick(
    ctx, monkeypatch, capsys, line
):
    g = click_world(ctx, monkeypatch, line)
    assert vg.quote(g, ctx, "click") == 1
    out = capsys.readouterr().out
    assert "please untick" in out
    assert "already unticked" not in out


@pytest.mark.parametrize(
    ("line", "changed"),
    [
        ("quote-click: before=1 after=0", True),
        ("quote-click: before=0 after=1", True),
        ("quote-click: before=1 after=1", False),
        ("quote-click: no output", False),
    ],
)
def test_press_changed_reads_the_press_line(line, changed):
    assert vg.press_changed(line) is changed


def test_seed_messages_are_written_in_tmp_then_moved_into_cur(ctx):
    g = FakeGuest(ctx)
    vg.seed_apply(g, ctx)
    puts = [w[1] for w in g.writes if w[0] == "put"]
    assert puts and all("/tmp/" in path and "/cur/" not in path for path in puts)
    moves = [w for w in g.writes if w[0] == "mv"]
    assert sorted(m[2] for m in moves) == sorted(vg._original_paths(ctx))
    assert all("/tmp/" in m[1] for m in moves)
    assert vg.seed_check(g, ctx) is True


@pytest.mark.parametrize(
    ("on", "want"),
    [
        (True, 1),
        (False, 0),
        (1, 1),
        (0, 0),
        ("True", 1),
        ("False", 0),
        ("1", 1),
        ("0", 0),
    ],
)
def test_quote_on_accepts_old_manifest_spellings(on, want):
    assert vg.on_value(on) == want


@pytest.mark.parametrize("bad", [2, "yes", None, "true", 1.5])
def test_quote_on_refuses_anything_else(bad):
    with pytest.raises(vm_tart.HarnessError):
        vg.on_value(bad)


def test_quote_problem_reads_an_old_text_manifest_and_flags_a_bad_one(ctx):
    g = FakeGuest(ctx)
    g.mail_read = "1"
    assert vg.quote_problem(g, {"quote_key": "K", "quote_on": "True"}) is None
    g.mail_read = "0"
    assert "differs" in vg.quote_problem(g, {"quote_key": "K", "quote_on": "True"})
    assert "not a bool" in vg.quote_problem(g, {"quote_key": "K", "quote_on": "maybe"})


@pytest.mark.parametrize(
    ("text", "ok"),
    [
        ("127.0.0.1, 127.0.0.1, 25, 25", True),
        ("127.0.0.1, 25", True),
        ("127.0.0.1:25, 127.0.0.1, 0, 25", False),  # the stored sheet values
        ("127.0.0.1, 127.0.0.1, 0, 25", False),
        ("127.0.0.1, 127.0.0.1, 25, 587", False),
        ("", False),
        (None, False),
    ],
)
def test_smtp_problem_needs_every_server_on_loopback_port_25(text, ok):
    assert (vg.smtp_problem(text) is None) is ok


def test_the_smtp_step_sets_and_the_image_check_reads_it(ctx):
    step = next(s for s in vg.steps(ctx) if s.name == "smtp")
    assert step.sitting  # it needs the Mail accounts and the driver's Mail grant
    g = FakeGuest(ctx)
    g.doctor = lambda: {}
    assert not step.check(g, ctx)
    assert "smtp is not in place" in vg.check_problems(g, ctx)
    step.apply(g, ctx)
    assert ("osascript", "-e", vg.SMTP_SET) in g.writes
    assert step.check(g, ctx)
    assert "smtp is not in place" not in vg.check_problems(g, ctx)
    assert 'set server name of s to "127.0.0.1"' in vg.SMTP_SET
    assert "set port of s to 25" in vg.SMTP_SET
