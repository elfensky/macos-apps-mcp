"""The acceptance runner of the VM harness: the JUnit mapping, the record, grammar."""

import contextlib
import re
from pathlib import Path

import pytest

from scripts import vm_acceptance, vm_tart

GRAMMAR = re.compile(
    r"^(m10|m11|m12|m13|m14|m15|m16|m17|m19|open-finder|open-dock|open-spotlight"
    r"|open-first|open-again): "
    r"(passed|failed: .+|not exercised|not available: .+|not run)$"
)


@pytest.fixture(autouse=True)
def _acceptance_root(tmp_path, monkeypatch):
    monkeypatch.setattr(vm_tart, "ACCEPTANCE_ROOT", tmp_path / "acceptance")


def suite(*cases: str) -> str:
    return "<testsuites><testsuite>" + "".join(cases) + "</testsuite></testsuites>"


def case(name: str, inner: str = "") -> str:
    return f'<testcase classname="tests.device.vm.x" name="{name}">{inner}</testcase>'


def failure(message: str) -> str:
    return f'<failure message="{message}">traceback</failure>'


def skipped(message: str) -> str:
    return f'<skipped type="pytest.skip" message="{message}">x</skipped>'


def error(message: str) -> str:
    return f'<error message="{message}">traceback</error>'


def test_results_maps_passed_failed_and_absent():
    text = suite(
        case("test_m10_x"),
        case("test_open_finder"),
        case("test_m13_x", failure("AssertionError: drafts() did not answer&#10;x")),
    )
    lines, harness = vm_acceptance.results(text)
    assert harness is None
    assert lines["m10"] == "passed"
    assert lines["open-finder"] == "passed"
    assert lines["m13"] == "failed: drafts() did not answer"
    others = set(vm_tart.KEYS) - {"m10", "open-finder", "m13"}
    assert {lines[k] for k in others} == {"not run"}
    assert list(lines) == vm_tart.KEYS


def test_results_error_is_a_harness_error_and_drops_passed():
    text = suite(
        case("test_m10_x"),
        case("test_m13_x", error("failed on setup with &quot;boom&quot;")),
    )
    lines, harness = vm_acceptance.results(text)
    assert harness == 'failed on setup with "boom"'
    assert lines["m10"] == "not run"
    assert "passed" not in lines.values()


def test_results_harness_error_inside_a_test_body():
    text = suite(
        case("test_m14_x", failure("scripts.vm_tart.HarnessError: grants missing")),
    )
    lines, harness = vm_acceptance.results(text)
    assert harness == "scripts.vm_tart.HarnessError: grants missing"
    assert lines["m14"] == "not run"


def test_results_harness_reason_passes_public_line():
    text = suite(case("test_m14_x", error("HarnessError: a@vm.test")))
    _, harness = vm_acceptance.results(text)
    assert harness == vm_tart.WITHHELD


@pytest.mark.parametrize(
    ("message", "value"),
    [
        (
            "not available: no Spotlight index for the app",
            "not available: no Spotlight index for the app",
        ),
        ("not exercised: no reply_all was sent in this run", "not exercised"),
        ("vm tests skip unless MACOS_APPS_VM=1", "not run"),
    ],
)
def test_results_skips(message, value):
    text = suite(case("test_m10_x"), case("test_m12_x", skipped(message)))
    lines, harness = vm_acceptance.results(text)
    assert harness is None  # m10 ran: a skip of m12 is only its own line
    assert lines["m12"] == value


def test_results_several_cases_of_one_key():
    exercised = skipped("not exercised: no send")
    lines, _ = vm_acceptance.results(
        suite(case("test_m17_dry"), case("test_m17_rows", exercised))
    )
    assert lines["m17"] == "not exercised"
    lines, _ = vm_acceptance.results(
        suite(case("test_m17_dry"), case("test_m17_rows", failure("rows: 2")))
    )
    assert lines["m17"] == "failed: rows: 2"


def test_results_parametrized_name():
    lines, _ = vm_acceptance.results(suite(case("test_open_finder[a]")))
    assert lines["open-finder"] == "passed"


def test_results_non_key_test_that_did_not_pass_is_a_harness_error():
    text = suite(case("test_m10_x"), case("test_harness_smoke", failure("no clone")))
    lines, harness = vm_acceptance.results(text)
    assert harness is not None
    assert "test_harness_smoke" in harness
    assert lines["m10"] == "not run"
    text = suite(case("test_harness_smoke"), case("test_m10_x"))
    lines, harness = vm_acceptance.results(text)
    assert harness is None


def test_results_a_smoke_alone_is_no_acceptance_run():
    lines, harness = vm_acceptance.results(suite(case("test_harness_smoke")))
    assert harness == "no key test ran"
    assert set(lines.values()) == {"not run"}


@pytest.mark.parametrize("text", ["", suite(), "<not xml"])
def test_results_empty_or_unreadable(text):
    lines, harness = vm_acceptance.results(text)
    assert harness in ("no vm test ran", "the JUnit file is not readable")
    assert set(lines.values()) == {"not run"}
    assert vm_acceptance.results("")[1] == "no vm test ran"
    assert vm_acceptance.results(suite())[1] == "no vm test ran"


def test_failed_message_with_an_at_sign_is_withheld():
    text = suite(case("test_m13_x", failure("AssertionError: sent to x@vm.test")))
    lines, _ = vm_acceptance.results(text)
    assert lines["m13"] == "failed: " + vm_tart.WITHHELD


def test_failed_message_with_no_text_keeps_the_grammar():
    lines, _ = vm_acceptance.results(suite(case("test_m13_x", failure(""))))
    assert GRAMMAR.match(f"m13: {lines['m13']}")


def record(tmp_path, lines, harness):
    path = tmp_path / "vm-results.md"
    vm_acceptance.write_record(
        path,
        lines,
        ("abc1234 2026-12-08T20:29:05Z", "abc1234 2026-12-10T10:00:00Z"),
        "2026-12-10T10:00:00Z",
        "2026-12-10T11:00:00Z",
        harness,
    )
    return path.read_text().splitlines()


