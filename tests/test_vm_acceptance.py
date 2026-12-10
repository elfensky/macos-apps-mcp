"""The acceptance runner of the VM harness: the JUnit mapping, the record, grammar."""

import re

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
    lines, harness = vm_acceptance.results(suite(case("test_m12_x", skipped(message))))
    assert harness is None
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
    lines, harness = vm_acceptance.results(suite(case("test_harness_smoke")))
    assert harness is None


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
    seen: dict[str, list] = {"up": [], "down": [], "pytest": [], "build2": []}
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
        return suite(*(case(f"test_{k.replace('-', '_')}") for k in vm_tart.KEYS))

    def ok(*args, **kwargs):
        return None

    monkeypatch.setattr(vm_tart, "tart", tart)
    monkeypatch.setattr(vm_tart, "up", up)
    monkeypatch.setattr(
        vm_tart, "down", lambda name, keep=False: seen["down"].append(keep)
    )
    monkeypatch.setattr(vm_acceptance, "read_build", lambda app, label: "abc1234 t")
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
        return ""

    monkeypatch.setattr(vm_acceptance, "run_pytest", interrupted)
    assert vm_acceptance.main(argv(fake_run)) == 2
    out = (fake_run["evidence"] / "vm-results.md").read_text()
    assert out.endswith("harness: error: interrupted\n")
    assert fake_run["down"] == [True]


def test_on_signal_sets_the_reason():
    import signal

    vm_acceptance._STATE.update(reason=None, child=None)
    with pytest.raises(vm_tart.HarnessError):
        vm_acceptance.on_signal(signal.SIGINT, None)
    assert vm_acceptance._STATE["reason"] == "interrupted"
    vm_acceptance.on_signal(signal.SIGINT, None)  # a second signal does not raise
    vm_acceptance._STATE.update(reason=None, child=None)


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
