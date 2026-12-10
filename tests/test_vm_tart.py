"""The Tart and ssh helpers of the acceptance VM harness: rules, fake runners."""

import re
import subprocess
from datetime import UTC, datetime

import pytest

from scripts import vm_tart

HOME_MARK = "/" + "Users" + "/"
KEY = vm_tart.PAGE_KEY_PARAM


@pytest.fixture(autouse=True)
def _acceptance_root(tmp_path, monkeypatch):
    # the one home-anchored constant of the new scripts (plan 02 moves this to conftest)
    monkeypatch.setattr(vm_tart, "ACCEPTANCE_ROOT", tmp_path / "acceptance")


@pytest.fixture
def calls(monkeypatch):
    """Replace the one subprocess door with a recorder that answers with `ok`."""
    seen: list[list[str]] = []

    def fake(argv, timeout=120, env=None):
        seen.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(vm_tart, "_run", fake)
    return seen


def vm(name, state="stopped", running=False, source="local"):
    return {"Name": name, "State": state, "Running": running, "Source": source}


def test_golden_problem_missing():
    assert vm_tart.golden_problem([]) == "mcp-golden is missing"
    assert vm_tart.golden_problem([vm("other")]) == "mcp-golden is missing"


def test_golden_problem_not_stopped():
    vms = [vm("mcp-golden", "running", True)]
    assert vm_tart.golden_problem(vms) == "mcp-golden is not stopped"


def test_golden_problem_bound_both_sides():
    one = [vm("mcp-golden"), vm("a", "running", True)]
    two = [*one, vm("b", "running", True)]
    assert vm_tart.golden_problem(one) is None
    assert vm_tart.golden_problem(two) == "2 macOS VMs run already (D-11: at most 2)"


def test_golden_problem_ignores_oci_entries():
    oci = vm("ghcr.io/x/y:latest", "running", True, source="OCI")
    assert vm_tart.golden_problem([vm("mcp-golden"), oci, oci]) is None


def test_run_name():
    now = datetime(2026, 12, 9, 14, 5, 7, tzinfo=UTC)
    name = vm_tart.run_name(now)
    assert name == "mcp-run-20261209-140507"
    assert re.fullmatch(r"mcp-run-[0-9]{8}-[0-9]{6}", name)


@pytest.mark.parametrize(
    "name", ["mcp-golden", "mcp-golden-pre-sitting", "MCP-GOLDEN", "gg-vanilla"]
)
def test_up_refuses_the_golden_before_any_call(name, calls, tmp_path):
    with pytest.raises(vm_tart.HarnessError):
        vm_tart.up(name, tmp_path)
    assert calls == []


def test_up_refuses_when_the_bound_is_reached(calls, monkeypatch, tmp_path):
    import json

    vms = [vm("mcp-golden"), vm("a", "running", True), vm("b", "running", True)]

    def fake(argv, timeout=120, env=None):
        calls.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, json.dumps(vms), "")

    monkeypatch.setattr(vm_tart, "_run", fake)
    with pytest.raises(vm_tart.HarnessError, match="at most 2"):
        vm_tart.up("mcp-dev-20261209-140507", tmp_path)
    assert not any(c[:2] == ["tart", "clone"] for c in calls)


def test_ssh_argv_quotes_the_share_path():
    argv = vm_tart.ssh_argv("admin@vm.test", "ls", "/Volumes/My Shared Files/share")
    for option in (
        "BatchMode=yes",
        "ConnectTimeout=10",
        "StrictHostKeyChecking=accept-new",
    ):
        assert option in argv
    assert argv[-2] == "admin@vm.test"
    assert argv[-1] == "ls '/Volumes/My Shared Files/share'"


def test_sh_names_a_changed_host_key(monkeypatch):
    def fake(argv, timeout=120, env=None):
        return subprocess.CompletedProcess(
            argv, 255, "", "Host key verification failed.\n"
        )

    monkeypatch.setattr(vm_tart, "_run", fake)
    with pytest.raises(vm_tart.HarnessError, match="ssh-keygen -R vm.test"):
        vm_tart.sh("admin@vm.test", "true")


