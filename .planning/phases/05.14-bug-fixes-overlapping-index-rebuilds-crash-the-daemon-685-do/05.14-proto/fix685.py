"""Reference shape for the #685 fix (prototype, NOT the package code; the plan ports it).

What changes against mail_index.build_body_index:
  1. ONE process lock around the whole build (module level, next to the function).
  2. rebuild=True clears the sidecar IN PLACE (DROP + CREATE + DELETE in one
     transaction on the build's own connection). Nothing unlinks the db file.
  3. The size cap measures USED bytes ((page_count - freelist_count) * page_size)
     on the build's connection, because a DROP leaves the file size unchanged.
Run the harness:  uv run python fix685.py <mode> <n_files> <k>
"""
from __future__ import annotations

import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path

from macos_apps_mcp.adapters import mail_index as mi
from macos_apps_mcp.errors import NativeError

_BUILD_LOCK = threading.Lock()
BUILD_WAIT_S = 900  # a second caller waits this long for the running build


def _used_bytes(conn: sqlite3.Connection) -> int:
    pages = conn.execute("PRAGMA page_count").fetchone()[0]
    free = conn.execute("PRAGMA freelist_count").fetchone()[0]
    return (pages - free) * conn.execute("PRAGMA page_size").fetchone()[0]


def _clear(conn: sqlite3.Connection) -> None:
    # one transaction: a reader sees the old index or the empty one, never "no table"
    conn.executescript(
        "BEGIN;"
        "DROP TABLE IF EXISTS bodies;"
        "CREATE VIRTUAL TABLE bodies USING fts5(message_id UNINDEXED, body);"
        "DELETE FROM indexed_files;"
        "COMMIT;"
    )


def build_body_index(*, mail_root, fts_db, rebuild=False, max_bytes=None) -> dict:
    if max_bytes is None:
        max_bytes = mi.fts_max_bytes()
    if not _BUILD_LOCK.acquire(timeout=BUILD_WAIT_S):
        raise NativeError(
            "another body-index build is still running in this server; wait for it, "
            "then call again. Do not retry in a loop."
        )
    try:
        conn = mi._fts_connect(fts_db)
        try:
            if rebuild:
                _clear(conn)
            seen = {
                r[0]: (r[1], r[2])
                for r in conn.execute("SELECT path, mtime, size FROM indexed_files")
            }
            indexed = skipped = total = 0
            capped = False
            for f in sorted(Path(mail_root).rglob("*.emlx")):
                total += 1
                key = str(f)
                try:
                    st = f.stat()
                    if seen.get(key) == (int(st.st_mtime), st.st_size):
                        skipped += 1
                        continue
                    raw = f.read_bytes()
                except OSError:
                    skipped += 1
                    continue
                parsed = mi.parse_emlx(raw)
                if parsed is None:
                    conn.execute(
                        "INSERT OR REPLACE INTO indexed_files VALUES (?,?,?)",
                        (key, int(st.st_mtime), st.st_size),
                    )
                    skipped += 1
                else:
                    mid, body = parsed
                    conn.execute("DELETE FROM bodies WHERE message_id = ?", (mid,))
                    conn.execute(
                        "INSERT INTO bodies (message_id, body) VALUES (?, ?)",
                        (mid, body),
                    )
                    conn.execute(
                        "INSERT OR REPLACE INTO indexed_files VALUES (?,?,?)",
                        (key, int(st.st_mtime), st.st_size),
                    )
                    conn.commit()
                    indexed += 1
                if _used_bytes(conn) >= max_bytes:
                    capped = True
                    break
            conn.commit()
        finally:
            conn.close()
    finally:
        _BUILD_LOCK.release()
    return {"indexed": indexed, "skipped": skipped, "total_emlx": total, "capped": capped}


def _harness() -> None:
    mode, n, k = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    tmp = Path(tempfile.mkdtemp(prefix="p0514-f-"))
    root = tmp / "Mail/V10/a/INBOX.mbox/Data/Messages"
    root.mkdir(parents=True)
    for i in range(n):
        rfc = (f"Message-ID: <m{i}@t.test>\r\nContent-Type: text/plain\r\n\r\n"
               + ("word%d " % i) * 50).encode()
        (root / f"{i}.emlx").write_bytes(f"{len(rfc)}\n".encode() + rfc + b"<plist/>")
    db = tmp / "fts.sqlite"
    if mode in ("rr", "rn", "rs"):  # a rebuild needs a full index to clear; a plain A needs work to do
        build_body_index(mail_root=tmp / "Mail", fts_db=db)
    seen, cnt, real = threading.Event(), [0], mi.parse_emlx

    def parse(raw):
        if threading.current_thread().name == "A":
            cnt[0] += 1
            if cnt[0] == k:
                seen.set()
            time.sleep(0.002)
        return real(raw)

    mi.parse_emlx = parse
    errs: list[str] = []

    def run(rb):
        try:
            build_body_index(mail_root=tmp / "Mail", fts_db=db, rebuild=rb)
        except Exception as e:  # noqa: BLE001 - the harness reports, never hides
            errs.append(repr(e))

    stop = [False]

    def reader():
        while not stop[0]:
            try:
                mi.fts_search(db, "word7")
            except Exception as e:  # noqa: BLE001
                errs.append("reader " + repr(e))
                time.sleep(0.01)

    ra, rb_ = {"rr": (True, True), "rn": (True, False), "nr": (False, True),
               "nn": (False, False), "rs": (True, None)}[mode]
    a = threading.Thread(target=run, args=(ra,), name="A")
    b = (threading.Thread(target=run, args=(rb_,), name="B") if rb_ is not None
         else threading.Thread(target=reader, name="R"))
    a.start(); seen.wait(30); b.start(); a.join()
    stop[0] = True
    b.join()
    c = sqlite3.connect(db)
    print(f"mode={mode} errs={len(errs)} {errs[:2]} "
          f"integrity={c.execute('PRAGMA integrity_check').fetchone()[0]} "
          f"rows={c.execute('SELECT count(*) FROM bodies').fetchone()[0]}")


if __name__ == "__main__":
    _harness()