def test_write_record_order_and_grammar(tmp_path):
    lines = dict.fromkeys(reversed(vm_tart.KEYS), "passed")  # any order in
    lines["m13"] = "failed: x"
    out = record(tmp_path, lines, None)
    assert len(out) == 19
    assert [ln.split(":")[0] for ln in out[:14]] == vm_tart.KEYS
    assert all(GRAMMAR.match(ln) for ln in out[:14])
    assert [ln.split(":")[0] for ln in out[14:]] == [
        *("build1", "build2", "started", "ended", "harness"),
    ]
    assert out[-1] == "harness: ok"
    assert vm_acceptance.record_problem("\n".join(out)) is None


def test_write_record_under_a_harness_error_writes_no_passed(tmp_path):
    out = record(tmp_path, dict.fromkeys(vm_tart.KEYS, "passed"), "interrupted")
    assert out[-1] == "harness: error: interrupted"
    assert not any(ln.endswith(": passed") for ln in out)
    assert vm_acceptance.record_problem("\n".join(out)) is None


def test_record_problem_names_the_first_bad_line(tmp_path):
    out = record(tmp_path, dict.fromkeys(vm_tart.KEYS, "not run"), None)
    bad = list(out)
    bad[2] = "m12: maybe"
    assert "line 3" in vm_acceptance.record_problem("\n".join(bad))
    swapped = [out[1], out[0], *out[2:]]
    assert "line 1" in vm_acceptance.record_problem("\n".join(swapped))
    assert vm_acceptance.record_problem("\n".join(out[:-1])) is not None
    private = [*out[:15], "build2: x@vm.test", *out[16:]]
    assert "line 16" in vm_acceptance.record_problem("\n".join(private))


def test_exit_code():
    ok = dict.fromkeys(vm_tart.KEYS, "passed")
    assert vm_acceptance.exit_code(ok, None) == 0
    assert vm_acceptance.exit_code({**ok, "m13": "failed: x"}, None) == 1
    assert vm_acceptance.exit_code(ok, "no vm test ran") == 2


def test_harness_line():
    assert vm_acceptance.harness_line(None) == "harness: ok"
    assert vm_acceptance.harness_line("x") == "harness: error: x"
    assert vm_acceptance.harness_line("a@b") == "harness: error: " + vm_tart.WITHHELD


# --- the preflight parsers ---------------------------------------------------------

DV = (
    "Executable=/x/macos-apps-mcp.app/Contents/MacOS/macos-apps-mcp\n"
    "Identifier=ren.lav.macos-apps-mcp\n"
    "Authority=Developer ID Application: Some One (TEAM123456)\n"
    "Authority=Developer ID Certification Authority\n"
    "Authority=Apple Root CA\n"
    "TeamIdentifier=TEAM123456\n"
)
DR = (
    "Executable=/x/macos-apps-mcp.app/Contents/MacOS/macos-apps-mcp\n"
    'designated => identifier "ren.lav.macos-apps-mcp" and anchor apple generic '
    "and certificate leaf[subject.OU] = TEAM123456\n"
)


def test_parse_team():
    assert vm_acceptance.parse_team(DV) == "TEAM123456"


@pytest.mark.parametrize(
    "text", ["", "Identifier=x\n", "TeamIdentifier=\n", "TeamIdentifier=not set\n"]
)
def test_parse_team_unreadable(text):
    with pytest.raises(vm_tart.HarnessError, match="team unreadable"):
        vm_acceptance.parse_team(text)


def test_parse_identity():
    assert (
        vm_acceptance.parse_identity(DV)
        == "Developer ID Application: Some One (TEAM123456)"
    )


@pytest.mark.parametrize("text", ["", "Identifier=x\n", "Authority=\n"])
def test_parse_identity_unreadable(text):
    with pytest.raises(vm_tart.HarnessError, match="signing identity unreadable"):
        vm_acceptance.parse_identity(text)


def test_parse_dr_drops_the_executable_path():
    got = vm_acceptance.parse_dr(DR)
    assert got.startswith('designated => identifier "ren.lav.macos-apps-mcp"')
    other = DR.replace("/x/", "/y/staging/build2/")
    assert vm_acceptance.parse_dr(other) == got


@pytest.mark.parametrize("text", ["", "Executable=/x\n", "designated =>   \n"])
def test_parse_dr_unreadable(text):
    with pytest.raises(vm_tart.HarnessError, match="designated requirement unreadable"):
        vm_acceptance.parse_dr(text)


def test_dr_problem():
    dr = vm_acceptance.parse_dr(DR)
    assert vm_acceptance.dr_problem(dr, dr) is None
    assert vm_acceptance.dr_problem(dr, dr, dr) is None
    other = vm_acceptance.parse_dr(DR.replace("TEAM123456", "OTHER00000"))
    problem = vm_acceptance.dr_problem(dr, other)
    assert problem == "designated requirement mismatch"
    assert "TEAM" not in problem


def test_new_stamp():
    from datetime import UTC, datetime

    now = datetime(2026, 12, 10, 9, 8, 7, tzinfo=UTC)
    old = "abc1234 2026-12-08T20:29:05Z"
    got = vm_acceptance.new_stamp(old, now)
    assert got == "abc1234 2026-12-10T09:08:07Z"
    assert got != old
    with pytest.raises(vm_tart.HarnessError):
        vm_acceptance.new_stamp("", now)


def test_evidence_problem(tmp_path):
    assert vm_acceptance.evidence_problem(tmp_path / "new" / "run") is None
    empty = tmp_path / "empty"
    empty.mkdir()
    assert vm_acceptance.evidence_problem(empty) is None
    (empty / "x").write_text("x")
    assert "not empty" in vm_acceptance.evidence_problem(empty)
    inside = vm_acceptance.REPO / "evidence-that-does-not-exist"
    assert "git work tree" in vm_acceptance.evidence_problem(inside)


def test_has_query_fails_closed_on_an_empty_url():
    assert vm_tart.has_query("") is True


# --- the run, with every step faked ------------------------------------------------


