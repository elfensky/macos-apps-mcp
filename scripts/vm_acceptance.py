"""The acceptance run of a release candidate in a clone of the golden VM (Phase 05.13).

    uv run python scripts/vm_acceptance.py --build1 <app> [--build2 <app>] \\
        --evidence <dir> [--keep]

One command, unattended (D-03, D-31): preflight the builds, clone `mcp-golden`, assert
the start state (postfix, doctor() 12 of 12), run `pytest -m vm` with JUnit XML, write
`vm-results.md` and delete the clone (D-32 to D-37). A broken VM, grant or fixture is a
harness error (D-06): the record then ends `harness: error: <reason>`, no key reads
`passed`, and the clone is kept for inspection.

Every line of the record passes `vm_tart.public_line` (D-56). The runner never reads
the dashboard key file and never prints a URL (D-54). It reads the tests' JUnit XML
only and imports no test code. Exit code: 0 `harness: ok` with no failed line, 1
`harness: ok` with a failed line, 2 a harness error.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from pathlib import Path

if __package__ in (None, ""):  # run as a script: put the repo root on the path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import vm_golden, vm_tart  # noqa: E402
from scripts.vm_tart import KEYS, HarnessError, public_line  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
APP_NAME = "macos-apps-mcp.app"
STAMP_REL = "Contents/lib/python3.14/site-packages/macos_apps_mcp/build_stamp"
NO_TEST = "no vm test ran"
PYTEST_BOUND_S = 7200
DOCTOR_BOUND_S = 60
KEY_LINE = re.compile(
    r"^(m10|m11|m12|m13|m14|m15|m16|m17|m19|open-finder|open-dock|open-spotlight"
    r"|open-first|open-again): "
    r"(passed|failed: .+|not exercised|not available: .+|not run)$"
)
TAIL = ("build1", "build2", "started", "ended")
HARNESS_LINE = re.compile(r"^harness: (ok|error: .+)$")


# --- the record (pure) ---------------------------------------------------------------


def _first_line(node: ET.Element) -> str:
    """The first non-empty line of a JUnit node's message, else of its text."""
    for source in (node.get("message") or "", node.text or ""):
        for line in source.splitlines():
            if line.strip():
                return line.strip()
    return ""


def _case_value(fail: ET.Element | None, skip: ET.Element | None) -> str:
    if fail is not None:
        text = _first_line(fail).removeprefix("AssertionError: ").strip()
        return "failed: " + public_line(text or "no message")
    if skip is not None:
        message = (skip.get("message") or "").strip().splitlines()
        message = message[0] if message else ""
        rest = message.removeprefix("not available: ").strip()
        if message.startswith("not available: ") and rest:
            return "not available: " + public_line(rest)
        if message.startswith("not exercised"):
            return "not exercised"
        return "not run"
    return "passed"


def _key_value(values: list[str]) -> str:
    """One key over its test cases: a failure, else a kept skip, else passed."""
    if not values:
        return "not run"
    for prefixes in (("failed: ",), ("not available: ", "not exercised")):
        hits = [v for v in values if v.startswith(prefixes)]
        if hits:
            return hits[0]
    return "not run" if "not run" in values else "passed"


def settle(lines: dict[str, str], harness: str | None) -> dict[str, str]:
    """The 14 keys in the order of KEYS; under a harness error no key reads passed."""
    out = {k: lines.get(k, "not run") for k in KEYS}
    if harness is not None:
        out = {k: "not run" if v == "passed" else v for k, v in out.items()}
    return out


def results(junit_text: str) -> tuple[dict[str, str], str | None]:
    """The 14 result values of a JUnit text and the harness reason (None: ok)."""
    if not junit_text.strip():
        return settle({}, NO_TEST), NO_TEST
    try:
        root = ET.fromstring(junit_text)
    except ET.ParseError:
        reason = "the JUnit file is not readable"
        return settle({}, reason), reason
    cases = list(root.iter("testcase"))
    if not cases:
        return settle({}, NO_TEST), NO_TEST
    harness: str | None = None
    values: dict[str, list[str]] = {k: [] for k in KEYS}
    for item in cases:
        name = (item.get("name") or "").split("[", 1)[0]
        err, fail, skip = (item.find(t) for t in ("error", "failure", "skipped"))
        if err is not None or (
            fail is not None and "HarnessError" in (fail.get("message") or "")
        ):
            # `err or fail` would be wrong: an Element with no children is falsy
            node = err if err is not None else fail
            harness = harness or public_line(_first_line(node) or "an error")
            continue
        key = vm_tart.key_of(name)
        value = _case_value(fail, skip)
        if key is None:
            if value != "passed" and harness is None:
                harness = public_line(f"{name} did not pass: {value}")
            continue
        values[key].append(value)
    lines = {k: _key_value(v) for k, v in values.items()}
    return settle(lines, harness), harness


