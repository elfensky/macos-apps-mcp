"""Overlapping sidecar builds (#685): two threads build the same sidecar in one process.

Before the fix a rebuild deleted the sidecar file while another build held it open,
and the process died with SIGBUS. A SIGBUS must not end pytest, so every overlap runs
in a child process (``sys.executable``, explicit paths under ``tmp_path``, never the
real state folder). The child starts thread B only after thread A has parsed k files,
so the overlap is the same on every run (an event, not a sleep).
"""

import json
import logging
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from macos_apps_mcp.adapters import mail_ids, mail_index
from macos_apps_mcp.errors import NativeError
from tests.test_mail_ids import ACCT, STORE, _fake_index
from tests.test_mail_ids import _write_emlx as _write_id_emlx
from tests.test_mail_index import _write_emlx

ROOT = Path(__file__).resolve().parent.parent
_N_BODIES = 80
_N_IDS = 200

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
errors, results = [], {}


def build(rebuild):
    try:
        res = mi.build_body_index(mail_root=root, fts_db=db, rebuild=rebuild)
        results[threading.current_thread().name] = res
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
    "b_indexed": results.get("B", {}).get("indexed"),
}))
"""


# argv: mode index side k. Same shape as _CHILD_BODIES; the trigger sits on the header
# read of the harvest.
_CHILD_IDS = r"""
import json, sqlite3, sys, threading, time
from pathlib import Path
import macos_apps_mcp.adapters.mail_ids as mids

mode, k = sys.argv[1], int(sys.argv[4])
index, side = Path(sys.argv[2]), Path(sys.argv[3])
seen, count, real = threading.Event(), [0], mids._read_message_id


def read(f):
    if threading.current_thread().name == "A":
        count[0] += 1
        if count[0] == k:
            seen.set()
        time.sleep(0.002)
    return real(f)


mids._read_message_id = read
errors = []


def build(rebuild):
    try:
        mids.build(index, sidecar_db=side, rebuild=rebuild)
    except Exception as e:
        errors.append(repr(e))


