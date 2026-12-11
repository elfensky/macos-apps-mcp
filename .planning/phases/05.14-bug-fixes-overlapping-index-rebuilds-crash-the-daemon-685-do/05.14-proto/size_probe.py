"""Scaled synthetic ~230 MB FTS sidecar: time the in-place clear options (D1 c)."""
import random, sqlite3, sys, tempfile, time
from pathlib import Path
from macos_apps_mcp.adapters import mail_index as mi

rows = int(sys.argv[1]) if len(sys.argv) > 1 else 36000
tmp = Path(tempfile.mkdtemp(prefix="p0514-size-"))
db = tmp / "fts.sqlite"
random.seed(1)
vocab = [f"w{random.randrange(10**6)}x" for _ in range(30000)]
t = time.time()
c = mi._fts_connect(db)
for i in range(rows):
    body = " ".join(random.choices(vocab, k=900))   # ~6 KB of text
    c.execute("INSERT INTO bodies(message_id, body) VALUES (?,?)", (f"<m{i}@t>", body))
    c.execute("INSERT INTO indexed_files VALUES (?,?,?)", (f"/p/{i}.emlx", i, 100))
    if i % 500 == 0: c.commit()
c.commit()
print(f"build {rows} rows: {time.time()-t:.1f}s")
c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
def sz(): return db.stat().st_size/1e6
def used(conn):
    pc = conn.execute("PRAGMA page_count").fetchone()[0]; fl = conn.execute("PRAGMA freelist_count").fetchone()[0]
    ps = conn.execute("PRAGMA page_size").fetchone()[0]
    return (pc-fl)*ps/1e6, pc, fl, ps
print(f"file {sz():.0f} MB; used/pages/free/psize = {used(c)}")
import shutil
for variant in ("delete", "drop", "drop+vacuum"):
    d2 = tmp / f"{variant.replace('+','_')}.sqlite"
    c.close(); shutil.copy(db, d2); c = sqlite3.connect(d2); c.execute("PRAGMA journal_mode=WAL")
    t = time.time()
    if variant == "delete":
        with c: c.execute("DELETE FROM bodies"); c.execute("DELETE FROM indexed_files")
    else:
        c.executescript("BEGIN; DROP TABLE bodies; CREATE VIRTUAL TABLE bodies USING fts5(message_id UNINDEXED, body); DELETE FROM indexed_files; COMMIT;")
    t1 = time.time()-t
    if variant == "drop+vacuum":
        t = time.time(); c.execute("VACUUM"); t2 = time.time()-t
    else: t2 = 0
    c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    print(f"{variant}: clear {t1:.2f}s vacuum {t2:.2f}s -> file {d2.stat().st_size/1e6:.0f} MB, wal {(Path(str(d2)+'-wal').stat().st_size/1e6 if Path(str(d2)+'-wal').exists() else 0):.0f} MB, used={used(c)[0]:.1f} MB freelist={used(c)[2]}")
c.close()
