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
    text = suite(case("test_m14_x", error("HarnessError: a@b.test")))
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
    text = suite(case("test_m13_x", failure("AssertionError: sent to x@y.test")))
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
    private = [*out[:15], "build2: x@y.test", *out[16:]]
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
