"""The golden image script: steps, order, rules and fixtures, against a fake guest."""

import email
import plistlib
import re
import tarfile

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

    def has(self, path):
        return path in self.fs

    def text(self, path):
        value = self.fs.get(path)
        return None if value is None else value.strip()

    def out(self, *cmd, timeout=60):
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
        return "exists"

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
