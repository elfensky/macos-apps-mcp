"""Event-triggered overlap (no sleep offset): thread B starts once A has parsed K files.
usage: evtrepro.py <mode:rr|rn|nr|nn|rs> <n_files> <k>   (runs against the package as installed in this checkout)"""
import sys, tempfile, threading, time, sqlite3
from pathlib import Path
from macos_apps_mcp.adapters import mail_index as mi
mode, n, k = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
tmp = Path(tempfile.mkdtemp(prefix="p0514-e-")); root = tmp/"Mail/V10/a/INBOX.mbox/Data/Messages"; root.mkdir(parents=True)
for i in range(n):
    rfc=(f"Message-ID: <m{i}@t.test>\r\nContent-Type: text/plain\r\n\r\n"+("word%d "%i)*50).encode()
    (root/f"{i}.emlx").write_bytes(f"{len(rfc)}\n".encode()+rfc+b"<plist/>")
db = tmp/"fts.sqlite"
if mode in ('rr','rn','rs'): mi.build_body_index(mail_root=tmp/"Mail", fts_db=db)      # a full index first
seen = threading.Event(); cnt = [0]; real = mi.parse_emlx; first = threading.get_ident()
def parse(raw):
    if threading.current_thread().name == "A":
        cnt[0] += 1
        if cnt[0] == k: seen.set()
        time.sleep(0.002)
    return real(raw)
mi.parse_emlx = parse
errs = []
def run(rb):
    try: mi.build_body_index(mail_root=tmp/"Mail", fts_db=db, rebuild=rb)
    except Exception as e: errs.append(repr(e))
ra, rb_ = {"rr":(True,True),"rn":(True,False),"nr":(False,True),"nn":(False,False),"rs":(True,None)}[mode]
A = threading.Thread(target=run, args=(ra,), name="A")
stop = [False]
def reader():
    while not stop[0]:
        try: mi.fts_search(db, "word7")
        except Exception as e: errs.append("reader "+repr(e)); time.sleep(0.01)
B = threading.Thread(target=run, args=(rb_,), name="B") if rb_ is not None else threading.Thread(target=reader, name="R")
# the 'A' wrapper only counts A's parses; for nr/nn A must also be the first thread, which holds in all modes
A.start(); seen.wait(30); B.start(); A.join(); 
if rb_ is None: stop[0] = True
B.join()
c = sqlite3.connect(db); print(f"mode={mode} errs={len(errs)} {errs[:2]} integrity={c.execute('PRAGMA integrity_check').fetchone()[0]} rows={c.execute('SELECT count(*) FROM bodies').fetchone()[0]}")
