"""Write the first failure of a JUnit report to the GitHub job summary.

ci-and-releases § Measure CI before changing it asks for the failed check, the file and
the first error to reach `$GITHUB_STEP_SUMMARY` or an annotation, so a red run names its
cause without a log search. CI writes `-o junit_family=xunit1`, because that family
carries the `file` and `line` attributes. Reproduce it locally:

    uv run pytest -o junit_family=xunit1 --junitxml=reports/ci.xml
    uv run python scripts/ci_failure_summary.py reports/ci.xml

Prints nothing and exits 0 when the report is absent or holds no failure: the summary
must never decide the outcome of the check that wrote it.
"""

from __future__ import annotations

import argparse
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

_BAD = ("failure", "error")
_ERROR_CAP = 500


def _first_error(node: ET.Element, kind: str) -> str:
    """The message, or the raised line when a collection error's message is generic."""
    message = (node.get("message") or "").strip()
    lines = (node.text or "").strip().splitlines()
    raised = [ln.strip() for ln in lines if ln.strip().startswith("E ")]
    if raised:
        return raised[0][2:].strip()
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
                where = f"{where}:{case.get('line')}"
            check = f"{case.get('classname', '')}::{case.get('name', '')}".lstrip(":")
            return check, where, _first_error(node, kind)
    return None


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, help="JUnit XML from pytest --junitxml")
    args = parser.parse_args(argv)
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