plan = {"rr": (True, True), "nr": (False, True), "rn": (True, False)}
a_rebuild, b_rebuild = plan[mode]
a = threading.Thread(target=build, args=(a_rebuild,), name="A")
b = threading.Thread(target=build, args=(b_rebuild,), name="B")
a.start()
seen.wait(30)
b.start()
a.join()
b.join()
conn = sqlite3.connect(side)
print(json.dumps({
    "errors": errors,
    "integrity": conn.execute("PRAGMA integrity_check").fetchone()[0],
    "rows": conn.execute("SELECT count(*) FROM global_ids").fetchone()[0],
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
    # Ordering: a waiting plain build skips every current file; a waiting rebuild
    # clears and indexes every file again, because it was asked for.
    b_indexed = {"rr": _N_BODIES, "nr": _N_BODIES, "rn": 0, "nn": 0, "rs": None}[mode]
    assert out == {
        "errors": [],
        "integrity": "ok",
        "rows": _N_BODIES,
        "b_indexed": b_indexed,
    }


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


def test_body_build_lock_wait_ends_in_native_error(tmp_path, monkeypatch, caplog):
    root = _mail_tree(tmp_path, 1)
    monkeypatch.setattr(mail_index, "_BUILD_WAIT_S", 0.05)
    caplog.set_level(logging.INFO, logger="macos_apps_mcp")
    assert mail_index._BUILD_LOCK.acquire(blocking=False)
    try:
        with pytest.raises(NativeError, match="another body-index build"):
            mail_index.build_body_index(
                mail_root=root, fts_db=tmp_path / "mail_fts.sqlite"
            )
    finally:
        mail_index._BUILD_LOCK.release()
    records = [r for r in caplog.records if r.name == "macos_apps_mcp"]
    assert [r.levelno for r in records] == [logging.INFO]


def test_body_build_releases_the_lock_after_an_error(tmp_path, monkeypatch):
    root = _mail_tree(tmp_path, 3)
    db = tmp_path / "mail_fts.sqlite"

    def boom(raw):
        raise RuntimeError("parse failed")

    with monkeypatch.context() as m:
        m.setattr(mail_index, "parse_emlx", boom)
        with pytest.raises(RuntimeError, match="parse failed"):
            mail_index.build_body_index(mail_root=root, fts_db=db)
    assert not mail_index._BUILD_LOCK.locked()
    res = mail_index.build_body_index(mail_root=root, fts_db=db)
    assert res["indexed"] == 3


def _ids_tree(tmp_path: Path, n: int) -> tuple[Path, Path]:
    """(index, sidecar): a fake Envelope Index and n message files under it."""
    v10 = tmp_path / "Mail" / "V10"
    index = v10 / "MailData" / "Envelope Index"
    data = v10 / ACCT / "INBOX.mbox" / STORE / "Data" / "0" / "Messages"
    data.mkdir(parents=True)
    _fake_index(
        index,
        [(1, f"imap://{ACCT}/INBOX")],
        [(i + 1, 1000 + i, 1, 0) for i in range(n)],
    )
    for i in range(n):
        _write_id_emlx(data / f"{i + 1}.emlx", f"<m{i}@x>")
    return index, tmp_path / "mail_ids.sqlite"


@pytest.mark.parametrize("mode", ["rr", "nr", "rn"])
def test_message_id_overlap_ends_clean(tmp_path, mode):
    index, side = _ids_tree(tmp_path, _N_IDS)
    if mode in ("rr", "rn"):  # a rebuild needs a mapping to clear
        mail_ids.build(index, sidecar_db=side)
    out = _run_child(_CHILD_IDS, mode, str(index), str(side), "10")
    assert out == {"errors": [], "integrity": "ok", "rows": _N_IDS}


def test_message_id_rebuild_keeps_the_file_a_reader_holds(tmp_path):
    index, side = _ids_tree(tmp_path, 5)
    mail_ids.build(index, sidecar_db=side)
    inode = side.stat().st_ino
    held = sqlite3.connect(f"file:{side}?mode=ro", uri=True)
    try:
        live = dict(held.execute("SELECT * FROM global_ids"))
        assert len(live) == 5
        other = sqlite3.connect(side)
        other.execute("INSERT INTO global_ids VALUES (999, '<stale@x>')")
        other.commit()
        other.close()
        mail_ids.build(index, sidecar_db=side, rebuild=True)
        assert side.stat().st_ino == inode  # cleared in place, never replaced
        assert dict(held.execute("SELECT * FROM global_ids")) == live
        meta = dict(held.execute("SELECT key, value FROM meta"))
        assert set(meta) == {"max_rowid_harvested", "built_at"}
    finally:
        held.close()


def test_message_id_build_lock_wait_ends_in_native_error(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(mail_ids, "_BUILD_WAIT_S", 0.05)
    caplog.set_level(logging.INFO, logger="macos_apps_mcp")
    assert mail_ids._BUILD_LOCK.acquire(blocking=False)
    try:
        with pytest.raises(NativeError, match="another Message-ID sidecar build"):
            mail_ids.build(tmp_path / "Envelope Index", sidecar_db=tmp_path / "s.db")
    finally:
        mail_ids._BUILD_LOCK.release()
    records = [r for r in caplog.records if r.name == "macos_apps_mcp"]
    assert [r.levelno for r in records] == [logging.INFO]


def test_message_id_build_releases_the_lock_after_an_error(tmp_path, monkeypatch):
    index, side = _ids_tree(tmp_path, 3)

    def boom(f):
        raise RuntimeError("read failed")

    with monkeypatch.context() as m:
        m.setattr(mail_ids, "_read_message_id", boom)
        with pytest.raises(RuntimeError, match="read failed"):
            mail_ids.build(index, sidecar_db=side)
    assert not mail_ids._BUILD_LOCK.locked()
    assert mail_ids.build(index, sidecar_db=side)["harvested"] == 3


def test_message_id_reader_sees_the_old_mapping_during_a_rebuild(tmp_path, monkeypatch):
    # The clear shares the harvest transaction: a reader between the clear and the
    # commit still sees the old complete mapping and its high-water mark.
    index, side = _ids_tree(tmp_path, 20)
    mail_ids.build(index, sidecar_db=side)
    real, seen = mail_ids._read_message_id, []

    def read(f):
        r = sqlite3.connect(f"file:{side}?mode=ro", uri=True)
        count = r.execute("SELECT count(*) FROM global_ids").fetchone()[0]
        r.close()
        seen.append((count, mail_ids.stored_high_water(side)))
        return real(f)

    monkeypatch.setattr(mail_ids, "_read_message_id", read)
    mail_ids.build(index, sidecar_db=side, rebuild=True)
    assert seen and set(seen) == {(20, 20)}


def test_body_clear_is_one_immediate_transaction(tmp_path):
    root = _mail_tree(tmp_path, 3)
    db = tmp_path / "mail_fts.sqlite"
    mail_index.build_body_index(mail_root=root, fts_db=db)
    conn = mail_index._fts_connect(db)
    trace = []
    conn.set_trace_callback(trace.append)
    mail_index._clear(conn)
    conn.close()
    top = [t for t in trace if not t.startswith("--")]
    # IMMEDIATE: a rebuild in a second process waits on busy_timeout instead of
    # failing at once with "database is locked" on the read-to-write upgrade.
    assert top[0].upper().startswith("BEGIN IMMEDIATE")
    assert top[-1].upper().startswith("COMMIT")


def test_body_build_closes_its_connection_when_the_clear_fails(tmp_path, monkeypatch):
    root = _mail_tree(tmp_path, 1)
    opened = []
    real = mail_index._fts_connect

    def connect(db):
        opened.append(real(db))
        return opened[-1]

    def boom(conn):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(mail_index, "_fts_connect", connect)
    monkeypatch.setattr(mail_index, "_clear", boom)
    with pytest.raises(sqlite3.OperationalError, match="locked"):
        mail_index.build_body_index(
            mail_root=root, fts_db=tmp_path / "mail_fts.sqlite", rebuild=True
        )
    with pytest.raises(sqlite3.ProgrammingError):
        opened[0].execute("SELECT 1")  # closed


def test_body_clear_that_fails_halfway_keeps_the_old_index(tmp_path, monkeypatch):
    # A fault after DROP + CREATE must roll the clear back, not reach the build's final
    # commit: an empty `bodies` beside a full `indexed_files` makes every later plain
    # build skip every file, and body search stays empty.
    root = _mail_tree(tmp_path, 3)
    db = tmp_path / "mail_fts.sqlite"
    mail_index.build_body_index(mail_root=root, fts_db=db)
    real = mail_index._fts_connect

    def faulty(path):
        conn = real(path)
        conn.execute(
            "CREATE TEMP TRIGGER boom BEFORE DELETE ON main.indexed_files "
            "BEGIN SELECT RAISE(ABORT, 'injected fault'); END"
        )
        return conn

    monkeypatch.setattr(mail_index, "_fts_connect", faulty)
    with pytest.raises(sqlite3.Error, match="injected fault"):
        mail_index.build_body_index(mail_root=root, fts_db=db, rebuild=True)
    conn = sqlite3.connect(db)
    try:
        counts = [
            conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
            for t in ("bodies", "indexed_files")
        ]
    finally:
        conn.close()
    assert counts == [3, 3]
    assert len(mail_index.fts_search(db, "word1")) == 1
