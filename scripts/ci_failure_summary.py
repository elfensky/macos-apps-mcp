"""Write the first failure of a check to the GitHub job summary or an annotation.

ci-and-releases § Measure CI before changing it asks for the failed check, the file and
the first error to reach `$GITHUB_STEP_SUMMARY` or an annotation, so a red run names its
cause without a log search. Two entry points, both local and in CI:

    uv run pytest -o junit_family=xunit1 --junitxml=reports/ci.xml
    uv run python scripts/ci_failure_summary.py reports/ci.xml

    uv run python scripts/ci_failure_summary.py --ruff-format

The report entry point writes the summary and always exits 0: a summary must never
decide the outcome of the check that wrote it. The `--ruff-format` entry point runs the
format check itself, writes the file as an annotation, and keeps ruff's exit code. CI
writes `-o junit_family=xunit1`, the family that carries `file` and `line`.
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


def ruff_format() -> int:
    """Run the format check, annotate its first file, and keep ruff's exit code."""
    proc = subprocess.run(
        ["ruff", "format", "--check", "--diff", "."],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode == 0:
        return 0
    files = [ln[4:].strip() for ln in proc.stdout.splitlines() if ln.startswith("--- ")]
    first = files[0] if files else "(not named by ruff)"
    print(f"::error file={first},line=1::ruff would reformat {len(files)} file(s)")
    print("## Failed check: `ruff format --check`\n")
    print(f"- file: `{first}`")
    print("- first error: this file is not formatted")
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