def test_run_turns_a_timeout_into_a_harness_error(monkeypatch):
    def boom(*a, **k):
        raise subprocess.TimeoutExpired("x", 1)

    monkeypatch.setattr(subprocess, "run", boom)
    with pytest.raises(vm_tart.HarnessError, match="did not finish"):
        vm_tart._run(["tart", "list"], 1)


def test_public_line():
    withheld = "withheld: a line with private text was not printed"
    for line in ("x@y", "@lead", "trail@", f"path {HOME_MARK}someone/file"):
        assert vm_tart.public_line(line) == withheld
    assert vm_tart.public_line("doctor: all 12 surfaces OK") == (
        "doctor: all 12 surfaces OK"
    )


def test_key_of_and_keys():
    assert vm_tart.key_of("test_m10_upgrade_open") == "m10"
    assert vm_tart.key_of("test_open_finder") == "open-finder"
    assert vm_tart.key_of("test_open_first_and_more") == "open-first"
    assert vm_tart.key_of("test_open_firstly") is None
    assert vm_tart.key_of("test_harness_smoke") is None
    order = [
        *("m10", "m11", "m12", "m13", "m14", "m15", "m16", "m17", "m19"),
        *("open-finder", "open-dock", "open-spotlight", "open-first", "open-again"),
    ]
    assert list(vm_tart.KEYS) == order
    assert len(order) == 14


def test_url_path_and_has_query():
    # built from parts: this file holds no key-parameter literal
    url = "http://h/key?" + "&".join(["k=x", "to=/health"])
    assert vm_tart.url_path(url) == "/key"
    assert vm_tart.has_query("") is True
    assert vm_tart.has_query(url) is True
    assert vm_tart.has_query("http://h/health") is False


def test_doctor_ok():
    assert vm_tart.doctor_ok({"summary": "all 12 surfaces OK"}) is True
    assert vm_tart.doctor_ok({"summary": "2 of 12 surfaces need attention: x"}) is False
    assert vm_tart.doctor_ok({}) is False
    assert vm_tart.doctor_ok(None) is False


def win(owner, title, number):
    return {"owner": owner, "title": title, "id": number}


def test_pick_window():
    assert vm_tart.pick_window([win("tart", "mcp-dev-1", 7)], "mcp-dev-1") == 7
    assert vm_tart.pick_window([win("Tart", "mcp-dev-1", 7)], "mcp-dev-1") == 7
    with pytest.raises(vm_tart.HarnessError):
        vm_tart.pick_window([], "mcp-dev-1")
    two = [win("tart", "mcp-dev-1", 7), win("tart", "mcp-dev-1 (2)", 8)]
    with pytest.raises(vm_tart.HarnessError):
        vm_tart.pick_window(two, "mcp-dev-1")
    other = [win("tart", "mcp-dev-2", 9), win("Finder", "mcp-dev-1", 3)]
    with pytest.raises(vm_tart.HarnessError):
        vm_tart.pick_window(other, "mcp-dev-1")


CLONE = "mcp-dev-20261209-140507"


@pytest.mark.parametrize(
    "name",
    [
        "mcp-golden",
        "mcp-golden-pre-sitting",
        "MCP-GOLDEN",
        "gg-vanilla",
        "mcp-dev-x",
        "xmcp-dev-20261209-140507",
        "mcp-dev-20261209-140507x",
    ],
)
def test_down_refuses_every_name_but_a_clone(name, calls):
    for keep in (False, True):
        with pytest.raises(vm_tart.HarnessError):
            vm_tart.down(name, keep=keep)
    assert calls == []


def test_down_keep_stops_without_deleting(calls):
    vm_tart.down(CLONE, keep=True)
    assert [c[1] for c in calls] == ["stop"]
    calls.clear()
    vm_tart.down(CLONE)
    assert [c[1] for c in calls] == ["stop", "delete"]


