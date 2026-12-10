"""The acceptance run of a release candidate in a clone of the golden VM (Phase 05.13).

    uv run python scripts/vm_acceptance.py --build1 <app> [--build2 <app>] \\
        --evidence <dir> [--keep]
    uv run python scripts/vm_acceptance.py --build1 <app> --evidence <dir> --select EXPR
    uv run python scripts/vm_acceptance.py --results-from <vm-junit.xml>

One command, unattended (D-03, D-31): preflight the builds, clone `mcp-golden`, assert
the start state (postfix, doctor() 12 of 12), run `pytest -m vm` with JUnit XML, write
`vm-results.md` and delete the clone (D-32 to D-37). A broken VM, grant or fixture is a
harness error (D-06): the record then ends `harness: error: <reason>`, no key reads
`passed`, and the clone is kept for inspection.

Every line of the record passes `vm_tart.public_line` (D-56). The runner never reads
the dashboard key file and never prints a URL (D-54). It reads the tests' JUnit XML
only and imports no test code. Exit code: 0 `harness: ok` with no failed line, 1
`harness: ok` with a failed line, 2 a harness error.

With no `--build2` the run makes build 2 as a re-signed copy of build 1 with a new
build stamp. `--select EXPR` passes `-k EXPR` to pytest for the dev loop and ends the
record `harness: error: partial run (--select)`, so a partial run never reads as a
gate pass. `--results-from` prints the mapped lines of a JUnit file and touches no VM.

The private checks (D-51, D-61): `MACOS_APPS_VM_PRIVATE_RUNNER` names their runner,
which test_90 calls with the ssh destination; it prints one word. `--require-private`
refuses a run with no `--build2` or no runner, and a run whose `m19` did not run.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import re
import signal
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
ENTITLEMENTS = REPO / "packaging/entitlements.plist"
NO_TEST = "no vm test ran"
PARTIAL = "partial run (--select)"
INTERRUPTED = "interrupted"
MIN_SCREEN_BYTES = 50_000
PYTEST_BOUND_S = 7200
DOCTOR_BOUND_S = 60
KEY_LINE = re.compile(
    r"^(m10|m11|m12|m13|m14|m15|m16|m17|m19|open-finder|open-dock|open-spotlight"
    r"|open-first|open-again): "
    r"(passed|failed: .+|not exercised|not available: .+|not run)$"
)
TAIL = ("build1", "build2", "started", "ended")
HARNESS_LINE = re.compile(r"^harness: (ok|error: .+)$")
PRIVATE_VAR = "MACOS_APPS_VM_PRIVATE_RUNNER"
PRIVATE_WORDS = ("passed", "failed", "not run")
PRIVATE_BOUND_S = 1800
NO_WORD = "the private runner gave no valid word"
NO_PRIVATE_BUILD = "the private checks are required and no private build 2 was given"
NO_RUNNER = "the private checks are required and the private runner is not set"
PRIVATE_NOT_RUN = "the private checks were required and did not run"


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


def _harness_names() -> set[str]:
    """HarnessError and its subclasses (NoIdentityRoute): the exception names that
    mark a broken VM, grant or fixture in a failure message."""
    names, todo = set(), [HarnessError]
    while todo:
        cls = todo.pop()
        names.add(cls.__name__)
        todo += cls.__subclasses__()
    return names


def _is_harness(message: str) -> bool:
    head = message.split(":", 1)[0].strip().rsplit(".", 1)[-1]
    return "HarnessError" in message or head in _harness_names()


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
        if not item.get("name"):
            # pytest.exit(), a KeyboardInterrupt or a SIGINT ends the session and
            # leaves a <testcase> with no name: the run is partial (D-06)
            harness = harness or "the pytest session ended early"
            continue
        name = item.get("name", "").split("[", 1)[0]
        err, fail, skip = (item.find(t) for t in ("error", "failure", "skipped"))
        if err is not None or (
            fail is not None and _is_harness(fail.get("message") or "")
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
    ran = any(v == "passed" or v.startswith("failed") for v in sum(values.values(), []))
    if harness is None and not ran:
        # a smoke alone, or only skipped key cases, is not an acceptance run
        harness = "no key test ran"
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


# --- the private checks (pure) -------------------------------------------------------


def private_word(text: str) -> str:
    """The one word of the private runner's stdout (D-51). Any other output is a
    harness error whose text is constant: no private text reaches the record."""
    __tracebackhide__ = True  # pytest prints no frame whose argument is the output
    word = text.strip()
    if word not in PRIVATE_WORDS:
        raise HarnessError(NO_WORD) from None
    return word


def _private_stdout(runner: str, dest: str, bound: float) -> str | None:
    """The runner's stdout when it exited 0 within the bound; else None. Only an
    interrupt raises through it. The runner runs in its own process group, killed
    whole at the bound or on any other end of the wait: no runner outlives the hook
    against a kept clone, and a child that keeps stdout open ends with it."""
    try:
        child = subprocess.Popen(
            [runner, dest],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,  # it may hold private text: never read
            start_new_session=True,
        )
    except Exception:  # its text names the runner path
        return None
    try:
        out, _ = child.communicate(timeout=bound)
    except BaseException as exc:  # the bound, an interrupt, any other end of the wait
        with contextlib.suppress(OSError):  # the leader is not reaped yet: its group
            os.killpg(child.pid, signal.SIGKILL)
        child.stdout.close()
        child.wait()
        if isinstance(exc, subprocess.TimeoutExpired):
            return None
        raise
    if child.returncode != 0:  # a non-zero exit or a signal: no result
        return None
    return out.decode("utf-8", errors="replace")


def private_result(runner: str, dest: str, bound: float = PRIVATE_BOUND_S) -> str:
    """Run the private runner against the clone and return its word (D-51). A failed
    start, a non-zero exit, a signal, the bound or any other output is the constant
    HarnessError; pytest prints no frame that holds the runner path or its output."""
    __tracebackhide__ = True
    out = _private_stdout(runner, dest, bound)
    if out is None:
        raise HarnessError(NO_WORD)
    return private_word(out)


def private_runner(env) -> str | None:
    """The private runner that the environment names, when it is an executable file."""
    path = env.get(PRIVATE_VAR) or ""
    return path if os.path.isfile(path) and os.access(path, os.X_OK) else None


def private_problem(env, require: bool, build2) -> str | None:
    """With `--require-private`: the private build and the private runner are given."""
    if not require:
        return None
    if not build2:
        return NO_PRIVATE_BUILD
    return None if private_runner(env) else NO_RUNNER


def required_m19(lines: dict[str, str]) -> str | None:
    """With `--require-private`: the private checks gave a result, passed or failed."""
    value = lines.get("m19", "")
    ran = value == "passed" or value.startswith("failed: ")
    return None if ran else PRIVATE_NOT_RUN


# --- the preflight (pure) ------------------------------------------------------------


def _field(text: str, name: str) -> str:
    """The value of the first `<name>=` line, stripped; empty when there is none."""
    for line in text.splitlines():
        if line.startswith(name + "="):
            return line.split("=", 1)[1].strip()
    return ""


def parse_team(text: str) -> str:
    """The TeamIdentifier of `codesign -dv --verbose=4` output (D-32)."""
    team = _field(text, "TeamIdentifier")
    if not team or team == "not set":
        raise HarnessError("team unreadable")
    return team


def parse_identity(text: str) -> str:
    """The signing identity: the first Authority line of `codesign -dvv` output.
    Unreadable is an error, so no re-sign ever runs with `-s ""` (D-06)."""
    identity = _field(text, "Authority")
    if not identity:
        raise HarnessError("signing identity unreadable")
    return identity


def parse_dr(text: str) -> str:
    """The designated requirement of `codesign -d -r-` output, from `designated =>`.
    Unreadable is an error, so two failed reads never compare equal (D-06)."""
    _, mark, rest = text.partition("designated =>")
    rest = rest.splitlines()[0].strip() if rest.strip() else ""
    if not mark or not rest:
        raise HarnessError("designated requirement unreadable")
    return f"designated => {rest}"


def dr_problem(*requirements: str) -> str | None:
    """None when every `parse_dr` result is the same. The team is never named."""
    return None if len(set(requirements)) == 1 else "designated requirement mismatch"


def new_stamp(old: str, now: datetime) -> str:
    """The stamp of build 2: the sha of build 1 and a new UTC time."""
    words = old.split()
    if not words:
        raise HarnessError("build 1 has no readable build stamp")
    stamp = f"{words[0]} {now.strftime('%Y-%m-%dT%H:%M:%SZ')}"
    if stamp == old:
        raise HarnessError("the new build stamp equals the one of build 1")
    return stamp


def evidence_problem(path: Path) -> str | None:
    """D-14: the evidence folder is new or empty, and outside every git work tree."""
    if path.exists() and (not path.is_dir() or any(path.iterdir())):
        return "the evidence folder exists and is not empty"
    near = path
    while not near.exists():
        near = near.parent
    done = subprocess.run(
        ["git", "-C", str(near), "rev-parse", "--is-inside-work-tree"],
        capture_output=True,
        text=True,
    )
    if done.returncode == 0 and done.stdout.strip() == "true":
        return "the evidence folder is inside a git work tree"
    return None


# --- the run -------------------------------------------------------------------------

_STATE: dict = {"reason": None, "child": None, "cleanup": False}
SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


def on_signal(signum, frame) -> None:
    """SIGINT, SIGTERM or SIGHUP: end the pytest child; the run writes `interrupted`
    and keeps the clone. Only the first signal before the clean-up raises; during the
    clean-up a signal is only recorded, so `down` always finishes."""
    first = _STATE["reason"] is None
    _STATE["reason"] = INTERRUPTED
    child = _STATE["child"]
    if child is not None and child.poll() is None:
        child.terminate()
    if first and not _STATE["cleanup"]:
        raise vm_tart.Interrupted(INTERRUPTED)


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


def sign_facts(app: Path, label: str) -> tuple[str, str, str]:
    """(team, designated requirement, signing identity) of a build, read on the host."""
    dv = _out(["codesign", "-dv", "--verbose=4", str(app)], f"{label}: codesign -dv")
    dr = _out(["codesign", "-d", "-r-", str(app)], f"{label}: codesign -d -r-")
    return parse_team(dv), parse_dr(dr), parse_identity(dv)


def make_build2(build1: Path, dest: Path, identity: str, now: datetime) -> str:
    """Build 2 as a copy of build 1 with a new stamp, re-signed by the identity of
    build 1 (A13). The stamp is sealed by the bundle signature, so it is re-signed
    and verified. Returns the new stamp."""
    stage(build1, dest)
    stamp_file = dest / STAMP_REL
    stamp = new_stamp(stamp_file.read_text().strip(), now)
    stamp_file.write_text(stamp + "\n")
    sign = ["codesign", "--force", "--timestamp=none", "--options", "runtime"]
    sign += ["--entitlements", str(ENTITLEMENTS), "-s", identity, str(dest)]
    _out(sign, "build 2 could not be re-signed")
    verify = ["codesign", "--verify", "--deep", "--strict", str(dest)]
    _out(verify, "build 2 fails codesign --verify --deep --strict")
    return stamp


def keep_awake() -> None:
    """The host display stays on while the runner lives (A11): the window capture."""
    subprocess.Popen(["caffeinate", "-d", "-w", str(os.getpid())])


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


def start_screen(name: str, evidence: Path) -> None:
    """The start screenshot of the clone window, taken on the host (D-05)."""
    shot = evidence / "screens" / "00-start.png"
    shot.parent.mkdir(parents=True, exist_ok=True)
    vm_tart.screenshot(name, shot)
    if not shot.is_file() or shot.stat().st_size < MIN_SCREEN_BYTES:
        raise HarnessError(
            "the VM window capture is empty (Screen Recording on the host?)"
        )


def golden_dr_check(dest: str, dr1: str) -> None:
    """The app in the golden has the designated requirement of build 1 (D-32)."""
    done = vm_tart.sh(dest, "codesign", "-d", "-r-", vm_tart.APP)
    golden = parse_dr((done.stdout or "") + (done.stderr or ""))
    if dr_problem(dr1, golden):
        raise HarnessError(
            "designated requirement mismatch: build 1 and the app in the golden"
        )


def grants_check(dest: str) -> None:
    """D-34, D-53: doctor() reads 12 of 12 within the bound."""
    vm_tart.start_apps(dest)
    report = vm_tart.doctor(dest, DOCTOR_BOUND_S)
    if not vm_tart.doctor_ok(report):
        summary = report.get("summary") or "no summary"
        raise HarnessError(f"grants missing or a prompt is pending: {summary}")


def run_pytest(
    evidence: Path, env: dict[str, str], select: str | None = None
) -> tuple[str, int]:
    """`pytest -m vm` in a child with the environment contract.
    Returns the JUnit text and the exit code of pytest."""
    junit = evidence / "vm-junit.xml"
    argv = ["uv", "run", "pytest", "-m", "vm", "-q", f"--junitxml={junit}"]
    if select:
        argv += ["-k", select]
    with (evidence / "pytest.log").open("wb") as log:
        child = subprocess.Popen(
            argv, cwd=REPO, env=env, stdout=log, stderr=subprocess.STDOUT
        )
        _STATE["child"] = child
        try:
            child.wait(timeout=PYTEST_BOUND_S)
        except subprocess.TimeoutExpired:
            child.terminate()
            child.wait()
            raise HarnessError(f"pytest did not finish in {PYTEST_BOUND_S} s") from None
        except BaseException:
            child.wait()  # on_signal ended it
            raise
        finally:
            _STATE["child"] = None
    return (junit.read_text() if junit.is_file() else ""), child.returncode


def pytest_problem(code: int) -> str | None:
    """pytest exits 0 (all passed), 1 (a test failed) or 5 (none collected) after a
    whole session; any other code (2 interrupted, 3 internal, 4 usage) is partial."""
    if code in (0, 1):
        return None
    return NO_TEST if code == 5 else f"pytest exited {code}"


def _changes_pytest(name: str) -> bool:
    """An environment variable that changes pytest's output or Python's asserts:
    `PYTEST_ADDOPTS=--full-trace` would print the frames that hide the private
    runner's output, and -O strips every assert, so a miss would read passed. The
    runner sets the pytest options it needs on its own command line."""
    return name.startswith("PYTEST_") or name == "PYTHONOPTIMIZE"


def child_env(dest: str, name: str, evidence: Path) -> dict[str, str]:
    """The environment contract of `tests/device/vm/conftest.py` (plan 04)."""
    share = vm_tart.GUEST_SHARE
    keep = {k: v for k, v in os.environ.items() if not _changes_pytest(k)}
    return {
        **keep,
        "MACOS_APPS_VM": "1",
        "MACOS_APPS_DEVICE_SSH": dest,
        "MACOS_APPS_VM_NAME": name,
        "MACOS_APPS_VM_EVIDENCE": str(evidence),
        "MACOS_APPS_VM_BUILD1": f"{share}/build1/{APP_NAME}",
        "MACOS_APPS_VM_BUILD2": f"{share}/build2/{APP_NAME}",
    }


def run(args: argparse.Namespace) -> int:
    _STATE.update(reason=None, child=None, cleanup=False)
    started = now_text()
    evidence = Path(args.evidence).expanduser().absolute()
    lines: dict[str, str] = {}
    harness: str | None = None
    builds = ("", "")
    name: str | None = None
    record: Path | None = None
    try:
        problem = private_problem(os.environ, args.require_private, args.build2)
        problem = problem or evidence_problem(evidence)  # before anything is written
        if problem:
            raise HarnessError(problem)
        b1 = read_build(Path(args.build1), "build 1")
        builds = (b1, "")
        if args.build2:
            builds = (b1, read_build(Path(args.build2), "build 2"))
            if builds[1] == b1:  # D-32: M11 needs a build change
                raise HarnessError("build 2 has the build stamp of build 1")
        problem = vm_tart.golden_problem(
            vm_tart.parse_list(vm_tart.tart("list", "--format", "json").stdout)
        )
        if problem:
            raise HarnessError(problem)
        evidence.mkdir(mode=0o700, parents=True, exist_ok=True)
        record = evidence / "vm-results.md"
        keep_awake()
        staging = evidence / "staging"
        app1 = staging / "build1" / APP_NAME
        app2 = staging / "build2" / APP_NAME
        stage(Path(args.build1), app1)
        team1, dr1, identity = sign_facts(app1, "build 1")
        if args.build2:
            stage(Path(args.build2), app2)
        else:
            builds = (b1, make_build2(app1, app2, identity, datetime.now(UTC)))
        team2, dr2, _ = sign_facts(app2, "build 2")
        if team1 != team2:
            raise HarnessError("build 2 has another team")
        problem = dr_problem(dr1, dr2)
        if problem:
            raise HarnessError(f"{problem}: build 1 and build 2")
        name = free_name(datetime.now(UTC))
        dest = vm_tart.up(name, staging)
        postfix_check(dest)
        start_screen(name, evidence)
        golden_dr_check(dest, dr1)
        grants_check(dest)
        env = child_env(dest, name, evidence)
        junit, code = run_pytest(evidence, env, args.select)
        lines, harness = results(junit)
        harness = harness or pytest_problem(code)
        if args.require_private:
            harness = harness or required_m19(lines)
        if args.select and harness is None:
            harness = PARTIAL
    except HarnessError as exc:
        harness = _STATE["reason"] or str(exc) or "a harness error"
    except Exception as exc:  # a bug must never leave `harness: ok` behind
        harness = _STATE["reason"] or f"the runner failed: {type(exc).__name__}"
    finally:
        _STATE["cleanup"] = True  # from here a signal is recorded, never raised
        ended = now_text()
        harness = harness or _STATE["reason"]  # an interrupt keeps the clone
        if name is not None:  # the clone first: a failed record must not strand it
            try:
                vm_tart.down(name, keep=args.keep or harness is not None)
            except Exception as exc:
                why = str(exc) if isinstance(exc, HarnessError) else type(exc).__name__
                harness = harness or f"the clone was not cleaned up: {why}"
        harness = harness or _STATE["reason"]
        if record is not None:
            try:
                write_record(record, lines, builds, started, ended, harness)
            except OSError as exc:
                harness = harness or f"the record was not written: {type(exc).__name__}"
            else:  # a stdout error is not a record error
                say(f"record: {record}")  # operator output, never recorded
        say(harness_line(harness))
    return exit_code(settle(lines, harness), harness)


def say(text: str) -> None:
    """Operator output; a closed stdout changes no exit code. The flush raises here,
    not at exit, where Python would exit 120; stdout then goes to /dev/null so the
    exit flush of the kept buffer finds no error."""
    try:
        print(text, flush=True)
    except OSError:
        if sys.stdout is sys.__stdout__:  # never the stream of a test's capture
            with contextlib.suppress(OSError):
                os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())


def results_from(path: Path) -> int:
    """Print the mapped lines of a JUnit file; no VM is touched."""
    lines, harness = results(path.read_text() if path.is_file() else "")
    for key in KEYS:
        say(f"{key}: {lines[key]}")
    say(harness_line(harness))
    return exit_code(lines, harness)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--build1", type=Path)
    ap.add_argument("--build2", type=Path, help="default: a re-signed copy of build 1")
    ap.add_argument("--evidence", type=Path)
    ap.add_argument("--keep", action="store_true", help="keep the clone at the end")
    ap.add_argument("--select", help="pass -k EXPR to pytest (a partial run)")
    ap.add_argument("--results-from", type=Path, help="map a JUnit file, no VM")
    ap.add_argument(
        "--require-private",
        action="store_true",
        help="the release merges a private fix: m19 must read passed or failed",
    )
    args = ap.parse_args(argv)
    if args.results_from:
        return results_from(args.results_from)
    if not args.build1 or not args.evidence:
        ap.error("--build1 and --evidence are required")
    for sig in SIGNALS:
        signal.signal(sig, on_signal)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
