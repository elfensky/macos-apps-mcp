"""Does 'build a new file, then rename over the live one' hold with a WAL reader open? (D1 a)"""
import os, sqlite3, sys, tempfile
from pathlib import Path
from macos_apps_mcp.adapters import mail_index as mi
tmp = Path(tempfile.mkdtemp(prefix="p0514-rn-")); db = tmp/"fts.sqlite"; new = tmp/"fts.sqlite.new"
def fill(path, n, tag):
    c = mi._fts_connect(path)
    for i in range(n): c.execute("INSERT INTO bodies VALUES (?,?)", (f"<{tag}{i}>", "word%d "%i*200))
    c.commit(); c.execute("PRAGMA wal_checkpoint(TRUNCATE)"); return c
c = fill(db, 3000, "old"); c.close()
reader = sqlite3.connect(f"file:{db}?mode=ro", uri=True)     # a long-lived reader (a fts_search mid-query)
reader.execute("SELECT count(*) FROM bodies").fetchone()
reader.execute("BEGIN"); reader.execute("SELECT message_id FROM bodies LIMIT 1").fetchone()
w = mi._fts_connect(db); w.execute("INSERT INTO bodies VALUES ('<x>','y')"); w.commit()   # a writer leaves -wal/-shm in place while the reader lives
c = fill(new, 3000, "new"); c.close()
os.replace(new, db)                                           # the rename
print("wal/shm after rename:", [p.name for p in tmp.iterdir()])
b = sqlite3.connect(db)
print("new connection rows:", b.execute("SELECT count(*) FROM bodies").fetchone(), "| <x> from the OLD wal present:", b.execute("SELECT count(*) FROM bodies WHERE message_id='<x>'").fetchone(), "| old-id rows:", b.execute("SELECT count(*) FROM bodies WHERE message_id LIKE '<old%'").fetchone())
print("old reader:", reader.execute("SELECT count(*) FROM bodies").fetchone())
w2 = mi._fts_connect(db); print("integrity:", w2.execute("PRAGMA integrity_check").fetchone())