@pytest.fixture
def fake_run(monkeypatch, tmp_path):
    """Every step of the run passes; a test makes one step do something else."""
    seen: dict = {"up": [], "down": [], "pytest": [], "build2": [], "signals": []}
    vms = [{"Name": "mcp-golden", "State": "stopped", "Running": False}]

    def tart(*args, timeout=120):
        import json
        import subprocess

        return subprocess.CompletedProcess(args, 0, json.dumps(vms), "")

    def up(name, share, need_manifest=True):
        seen["up"].append(name)
        return "admin@vm"

    def run_pytest(evidence, env, select=None):
        seen["pytest"].append((env, select))
        junit = suite(*(case(f"test_{k.replace('-', '_')}") for k in vm_tart.KEYS))
        return seen.get("junit", junit), seen.get("code", 0)

    def ok(*args, **kwargs):
        return None

    monkeypatch.setattr(vm_tart, "tart", tart)
    monkeypatch.setattr(vm_tart, "up", up)
    monkeypatch.setattr(
        vm_tart, "down", lambda name, keep=False: seen["down"].append(keep)
    )
    stamps = {"build 1": "abc1234 t", "build 2": "abc1234 v"}
    monkeypatch.setattr(vm_acceptance, "read_build", lambda app, label: stamps[label])
    monkeypatch.setattr(
        vm_acceptance.signal, "signal", lambda sig, h: seen["signals"].append(sig)
    )
    monkeypatch.setattr(
        vm_acceptance, "sign_facts", lambda app, label: ("TEAM", "designated => x", "i")
    )
    monkeypatch.setattr(vm_acceptance, "stage", ok)
    monkeypatch.setattr(
        vm_acceptance,
        "make_build2",
        lambda build1, dest, identity, now: (
            seen["build2"].append(identity) or "abc1234 u"
        ),
    )
    for step in ("keep_awake", "postfix_check", "start_screen", "golden_dr_check"):
        monkeypatch.setattr(vm_acceptance, step, ok)
    monkeypatch.setattr(vm_acceptance, "grants_check", ok)
    monkeypatch.setattr(vm_acceptance, "run_pytest", run_pytest)
    seen["vms"] = vms
    seen["stamps"] = stamps
    seen["evidence"] = tmp_path / "ev"
    return seen


def argv(seen, *extra):
    return ["--build1", "/b1.app", "--evidence", str(seen["evidence"]), *extra]


def test_main_passes_and_deletes_the_clone(fake_run, capsys):
    assert vm_acceptance.main(argv(fake_run)) == 0
    out = (fake_run["evidence"] / "vm-results.md").read_text()
    assert vm_acceptance.record_problem(out) is None
    assert out.endswith("harness: ok\n")
    assert "build2: abc1234 u" in out
    assert fake_run["build2"] == ["i"]  # no --build2: a re-signed copy of build 1
    assert fake_run["down"] == [False]
    env, select = fake_run["pytest"][0]
    assert env["MACOS_APPS_VM"] == "1"
    assert env["MACOS_APPS_DEVICE_SSH"] == "admin@vm"
    assert env["MACOS_APPS_VM_EVIDENCE"] == str(fake_run["evidence"])
    assert env["MACOS_APPS_VM_BUILD2"].endswith("/build2/macos-apps-mcp.app")
    assert select is None
    assert capsys.readouterr().out.splitlines()[-1] == "harness: ok"


def test_main_refuses_when_two_vms_run(fake_run, capsys):
    fake_run["vms"] += [
        {"Name": "a", "State": "running", "Running": True},
        {"Name": "b", "State": "running", "Running": True},
    ]
    assert vm_acceptance.main(argv(fake_run)) == 2
    assert "2 macOS VMs run already" in capsys.readouterr().out
    assert fake_run["up"] == []
    assert not fake_run["evidence"].exists()


def test_main_refuses_a_used_evidence_folder(fake_run, capsys):
    fake_run["evidence"].mkdir()
    (fake_run["evidence"] / "vm-results.md").write_text("old")
    assert vm_acceptance.main(argv(fake_run)) == 2
    assert "not empty" in capsys.readouterr().out
    assert (fake_run["evidence"] / "vm-results.md").read_text() == "old"
    assert fake_run["up"] == []


def test_main_refuses_a_dr_mismatch_before_any_clone(fake_run, monkeypatch, capsys):
    facts = iter([("T", "designated => a", "i"), ("T", "designated => b", "i")])
    monkeypatch.setattr(vm_acceptance, "sign_facts", lambda app, label: next(facts))
    assert vm_acceptance.main(argv(fake_run)) == 2
    assert "designated requirement mismatch" in capsys.readouterr().out
    assert fake_run["up"] == []


def test_main_with_build2_stages_it(fake_run):
    assert vm_acceptance.main(argv(fake_run, "--build2", "/b2.app")) == 0
    assert fake_run["build2"] == []


def test_main_harness_error_keeps_the_clone(fake_run, monkeypatch):
    def broken(dest):
        raise vm_tart.HarnessError("grants missing or a prompt is pending: x")

    monkeypatch.setattr(vm_acceptance, "grants_check", broken)
    assert vm_acceptance.main(argv(fake_run)) == 2
    out = (fake_run["evidence"] / "vm-results.md").read_text()
    assert out.endswith("harness: error: grants missing or a prompt is pending: x\n")
    assert fake_run["down"] == [True]
    assert fake_run["pytest"] == []


def test_main_unexpected_error_is_a_harness_error(fake_run, monkeypatch):
    def broken(dest):
        raise OSError("disk full")

    monkeypatch.setattr(vm_acceptance, "postfix_check", broken)
    assert vm_acceptance.main(argv(fake_run)) == 2
    out = (fake_run["evidence"] / "vm-results.md").read_text()
    assert out.endswith("harness: error: the runner failed: OSError\n")
    assert fake_run["down"] == [True]


def test_main_select_is_a_partial_run(fake_run):
    assert vm_acceptance.main(argv(fake_run, "--select", "m13")) == 2
    out = (fake_run["evidence"] / "vm-results.md").read_text()
    assert out.endswith("harness: error: partial run (--select)\n")
    assert ": passed" not in out
    assert fake_run["pytest"][0][1] == "m13"


def test_main_interrupted(fake_run, monkeypatch):
    import signal

    def interrupted(evidence, env, select=None):
        vm_acceptance.on_signal(signal.SIGTERM, None)
        return "", -15

    monkeypatch.setattr(vm_acceptance, "run_pytest", interrupted)
    assert vm_acceptance.main(argv(fake_run)) == 2
    out = (fake_run["evidence"] / "vm-results.md").read_text()
    assert out.endswith("harness: error: interrupted\n")
    assert fake_run["down"] == [True]


