"""D1 (b): the size cap after an in-place clear. Run from the repo root:
   uv run python <this file>  (imports fix685 from the same folder)"""
import sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import fix685

tmp = Path(tempfile.mkdtemp(prefix="p0514-cap-")); root = tmp/"Mail/V10/a/INBOX.mbox/Data/Messages"; root.mkdir(parents=True)
for i in range(600):
    rfc = (f"Message-ID: <m{i}@t.test>\r\nContent-Type: text/plain\r\n\r\n" + ("word%d " % i) * 100).encode()
    (root/f"{i}.emlx").write_bytes(f"{len(rfc)}\n".encode() + rfc + b"<plist/>")
CAP = 250_000
db = tmp/"fts.sqlite"
print("fresh build        :", fix685.build_body_index(mail_root=tmp/"Mail", fts_db=db, max_bytes=CAP), "file", db.stat().st_size)
print("rebuild, used-bytes:", fix685.build_body_index(mail_root=tmp/"Mail", fts_db=db, rebuild=True, max_bytes=CAP))
real = fix685._used_bytes
fix685._used_bytes = lambda conn: db.stat().st_size            # the OLD measure (file size)
print("rebuild, st_size   :", fix685.build_body_index(mail_root=tmp/"Mail", fts_db=db, rebuild=True, max_bytes=CAP))
