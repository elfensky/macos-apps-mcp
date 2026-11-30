"""Write the first failure of a check to the GitHub job summary or an annotation.

ci-and-releases § Measure CI before changing it asks for the failed check, the file and
the first error to reach `$GITHUB_STEP_SUMMARY` or an annotation, so a red run names its
cause without a log search. Two entry points, both local and in CI:

    uv run pytest -o junit_family=xunit1 --junitxml=reports/ci.xml
    uv run python scripts/ci_failure_summary.py reports/ci.xml

    uv run python scripts/ci_failure_summary.py --ruff-format

The report entry point writes the summary and always exits 0: a summary must never
decide the outcome of the check that wrote it. A report that was never written says so,
because pytest can stop in a conftest before it reports. The `--ruff-format` entry point
runs the format check itself, keeps ruff's output, writes the file as an annotation, and
returns ruff's exit code. CI writes `-o junit_family=xunit1`, the family that carries
`file` and `line`.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

_BAD = ("failure", "error")
_ERROR_CAP = 500


def _first_error(node: ET.Element, kind: str) -> str:
    """The first raised ("E") line, else the message, else the text's first line."""
    message = (node.get("message") or "").strip()
    lines = (node.text or "").splitlines()
    raised = [ln.strip() for ln in lines if ln.startswith(("E ", "E\t"))]
    if raised:
        return raised[0][1:].strip()
    if message and message != "collection failure":
        return message
    first = [ln.strip() for ln in lines if ln.strip()]
    return first[0] if first else (message or kind)


def first_failure(report: Path) -> tuple[str, str, str] | None:
    """`(check, file:line, first error)` of the first failing or erroring case."""
    root = ET.parse(report).getroot()
    for case in root.iter("testcase"):
        for kind in _BAD:
            node = case.find(kind)
            if node is None:
                continue
            where = case.get("file") or case.get("classname", "")
            if case.get("line"):
                # pytest's junit line is 0-based; a reader counts from 1.
                where = f"{where}:{int(case.get('line')) + 1}"
            check = f"{case.get('classname', '')}::{case.get('name', '')}".lstrip(":")
            return check, where, _first_error(node, kind)
    return None


def _changed_files(diff: str) -> list[str]:
    """The files of a unified diff: each `---` header paired with its `+++`."""
    lines = diff.splitlines()
    return [
        line[4:].strip()
        for line, after in zip(lines, lines[1:], strict=False)
        if line.startswith("--- ") and after.startswith("+++ ")
    ]


def ruff_format() -> int:
    """Run the format check, keep its output, annotate its first file, keep its exit."""
    proc = subprocess.run(
        ["ruff", "format", "--check", "--diff", "."],
        capture_output=True,
        text=True,
        check=False,
    )
    sys.stdout.write(proc.stdout)
    sys.stderr.write(proc.stderr)
    if proc.returncode == 0:
        return 0
    files = _changed_files(proc.stdout)
    if not files:
        detail = proc.stderr.strip() or proc.stdout.strip() or "no output"
        first = detail.splitlines()[0]
        print(f"::error::ruff format exited {proc.returncode}: {first}")
        return proc.returncode
    print(f"::error file={files[0]},line=1::ruff would reformat {len(files)} file(s)")
    return proc.returncode


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", nargs="?", type=Path, help="JUnit XML from pytest")
    parser.add_argument(
        "--ruff-format",
        action="store_true",
        help="run ruff format --check instead of reading a report",
    )
    args = parser.parse_args(argv)
    if args.ruff_format:
        return ruff_format()
    if args.report is None:
        parser.error("give a JUnit report, or --ruff-format")
    if not args.report.is_file():
        print("## Failed check: `pytest`\n")
        print(f"- report: `{args.report}` was not written")
        print("- cause: pytest stopped before it could report, as in a conftest import")
        return 0
    try:
        found = first_failure(args.report)
    except ET.ParseError as exc:
        print(f"## Failed check: `pytest`\n\n`{args.report}` is not readable: {exc}")
        return 0
    if found is None:
        return 0
    check, where, error = found
    error = error[:_ERROR_CAP].replace("`", "'")
    print("## Failed check: `pytest`\n")
    print(f"- test: `{check}`")
    print(f"- file: `{where}`")
    print(f"- first error: `{error}`")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