def test_on_signal_sets_the_reason():
    import signal

    vm_acceptance._STATE.update(reason=None, child=None, cleanup=False)
    with pytest.raises(vm_tart.HarnessError):
        vm_acceptance.on_signal(signal.SIGINT, None)
    assert vm_acceptance._STATE["reason"] == "interrupted"
    vm_acceptance.on_signal(signal.SIGINT, None)  # a second signal does not raise
    vm_acceptance._STATE.update(reason=None, child=None, cleanup=False)


def test_results_from(tmp_path, capsys):
    junit = tmp_path / "j.xml"
    junit.write_text(suite(case("test_m10_x")))
    assert vm_acceptance.main(["--results-from", str(junit)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "m10: passed"
    assert len(out) == 15
    assert out[-1] == "harness: ok"
    assert vm_acceptance.main(["--results-from", str(tmp_path / "none.xml")]) == 2
    assert capsys.readouterr().out.splitlines()[-1] == "harness: error: no vm test ran"


# --- probe review of PR 677: a partial session, the clean-up, the stamps ----------

# Real shapes (pytest 9, 2026-12-10): pytest.exit() or a KeyboardInterrupt in a
# test leaves the finished cases and one <testcase> with no name; pytest exits 2.
PARTIAL_JUNIT = (
    '<?xml version="1.0" encoding="utf-8"?><testsuites name="pytest tests">'
    '<testsuite name="pytest" errors="0" failures="0" skipped="0" tests="1">'
    '<testcase classname="" name="test_m10_ok" time="0.000" />'
    '<testcase time="0.000" /></testsuite></testsuites>'
)


def test_results_a_testcase_with_no_name_is_a_partial_session():
    lines, harness = vm_acceptance.results(PARTIAL_JUNIT)
    assert harness == "the pytest session ended early"
    assert lines["m10"] == "not run"


@pytest.mark.parametrize(
    ("code", "problem"),
    [(0, None), (1, None), (2, "pytest exited 2"), (3, "pytest exited 3")],
)
def test_pytest_problem(code, problem):
    assert vm_acceptance.pytest_problem(code) == problem
    assert vm_acceptance.pytest_problem(5) == "no vm test ran"


def test_main_pytest_exit_code_2_is_a_harness_error(fake_run):
    fake_run["code"] = 2  # all 14 cases passed in the JUnit, but the session broke
    assert vm_acceptance.main(argv(fake_run)) == 2
    out = (fake_run["evidence"] / "vm-results.md").read_text()
    assert out.endswith("harness: error: pytest exited 2\n")
    assert ": passed" not in out


def test_main_partial_junit_is_a_harness_error(fake_run):
    fake_run["junit"], fake_run["code"] = PARTIAL_JUNIT, 2
    assert vm_acceptance.main(argv(fake_run)) == 2
    out = (fake_run["evidence"] / "vm-results.md").read_text()
    assert out.endswith("harness: error: the pytest session ended early\n")


def test_results_from_partial_junit(tmp_path, capsys):
    junit = tmp_path / "j.xml"
    junit.write_text(PARTIAL_JUNIT)
    assert vm_acceptance.main(["--results-from", str(junit)]) == 2
    out = capsys.readouterr().out
    assert out.splitlines()[-1] == "harness: error: the pytest session ended early"


def test_main_refuses_build2_with_the_stamp_of_build1(fake_run, capsys):
    fake_run["stamps"]["build 2"] = fake_run["stamps"]["build 1"]
    assert vm_acceptance.main(argv(fake_run, "--build2", "/b2.app")) == 2
    assert "build 2 has the build stamp of build 1" in capsys.readouterr().out
    assert fake_run["up"] == []
    assert not fake_run["evidence"].exists()


def test_main_record_keeps_build1_when_build2_fails(fake_run, monkeypatch):
    def broken(build1, dest, identity, now):
        raise vm_tart.HarnessError("build 2 could not be re-signed")

    monkeypatch.setattr(vm_acceptance, "make_build2", broken)
    assert vm_acceptance.main(argv(fake_run)) == 2
    out = (fake_run["evidence"] / "vm-results.md").read_text()
    assert "build1: abc1234 t\nbuild2: unread\n" in out


def test_main_signal_during_the_clean_up_does_not_stop_down(fake_run, monkeypatch):
    import signal

    def down(name, keep=False):
        vm_acceptance.on_signal(signal.SIGTERM, None)  # must not raise
        fake_run["down"].append(keep)

    monkeypatch.setattr(vm_tart, "down", down)
    assert vm_acceptance.main(argv(fake_run)) == 2
    assert fake_run["down"] == [False]
    out = (fake_run["evidence"] / "vm-results.md").read_text()
    assert out.endswith("harness: error: interrupted\n")


def test_main_failed_down_is_in_the_record_and_one_harness_line(
    fake_run, monkeypatch, capsys
):
    def down(name, keep=False):
        raise vm_tart.HarnessError("tart stop failed")

    monkeypatch.setattr(vm_tart, "down", down)
    assert vm_acceptance.main(argv(fake_run)) == 2
    out = (fake_run["evidence"] / "vm-results.md").read_text()
    assert out.endswith(
        "harness: error: the clone was not cleaned up: tart stop failed\n"
    )
    printed = capsys.readouterr().out.splitlines()
    assert [ln for ln in printed if ln.startswith("harness:")] == [
        "harness: error: the clone was not cleaned up: tart stop failed"
    ]


def test_main_failed_record_still_runs_down(fake_run, monkeypatch, capsys):
    def broken(*args):
        raise OSError("disk full")

    monkeypatch.setattr(vm_acceptance, "write_record", broken)
    assert vm_acceptance.main(argv(fake_run)) == 2
    assert fake_run["down"] == [False]
    out = capsys.readouterr().out.splitlines()
    assert out[-1] == "harness: error: the record was not written: OSError"


def test_main_installs_the_signal_handlers(fake_run):
    import signal

    vm_acceptance.main(argv(fake_run))
    assert set(fake_run["signals"]) == {signal.SIGINT, signal.SIGTERM, signal.SIGHUP}


def test_main_select_keeps_a_real_harness_reason(fake_run):
    fake_run["junit"] = suite(case("test_m10_x", error("boom")))
    assert vm_acceptance.main(argv(fake_run, "--select", "m10")) == 2
    out = (fake_run["evidence"] / "vm-results.md").read_text()
    assert out.endswith("harness: error: boom\n")


def test_main_refuses_another_team_before_any_clone(fake_run, monkeypatch, capsys):
    facts = iter([("T1", "designated => a", "i"), ("T2", "designated => a", "i")])
    monkeypatch.setattr(vm_acceptance, "sign_facts", lambda app, label: next(facts))
    assert vm_acceptance.main(argv(fake_run)) == 2
    assert "build 2 has another team" in capsys.readouterr().out
    assert fake_run["up"] == []


def test_results_a_harness_error_subclass_is_a_harness_error():
    message = "scripts.vm_tart.NoIdentityRoute: the daemon has no /identity route"
    lines, harness = vm_acceptance.results(suite(case("test_m10_x", failure(message))))
    assert harness == message
    assert lines["m10"] == "not run"


def test_results_a_failure_wins_over_a_kept_skip():
    exercised = skipped("not exercised: no send")
    lines, _ = vm_acceptance.results(
        suite(case("test_m17_a", exercised), case("test_m17_b", failure("rows: 2")))
    )
    assert lines["m17"] == "failed: rows: 2"


def test_results_not_available_text_passes_public_line():
    text = suite(case("test_m12_x", skipped("not available: index of a@vm.test")))
    lines, _ = vm_acceptance.results(text)
    assert lines["m12"] == "not available: " + vm_tart.WITHHELD


def test_write_record_tail_lines_pass_public_line(tmp_path):
    path = tmp_path / "vm-results.md"
    lines = dict.fromkeys(vm_tart.KEYS, "not run")
    vm_acceptance.write_record(path, lines, ("x@vm.test", "b"), "s", "e", None)
    assert f"build1: {vm_tart.WITHHELD}\n" in path.read_text()


def test_child_env_contract():
    env = vm_acceptance.child_env("admin@vm", "mcp-run-20261210-000000", Path("/e"))
    assert env["MACOS_APPS_VM_NAME"] == "mcp-run-20261210-000000"
    assert env["MACOS_APPS_VM_BUILD1"].endswith("/build1/macos-apps-mcp.app")
    assert env["MACOS_APPS_VM_BUILD2"].endswith("/build2/macos-apps-mcp.app")
    assert env["MACOS_APPS_VM_EVIDENCE"] == "/e"


def test_on_signal_ends_the_pytest_child():
    import signal

    class Child:
        ended = False

        def poll(self):
            return None

        def terminate(self):
            Child.ended = True

    vm_acceptance._STATE.update(reason=None, child=Child(), cleanup=False)
    with pytest.raises(vm_tart.HarnessError):
        vm_acceptance.on_signal(signal.SIGTERM, None)
    assert Child.ended
    vm_acceptance._STATE.update(reason=None, child=None, cleanup=False)


# --- the start checks and the preflight, each alone ---------------------------------


def test_run_pytest_passes_select_as_k(tmp_path, monkeypatch):
    seen = []

    class Popen:
        returncode = 1

        def __init__(self, argv, **kwargs):
            seen.append(argv)
            (tmp_path / "vm-junit.xml").write_text(suite())

        def wait(self, timeout=None):
            return 1

    monkeypatch.setattr(vm_acceptance.subprocess, "Popen", Popen)
    text, code = vm_acceptance.run_pytest(tmp_path, {}, "m13")
    assert seen[0][-2:] == ["-k", "m13"]
    assert "-m" in seen[0] and "vm" in seen[0]
    assert (text, code) == (suite(), 1)


def test_postfix_check_needs_port_25_open(monkeypatch):
    from scripts import vm_golden

    answers = {"relayhost": "", "default_transport": "error:no outbound mail"}

    class Guest:
        def __init__(self, dest):
            pass

        def out(self, *cmd, timeout=60):
            return answers[cmd[-1]]

    monkeypatch.setattr(vm_golden, "Guest", Guest)
    monkeypatch.setattr(vm_golden, "_listeners", lambda g, port: ["127.0.0.1:25"])
    monkeypatch.setattr(vm_golden, "_port", lambda g, port: True)
    vm_acceptance.postfix_check("admin@vm")
    monkeypatch.setattr(vm_golden, "_port", lambda g, port: False)
    with pytest.raises(vm_tart.HarnessError, match="port 25 is closed"):
        vm_acceptance.postfix_check("admin@vm")


@pytest.mark.parametrize(("size", "ok"), [(60_000, True), (1_000, False)])
def test_start_screen_needs_50_kb(tmp_path, monkeypatch, size, ok):
    monkeypatch.setattr(
        vm_tart, "screenshot", lambda name, path: path.write_bytes(b"x" * size)
    )
    if ok:
        vm_acceptance.start_screen("mcp-run-x", tmp_path)
    else:
        with pytest.raises(vm_tart.HarnessError, match="capture is empty"):
            vm_acceptance.start_screen("mcp-run-x", tmp_path)


def test_golden_dr_check(monkeypatch):
    import subprocess

    dr1 = vm_acceptance.parse_dr(DR)
    answer = {"text": DR}
    monkeypatch.setattr(
        vm_tart,
        "sh",
        lambda dest, *cmd, timeout=120: subprocess.CompletedProcess(
            cmd, 0, "", answer["text"]
        ),
    )
    vm_acceptance.golden_dr_check("admin@vm", dr1)
    answer["text"] = DR.replace("TEAM123456", "OTHER00000")
    with pytest.raises(vm_tart.HarnessError, match="mismatch"):
        vm_acceptance.golden_dr_check("admin@vm", dr1)


def test_grants_check_needs_12_of_12(monkeypatch):
    report = {"summary": "all 12 surfaces OK"}
    monkeypatch.setattr(vm_tart, "start_apps", lambda dest: None)
    monkeypatch.setattr(vm_tart, "doctor", lambda dest, bound=60: report)
    vm_acceptance.grants_check("admin@vm")
    report["summary"] = "2 of 12 surfaces need attention: accessibility"
    with pytest.raises(vm_tart.HarnessError, match="grants missing"):
        vm_acceptance.grants_check("admin@vm")


def make_app(root: Path) -> Path:
    app = root / "macos-apps-mcp.app"
    (app / "Contents").mkdir(parents=True)
    (app / "Contents/Info.plist").write_text("<plist/>")
    stamp = app / vm_acceptance.STAMP_REL
    stamp.parent.mkdir(parents=True)
    stamp.write_text("abc1234 2026-12-08T20:29:05Z\n")
    return app


def fake_host(monkeypatch, bundle="ren.lav.macos-apps-mcp", fail=()):
    """A fake host door: codesign passes unless its argv holds a `fail` word."""
    import shutil
    import subprocess

    def run(argv, timeout=120, env=None):
        if argv[0] == "ditto":
            shutil.copytree(argv[-2], argv[-1])
        out = bundle if "PlistBuddy" in argv[0] else ""
        rc = 1 if any(word in argv for word in fail) else 0
        return subprocess.CompletedProcess(argv, rc, out, "")

    monkeypatch.setattr(vm_tart, "_run", run)


def test_read_build_checks_the_bundle_id(tmp_path, monkeypatch):
    app = make_app(tmp_path)
    fake_host(monkeypatch)
    assert vm_acceptance.read_build(app, "build 1") == "abc1234 2026-12-08T20:29:05Z"
    fake_host(monkeypatch, bundle="com.example.other")
    with pytest.raises(vm_tart.HarnessError, match="another bundle id"):
        vm_acceptance.read_build(app, "build 1")


def test_make_build2_verifies_the_re_signed_copy(tmp_path, monkeypatch):
    from datetime import UTC, datetime

    app = make_app(tmp_path / "b1")
    dest = tmp_path / "b2" / "macos-apps-mcp.app"
    now = datetime(2026, 12, 10, 9, 0, 0, tzinfo=UTC)
    fake_host(monkeypatch)
    assert vm_acceptance.make_build2(app, dest, "id", now).endswith("09:00:00Z")
    dest2 = tmp_path / "b3" / "macos-apps-mcp.app"
    fake_host(monkeypatch, fail=("--verify",))
    with pytest.raises(vm_tart.HarnessError, match="build 2 fails codesign"):
        vm_acceptance.make_build2(app, dest2, "id", now)


def test_results_only_skipped_key_cases_are_no_acceptance_run():
    text = suite(
        case("test_harness_smoke"),
        case("test_m10_open_finder", skipped("not available: no Finder")),
        case("test_m11_uncertain_outcome", skipped("not exercised: graceful stop")),
    )
    lines, harness = vm_acceptance.results(text)
    assert harness == "no key test ran"
    ran = suite(case("test_m10_open_finder", failure("AssertionError: no line")))
    assert vm_acceptance.results(ran)[1] is None  # a failed key test ran


def test_answers_reads_a_miss_but_never_an_interrupt(monkeypatch):
    def miss(argv, timeout=120, env=None):
        raise vm_tart.HarnessError("ssh did not finish in 15 s")

    monkeypatch.setattr(vm_tart, "_run", miss)
    assert vm_tart._answers(["ssh"], 15) is False

    def stop(argv, timeout=120, env=None):
        raise vm_tart.Interrupted("interrupted")

    monkeypatch.setattr(vm_tart, "_run", stop)
    with pytest.raises(vm_tart.Interrupted):
        vm_tart._answers(["ssh"], 15)


def test_main_interrupt_in_a_wait_keeps_the_clone_and_runs_no_pytest(
    fake_run, monkeypatch
):
    import signal
    import subprocess

    tries = []

    def run(argv, timeout=120, env=None):  # the signal lands in the first ssh try
        tries.append(argv)
        if len(tries) == 1:
            vm_acceptance.on_signal(signal.SIGTERM, None)
        return subprocess.CompletedProcess(argv, 0, "", "")

    def up(name, share, need_manifest=True):
        vm_tart._wait_ssh("admin@vm", 60)
        return "admin@vm"

    monkeypatch.setattr(vm_tart, "_run", run)
    monkeypatch.setattr(vm_tart, "up", up)
    monkeypatch.setattr(vm_tart.time, "sleep", lambda s: None)
    assert vm_acceptance.main(argv(fake_run)) == 2
    assert fake_run["pytest"] == [] and fake_run["down"] == [True]
    out = (fake_run["evidence"] / "vm-results.md").read_text()
    assert out.endswith("harness: error: interrupted\n")


def test_main_failed_down_with_an_os_error(fake_run, monkeypatch, capsys):
    def down(name, keep=False):
        raise OSError("no tart")

    monkeypatch.setattr(vm_tart, "down", down)
    assert vm_acceptance.main(argv(fake_run)) == 2
    out = capsys.readouterr().out.splitlines()
    assert out[-1] == "harness: error: the clone was not cleaned up: OSError"


def test_main_stdout_error_after_the_record_keeps_the_label(
    fake_run, monkeypatch, capsys
):
    import builtins

    real = builtins.print

    def print_(*args, **kw):
        if str(args[0]).startswith("record:"):
            raise BrokenPipeError("stdout closed")
        real(*args, **kw)

    monkeypatch.setattr(builtins, "print", print_)
    assert vm_acceptance.main(argv(fake_run)) == 0
    out = (fake_run["evidence"] / "vm-results.md").read_text()
    assert out.endswith("harness: ok\n")
    assert capsys.readouterr().out.splitlines()[-1] == "harness: ok"


def test_main_closed_stdout_keeps_the_exit_code(fake_run, monkeypatch):
    import builtins

    def print_(*args, **kw):
        raise BrokenPipeError("stdout closed")

    monkeypatch.setattr(builtins, "print", print_)
    assert vm_acceptance.main(argv(fake_run)) == 0  # the record is the result
    out = (fake_run["evidence"] / "vm-results.md").read_text()
    assert out.endswith("harness: ok\n")


def test_main_closed_stdout_pipe_keeps_the_exit_code(tmp_path):
    """A real closed pipe: print is buffered there, so without a flush in the guarded
    block the error comes at the exit flush and Python exits 120."""
    import os
    import subprocess
    import sys

    read, write = os.pipe()
    os.close(read)  # the reader ended before the runner wrote a line
    script = Path(vm_acceptance.__file__)
    bad = ["--build1", str(tmp_path / "none.app"), "--evidence", str(tmp_path / "ev")]
    try:
        done = subprocess.run(
            [sys.executable, str(script), *bad],
            stdout=write,
            stderr=subprocess.PIPE,
            text=True,
            timeout=60,
        )
    finally:
        os.close(write)
    assert done.returncode == 2, done.stderr  # build 1 is not an app bundle
    assert "BrokenPipeError" not in done.stderr


def test_main_swallowed_interrupt_keeps_the_clone(fake_run, monkeypatch):
    import signal

    def grants(dest):  # a step that swallowed the Interrupted of a signal
        with contextlib.suppress(vm_tart.HarnessError):
            vm_acceptance.on_signal(signal.SIGTERM, None)

    monkeypatch.setattr(vm_acceptance, "grants_check", grants)
    assert vm_acceptance.main(argv(fake_run)) == 2
    assert fake_run["down"] == [True]  # the interrupt keeps the clone
    out = (fake_run["evidence"] / "vm-results.md").read_text()
    assert out.endswith("harness: error: interrupted\n")


@pytest.mark.parametrize(
    ("text", "word"),
    [("passed\n", "passed"), (" failed ", "failed"), ("not run", "not run")],
)
def test_private_word(text, word):
    assert vm_acceptance.private_word(text) == word


@pytest.mark.parametrize("text", ["", "ok", "passed\nextra", "PASSED", "not  run"])
def test_private_word_refuses_any_other_output(text):
    with pytest.raises(vm_tart.HarnessError) as caught:
        vm_acceptance.private_word(text)
    assert str(caught.value) == "the private runner gave no valid word"


def test_results_m19_from_the_hook():
    unset = skipped("the private runner is not set")
    lines, harness = vm_acceptance.results(
        suite(case("test_m10_x"), case("test_m19_private_checks", unset))
    )
    assert (lines["m19"], harness) == ("not run", None)
    failed = failure("AssertionError: the private checks failed&#10;assert x")
    lines, _ = vm_acceptance.results(
        suite(case("test_m10_x"), case("test_m19_private_checks", failed))
    )
    assert lines["m19"] == "failed: the private checks failed"


def test_private_problem(tmp_path):
    runner = tmp_path / "runner"
    runner.write_text("#!/bin/sh\necho not run\n")
    runner.chmod(0o644)
    var = "MACOS_APPS_VM_PRIVATE_RUNNER"
    no_build2 = "the private checks are required and no private build 2 was given"
    no_runner = "the private checks are required and the private runner is not set"
    b2 = Path("/b2.app")
    assert vm_acceptance.private_problem({}, False, None) is None
    assert vm_acceptance.private_problem({var: str(runner)}, True, None) == no_build2
    for env in ({}, {var: ""}, {var: str(runner)}, {var: str(tmp_path / "no")}):
        assert vm_acceptance.private_problem(env, True, b2) == no_runner
    assert vm_acceptance.private_problem({var: str(tmp_path)}, True, b2) == no_runner
    runner.chmod(0o755)
    assert vm_acceptance.private_problem({var: str(runner)}, True, b2) is None


@pytest.mark.parametrize(
    ("lines", "problem"),
    [
        ({"m19": "passed"}, None),
        ({"m19": "failed: the private checks failed"}, None),
        ({"m19": "not run"}, "the private checks were required and did not run"),
        ({"m19": "not exercised"}, "the private checks were required and did not run"),
        ({}, "the private checks were required and did not run"),
    ],
)
def test_required_m19(lines, problem):
    assert vm_acceptance.required_m19(lines) == problem


@pytest.mark.parametrize(
    ("extra", "line"),
    [
        ((), "the private checks are required and no private build 2 was given"),
        (
            ("--build2", "/b2.app"),
            "the private checks are required and the private runner is not set",
        ),
    ],
)
def test_main_require_private_refuses_before_any_clone(
    fake_run, monkeypatch, capsys, extra, line
):
    monkeypatch.delenv("MACOS_APPS_VM_PRIVATE_RUNNER", raising=False)
    assert vm_acceptance.main(argv(fake_run, "--require-private", *extra)) == 2
    assert fake_run["up"] == []
    assert capsys.readouterr().out.splitlines()[-1] == f"harness: error: {line}"


def test_main_require_private_needs_an_m19_result(fake_run, monkeypatch, tmp_path):
    runner = tmp_path / "runner"
    runner.write_text("#!/bin/sh\n")
    runner.chmod(0o755)
    monkeypatch.setenv("MACOS_APPS_VM_PRIVATE_RUNNER", str(runner))
    more = ("--build2", "/b2.app", "--require-private")
    fake_run["junit"] = suite(
        case("test_m10_x"),
        case("test_m19_private_checks", skipped("the private runner is not set")),
    )
    assert vm_acceptance.main(argv(fake_run, *more)) == 2
    out = (fake_run["evidence"] / "vm-results.md").read_text()
    assert out.endswith(
        "harness: error: the private checks were required and did not run\n"
    )
    assert "m10: not run" in out  # under a harness error no key reads passed
    fake_run["junit"] = suite(case("test_m10_x"), case("test_m19_private_checks"))
    fake_run["evidence"] = tmp_path / "ev2"
    assert vm_acceptance.main(argv(fake_run, *more)) == 0


def fake_runner(folder: Path, body: str) -> str:
    """A test runner of the private checks: a shell script in a temporary folder."""
    folder.mkdir(parents=True, exist_ok=True)
    runner = folder / "runner"
    runner.write_text("#!/bin/sh\n" + body + "\n")
    runner.chmod(0o755)
    return str(runner)


@pytest.mark.parametrize(
    ("body", "word"),
    [
        ("echo passed", "passed"),
        ("echo failed; exit 0", "failed"),
        ("echo 'not run'", "not run"),
    ],
)
def test_private_result_reads_the_word_of_a_clean_exit(tmp_path, body, word):
    assert (
        vm_acceptance.private_result(fake_runner(tmp_path, body), "admin@vm", 10)
        == word
    )


@pytest.mark.parametrize(
    "body",
    [
        "echo passed; exit 1",  # a non-zero exit
        'echo passed; kill -9 "$$"',  # a signal
        "printf 'pass\\377ed'",  # bytes that are not UTF-8
        "echo passed; echo extra",
    ],
)
def test_private_result_refuses_any_other_end(tmp_path, body):
    with pytest.raises(vm_tart.HarnessError) as caught:
        vm_acceptance.private_result(fake_runner(tmp_path, body), "admin@vm", 10)
    assert str(caught.value) == "the private runner gave no valid word"


def test_private_result_refuses_a_runner_that_does_not_start(tmp_path):
    runner = fake_runner(tmp_path, "echo passed")
    Path(runner).write_text("#!/nonexistent/sh\necho passed\n")
    with pytest.raises(vm_tart.HarnessError, match="^the private runner gave no"):
        vm_acceptance.private_result(runner, "admin@vm", 10)


def test_private_result_kills_the_group_at_the_bound(tmp_path):
    import os
    import time

    pid_file = tmp_path / "grandchild.pid"
    body = f"sleep 60 & echo $! > {pid_file}; echo passed"  # the child keeps stdout
    start = time.monotonic()
    with pytest.raises(vm_tart.HarnessError, match="no valid word"):
        vm_acceptance.private_result(fake_runner(tmp_path / "r", body), "admin@vm", 2)
    assert time.monotonic() - start < 10
    grandchild = int(pid_file.read_text())
    end = time.monotonic() + 5
    while time.monotonic() < end:  # launchd reaps it after the kill
        try:
            os.kill(grandchild, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        pytest.fail("the runner's child outlived the bound")


def test_m19_leaves_no_output_in_a_pytest_traceback(tmp_path, monkeypatch):
    """A real pytest run of the real test_m19 path, with the environment of the
    runner's child and `PYTEST_ADDOPTS=--full-trace` set in the parent (it would show
    the hidden frames): the runner's output and its path are in no file (D-51)."""
    import subprocess
    import sys

    marker = "ZQ7-RUNNER-OUTPUT"
    runner = fake_runner(tmp_path / "hidden-xk3", f"echo {marker}; echo '{marker}' >&2")
    monkeypatch.setenv("PYTEST_ADDOPTS", "--full-trace")
    monkeypatch.setenv("MACOS_APPS_VM_PRIVATE_RUNNER", runner)
    test = tmp_path / "test_hook.py"
    test.write_text(
        "from types import SimpleNamespace\n\n"
        "import tests.device.vm.test_90_private as t90\n\n\n"
        "def test_hook(monkeypatch):\n"
        "    monkeypatch.setattr(t90, 'ensure_installed', lambda vm, a: 'build2')\n"
        "    t90.test_m19_private_checks(SimpleNamespace(dest='admin@vm'))\n"
    )
    out = tmp_path / "out"
    out.mkdir()
    env = vm_acceptance.child_env("admin@vm", "mcp-run-20261210-000000", out)
    env["PYTHONPATH"] = str(vm_acceptance.REPO)
    done = subprocess.run(
        [sys.executable, "-m", "pytest", str(test), "-q", "-p", "no:cacheprovider"]
        + ["-c", "/dev/null", "--rootdir", str(tmp_path)]
        + [f"--junitxml={out / 'junit.xml'}"],
        cwd=out,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    (out / "pytest.log").write_text(done.stdout + done.stderr)
    junit = (out / "junit.xml").read_text()
    assert "HarnessError: the private runner gave no valid word" in junit
    for f in out.iterdir():
        text = f.read_text()
        assert marker not in text and "hidden-xk3" not in text, f.name


@pytest.mark.parametrize(
    ("word", "outcome"),
    [("passed", None), ("failed", AssertionError), ("not run", "skip"), (None, "skip")],
)
def test_m19_maps_each_word_of_the_runner(tmp_path, monkeypatch, word, outcome):
    from types import SimpleNamespace

    from tests.device.vm import test_90_private as t90

    installed = []
    monkeypatch.setattr(t90, "ensure_installed", lambda vm, a: installed.append(a))
    if word is None:
        monkeypatch.delenv("MACOS_APPS_VM_PRIVATE_RUNNER", raising=False)
    else:
        runner = fake_runner(tmp_path, f"echo '{word}'")
        monkeypatch.setenv("MACOS_APPS_VM_PRIVATE_RUNNER", runner)
    vm = SimpleNamespace(dest="admin@vm")
    if outcome is None:
        assert t90.test_m19_private_checks(vm) is None
    elif outcome == "skip":
        with pytest.raises(pytest.skip.Exception):
            t90.test_m19_private_checks(vm)
    else:
        with pytest.raises(outcome, match="the private checks failed"):
            t90.test_m19_private_checks(vm)
    assert installed == ([] if word is None else [("build2",)])


def test_private_result_kills_the_group_on_an_interrupt(tmp_path):
    """An interrupt of the caller inside the wait: the runner's group is gone."""
    import os
    import signal
    import time

    pid_file = tmp_path / "sleep.pid"
    runner = fake_runner(tmp_path / "r", f"sleep 40 & echo $! > {pid_file}; wait")

    def interrupt(signum, frame):
        raise KeyboardInterrupt

    old = signal.signal(signal.SIGALRM, interrupt)
    signal.setitimer(signal.ITIMER_REAL, 1.0)
    try:
        with pytest.raises(KeyboardInterrupt):
            vm_acceptance.private_result(runner, "admin@vm", 30)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)
    pid = int(pid_file.read_text())
    end = time.monotonic() + 5
    try:
        while time.monotonic() < end:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.1)
        pytest.fail("the runner's group outlived the interrupt")
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)


def test_child_env_drops_what_changes_pytest_or_asserts(monkeypatch):
    names = ("PYTHONOPTIMIZE", "PYTEST_ADDOPTS", "PYTEST_PLUGINS", "PYTEST_DEBUG")
    for name in names:
        monkeypatch.setenv(name, "1")
    monkeypatch.setenv("PYTHONPATH", "/kept")
    env = vm_acceptance.child_env("admin@vm", "mcp-run-20261210-000000", Path("/e"))
    assert not [k for k in env if k in names or k.startswith("PYTEST_")]
    assert env["PYTHONPATH"] == "/kept"