def harness_line(reason: str | None) -> str:
    return "harness: ok" if reason is None else "harness: error: " + public_line(reason)


def write_record(
    path: Path,
    lines: dict[str, str],
    builds: tuple[str, str],
    started: str,
    ended: str,
    harness: str | None,
) -> None:
    """vm-results.md: 14 key lines in the order of KEYS, the builds, the times and one
    harness line. Every line passes public_line (D-36, D-56)."""
    settled = settle(lines, harness)
    out = [f"{k}: {settled[k]}" for k in KEYS]
    values = (*builds, started, ended)
    pairs = zip(TAIL, values, strict=True)
    out += [f"{name}: {public_line(v or 'unread')}" for name, v in pairs]
    out.append(harness_line(harness))
    path.write_text("\n".join(out) + "\n")


def record_problem(text: str) -> str | None:
    """Why a record breaks the grammar, naming the first bad line; None if it holds."""
    lines = text.splitlines()
    want = [*KEYS, *TAIL, "harness"]
    if len(lines) != len(want):
        return f"the record has {len(lines)} lines, need {len(want)}"
    for n, (line, name) in enumerate(zip(lines, want, strict=True), 1):
        ok = line.startswith(name + ": ") and public_line(line) == line
        if name in KEYS:
            ok = ok and KEY_LINE.match(line) is not None
        elif name == "harness":
            ok = ok and HARNESS_LINE.match(line) is not None
        if not ok:
            return f"line {n} is not a {name} line"
    return None


def exit_code(lines: dict[str, str], harness: str | None) -> int:
    if harness is not None:
        return 2
    return 1 if any(v.startswith("failed: ") for v in lines.values()) else 0


def now_text() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# --- the run -------------------------------------------------------------------------


def _out(argv: list[str], what: str, timeout: int = 300) -> str:
    """Run a host command; a non-zero exit is a HarnessError naming `what`.
    Returns stdout and stderr joined (codesign writes its display to stderr)."""
    done = vm_tart._run(argv, timeout)
    if done.returncode != 0:
        raise HarnessError(what)
    return (done.stdout or "") + (done.stderr or "")


def read_build(app: Path, label: str) -> str:
    """Preflight of one build on the host (D-32). Returns its build stamp."""
    if not (app / "Contents/Info.plist").is_file():
        raise HarnessError(f"{label} is not an app bundle")
    verify = ["codesign", "--verify", "--deep", "--strict", str(app)]
    _out(verify, f"{label} fails codesign --verify --deep --strict")
    plist = str(app / "Contents/Info.plist")
    bundle = _out(
        ["/usr/libexec/PlistBuddy", "-c", "Print :CFBundleIdentifier", plist],
        f"{label} has no bundle id",
    )
    if bundle.strip() != vm_tart.BUNDLE_ID:
        raise HarnessError(f"{label} has another bundle id")
    stamp = app / STAMP_REL
    if not stamp.is_file() or not stamp.read_text().strip():
        raise HarnessError(f"{label} has no build stamp")
    return stamp.read_text().strip()