def test_up_removes_the_clone_when_the_start_fails(monkeypatch, tmp_path):
    import json

    seen = []

    def fake(argv, timeout=120, env=None):
        seen.append(list(argv))
        out = json.dumps([vm("mcp-golden")]) if argv[1] == "list" else ""
        return subprocess.CompletedProcess(argv, 0, out, "")

    def broken(name, share):
        raise vm_tart.HarnessError("no ssh")

    monkeypatch.setattr(vm_tart, "_run", fake)
    monkeypatch.setattr(vm_tart, "start", broken)
    with pytest.raises(vm_tart.HarnessError, match="no ssh"):
        vm_tart.up(CLONE, tmp_path)
    assert ["tart", "clone", "mcp-golden", CLONE] in seen
    assert [c[1] for c in seen if c[1] in ("stop", "delete")] == ["stop", "delete"]


def test_up_keeps_the_clone_of_an_interrupted_start(monkeypatch, tmp_path):
    import json

    seen = []

    def fake(argv, timeout=120, env=None):
        seen.append(list(argv))
        if argv[0] == "ssh":  # the signal lands in an ssh try of the wait
            raise vm_tart.Interrupted("interrupted")
        out = json.dumps([vm("mcp-golden")]) if argv[1] == "list" else ""
        return subprocess.CompletedProcess(argv, 0, out, "")

    monkeypatch.setattr(vm_tart, "_run", fake)
    monkeypatch.setattr(vm_tart, "start", lambda name, share: vm_tart._wait_ssh("a@b"))
    with pytest.raises(vm_tart.Interrupted):
        vm_tart.up(CLONE, tmp_path)
    assert ["tart", "clone", "mcp-golden", CLONE] in seen
    assert not [c for c in seen if c[1] in ("stop", "delete")]  # the runner keeps it


@pytest.mark.parametrize(
    "line",
    [
        f"m10: failed: http://127.0.0.1:8765/{KEY}deadbeef",
        f"harness: error: HarnessError: page /{KEY}deadbeef",
        f"key {KEY}deadbeef",
        "opened https://localhost/health?x=1",
        "page /dashboard/audit?next=1",
    ],
)
def test_public_line_withholds_a_page_key_and_a_query(line):
    assert vm_tart.public_line(line) == vm_tart.WITHHELD


@pytest.mark.parametrize(
    "line",
    [
        "m13: failed: drafts() did not answer?",
        "open-first: passed",
        "page: /health",
        "harness: error: 2 macOS VMs run already (D-11: at most 2)",
    ],
)
def test_public_line_keeps_a_line_with_no_query(line):
    assert vm_tart.public_line(line) == line


def test_public_line_withholds_tilde_and_temp_paths():
    withheld = vm_tart.WITHHELD
    assert vm_tart.public_line("see ~/acceptance/x") == withheld
    assert vm_tart.public_line("/private/var/folders/ab/T/x") == withheld


def test_identity_reads_the_daemon_build_over_its_socket(monkeypatch):
    seen = []

    def fake(argv, timeout=120, env=None):
        seen.append(argv[-1])
        return subprocess.CompletedProcess(
            argv, 0, '{"version": "1", "build": "b"}', ""
        )

    monkeypatch.setattr(vm_tart, "_run", fake)
    assert vm_tart.identity("admin@vm.test") == {"version": "1", "build": "b"}
    assert "/identity" in seen[0] and "--unix-socket" in seen[0]
    monkeypatch.setattr(
        vm_tart, "_run", lambda *a, **k: subprocess.CompletedProcess(a, 0, "", "")
    )
    with pytest.raises(vm_tart.HarnessError):
        vm_tart.identity("admin@vm.test")


def test_wait_ssh_retries_a_try_that_hangs(monkeypatch):
    tries = []

    def fake(argv, timeout=120, env=None):
        tries.append(timeout)
        if len(tries) == 1:
            raise vm_tart.HarnessError("ssh did not finish in 15 s")
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(vm_tart, "_run", fake)
    monkeypatch.setattr(vm_tart.time, "sleep", lambda s: None)
    vm_tart._wait_ssh("admin@vm", bound=60)
    vm_tart._wait_daemon("admin@vm", bound=60)
    assert len(tries) == 3
