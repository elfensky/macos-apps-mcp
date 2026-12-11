"""Overlapping sidecar builds (#685): two threads build the same sidecar in one process.

Before the fix a rebuild deleted the sidecar file while another build held it open,
and the process died with SIGBUS. A SIGBUS must not end pytest, so every overlap runs
in a child process (``sys.executable``, explicit paths under ``tmp_path``, never the
real state folder). The child starts thread B only after thread A has parsed k files,
so the overlap is the same on every run (an event, not a sleep).
"""

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from macos_apps_mcp.adapters import mail_index
from tests.test_mail_index import _write_emlx

ROOT = Path(__file__).resolve().parent.parent
_N_BODIES = 80

# argv: mode root db k. Mode = (A rebuilds?, B rebuilds?) for r/n; "rs" = A rebuilds,
# B is a reader that loops fts_search until A ends.
_CHILD_BODIES = r"""
import json, sqlite3, sys, threading, time
from pathlib import Path
import macos_apps_mcp.adapters.mail_index as mi

mode, root, db, k = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), int(sys.argv[4])
seen, count, real = threading.Event(), [0], mi.parse_emlx


def parse(raw):
    if threading.current_thread().name == "A":
        count[0] += 1
        if count[0] == k:
            seen.set()
        time.sleep(0.002)
    return real(raw)


mi.parse_emlx = parse
errors = []


def build(rebuild):
    try:
        mi.build_body_index(mail_root=root, fts_db=db, rebuild=rebuild)
    except Exception as e:
        errors.append(repr(e))


stop = [False]


def reader():
    while not stop[0]:
        try:
            mi.fts_search(db, "word7")
        except Exception as e:
            errors.append("reader " + repr(e))
            time.sleep(0.01)


plan = {"rr": (True, True), "nr": (False, True), "rn": (True, False),
        "nn": (False, False), "rs": (True, None)}
a_rebuild, b_rebuild = plan[mode]
a = threading.Thread(target=build, args=(a_rebuild,), name="A")
if b_rebuild is None:
    b = threading.Thread(target=reader, name="B")
else:
    b = threading.Thread(target=build, args=(b_rebuild,), name="B")
a.start()
seen.wait(30)
b.start()
a.join()
stop[0] = True
b.join()
conn = sqlite3.connect(db)
print(json.dumps({
    "errors": errors,
    "integrity": conn.execute("PRAGMA integrity_check").fetchone()[0],
    "rows": conn.execute("SELECT count(*) FROM bodies").fetchone()[0],
}))
"""


def _run_child(program: str, *args: str) -> dict:
    proc = subprocess.run(
        [sys.executable, "-c", program, *args],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=ROOT,
    )
    assert proc.returncode == 0, (
        f"child {args[0]} exited {proc.returncode} (a SIGBUS reads -10): "
        f"{proc.stderr[-400:]}"
    )
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _mail_tree(tmp_path: Path, n: int) -> Path:
    msgs = tmp_path / "Mail/V10/a/INBOX.mbox/Data/Messages"
    msgs.mkdir(parents=True)
    for i in range(n):
        _write_emlx(msgs / f"{i}.emlx", f"<m{i}@x>", f"word{i} " * 50)
    return tmp_path / "Mail"


@pytest.mark.parametrize("mode", ["rr", "nr", "rn", "nn", "rs"])
def test_body_index_overlap_ends_clean(tmp_path, mode):
    root = _mail_tree(tmp_path, _N_BODIES)
    db = tmp_path / "mail_fts.sqlite"
    if mode in ("rr", "rn", "rs"):  # a rebuild needs an index to clear
        mail_index.build_body_index(mail_root=root, fts_db=db)
    out = _run_child(_CHILD_BODIES, mode, str(root), str(db), "10")
    assert out == {"errors": [], "integrity": "ok", "rows": _N_BODIES}


def test_body_rebuild_keeps_the_file_a_reader_holds(tmp_path):
    root = _mail_tree(tmp_path, 3)
    db = tmp_path / "mail_fts.sqlite"
    mail_index.build_body_index(mail_root=root, fts_db=db)
    inode = db.stat().st_ino
    held = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        assert held.execute("SELECT count(*) FROM bodies").fetchone()[0] == 3
        next(root.rglob("0.emlx")).unlink()
        mail_index.build_body_index(mail_root=root, fts_db=db, rebuild=True)
        assert db.stat().st_ino == inode  # the file is cleared in place, never replaced
        assert held.execute("SELECT count(*) FROM bodies").fetchone()[0] == 2
    finally:
        held.close()