def stage(app: Path, dest: Path) -> None:
    """Copy a build into the staging share with no quarantine flag (D-52)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    _out(["ditto", "--noqtn", str(app), str(dest)], "a build could not be staged")


def free_name(now: datetime) -> str:
    """A run name that no VM holds yet: two runs in one second get the same name."""
    name = vm_tart.run_name(now)
    vms = vm_tart.parse_list(vm_tart.tart("list", "--format", "json").stdout)
    if any(v.get("Name") == name for v in vms):
        raise HarnessError(f"a VM named {name} exists already")
    return name


def postfix_check(dest: str) -> None:
    """D-55: the mail path cannot leave the clone; port 25 answers."""
    g = vm_golden.Guest(dest)
    problem = vm_golden.postfix_problem(
        g.out("/usr/sbin/postconf", "-h", "relayhost") or "",
        g.out("/usr/sbin/postconf", "-h", "default_transport") or "",
        vm_golden._listeners(g, 25),
    )
    if problem is None and not vm_golden._port(g, 25):
        problem = "postfix port 25 is closed"
    if problem:
        raise HarnessError(problem)


def grants_check(dest: str) -> None:
    """D-34, D-53: doctor() reads 12 of 12 within the bound."""
    vm_tart.start_apps(dest)
    report = vm_tart.doctor(dest, DOCTOR_BOUND_S)
    if not vm_tart.doctor_ok(report):
        summary = report.get("summary") or "no summary"
        raise HarnessError(f"grants missing or a prompt is pending: {summary}")


def run_pytest(evidence: Path, env: dict[str, str]) -> str:
    """`pytest -m vm` in a child with the environment contract. Returns the JUnit."""
    junit = evidence / "vm-junit.xml"
    argv = ["uv", "run", "pytest", "-m", "vm", "-q", f"--junitxml={junit}"]
    with (evidence / "pytest.log").open("wb") as log:
        child = subprocess.Popen(
            argv, cwd=REPO, env=env, stdout=log, stderr=subprocess.STDOUT
        )
        try:
            child.wait(timeout=PYTEST_BOUND_S)
        except subprocess.TimeoutExpired:
            child.terminate()
            child.wait()
            raise HarnessError(f"pytest did not finish in {PYTEST_BOUND_S} s") from None
    return junit.read_text() if junit.is_file() else ""


def child_env(dest: str, name: str, evidence: Path) -> dict[str, str]:
    """The environment contract of `tests/device/vm/conftest.py` (plan 04)."""
    share = vm_tart.GUEST_SHARE
    return {
        **os.environ,
        "MACOS_APPS_VM": "1",
        "MACOS_APPS_DEVICE_SSH": dest,
        "MACOS_APPS_VM_NAME": name,
        "MACOS_APPS_VM_EVIDENCE": str(evidence),
        "MACOS_APPS_VM_BUILD1": f"{share}/build1/{APP_NAME}",
        "MACOS_APPS_VM_BUILD2": f"{share}/build2/{APP_NAME}",
    }


def run(args: argparse.Namespace) -> int:
    started = now_text()
    evidence = Path(args.evidence).expanduser().absolute()
    lines: dict[str, str] = {}
    harness: str | None = None
    builds = ("", "")
    name: str | None = None
    record: Path | None = None
    try:
        b1 = read_build(Path(args.build1), "build 1")
        b2 = read_build(Path(args.build2), "build 2")
        builds = (b1, b2)
        problem = vm_tart.golden_problem(
            vm_tart.parse_list(vm_tart.tart("list", "--format", "json").stdout)
        )
        if problem:
            raise HarnessError(problem)
        evidence.mkdir(mode=0o700, parents=True, exist_ok=True)
        record = evidence / "vm-results.md"
        staging = evidence / "staging"
        stage(Path(args.build1), staging / "build1" / APP_NAME)
        stage(Path(args.build2), staging / "build2" / APP_NAME)
        name = free_name(datetime.now(UTC))
        dest = vm_tart.up(name, staging)
        postfix_check(dest)
        grants_check(dest)
        lines, harness = results(run_pytest(evidence, child_env(dest, name, evidence)))
    except HarnessError as exc:
        harness = str(exc) or "a harness error"
    finally:
        if record is not None:
            write_record(record, lines, builds, started, now_text(), harness)
            print(f"record: {record}")  # operator output, never recorded
        print(harness_line(harness))
        if name is not None:
            try:
                vm_tart.down(name, keep=args.keep or harness is not None)
            except HarnessError as exc:
                print(harness_line(f"the clone was not cleaned up: {exc}"))
                harness = harness or "clean-up"
    return exit_code(settle(lines, harness), harness)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--build1", required=True, type=Path)
    ap.add_argument("--build2", required=True, type=Path)
    ap.add_argument("--evidence", required=True, type=Path)
    ap.add_argument("--keep", action="store_true", help="keep the clone at the end")
    return run(ap.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
