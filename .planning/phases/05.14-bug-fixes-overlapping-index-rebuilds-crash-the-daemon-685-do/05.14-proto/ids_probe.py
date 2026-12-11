"""#685 parity: the Message-ID sidecar. Two overlapping index_ids(rebuild=True).
usage: ids_probe.py old|clear   (old = adapter today: unlink + build; clear = in-place delete under a lock)"""
import sqlite3, sys, tempfile, threading, time
from pathlib import Path
from macos_apps_mcp.adapters import mail_ids

variant = sys.argv[1]
tmp = Path(tempfile.mkdtemp(prefix="p0514-i-")); N = int(sys.argv[2]) if len(sys.argv) > 2 else 400
v10 = tmp/"Mail/V10"; index = v10/"MailData/Envelope Index"; index.parent.mkdir(parents=True)
acct, store = "AAAAAAAA-1111-2222-3333-444444444444", "12345678-ABCD-EF01-2345-6789ABCDEF01"
data = v10/acct/"INBOX.mbox"/store/"Data/0/Messages"; data.mkdir(parents=True)
c = sqlite3.connect(index)
c.executescript("CREATE TABLE mailboxes(ROWID INTEGER PRIMARY KEY, url TEXT); CREATE TABLE messages(ROWID INTEGER PRIMARY KEY, global_message_id INT, mailbox INT, deleted INT DEFAULT 0);")
c.execute("INSERT INTO mailboxes VALUES (1, ?)", (f"imap://{acct}/INBOX",))
for i in range(1, N+1):
    c.execute("INSERT INTO messages VALUES (?,?,1,0)", (i, 1000+i))
    rfc = f"Message-ID: <m{i}@t>\r\n\r\nx".encode(); (data/f"{i}.emlx").write_bytes(f"{len(rfc)}\n".encode()+rfc+b"<plist/>")
c.commit(); c.close()
side = tmp/"mail_ids.sqlite"
if variant != "plain": mail_ids.build(index, sidecar_db=side)
seen = threading.Event(); cnt = [0]; real = mail_ids._read_message_id
def slow(f):
    if threading.current_thread().name == "A":
        cnt[0] += 1
        if cnt[0] == 40: seen.set()
        time.sleep(0.025 if variant == 'plain' else 0.002)
    return real(f)
mail_ids._read_message_id = slow
L = threading.Lock(); errs = []
def rebuild():
    try:
        if variant == "plain":  # two plain overlapping builds, A slow (holds its write transaction > busy_timeout)
            mail_ids.build(index, sidecar_db=side)
        elif variant == "old":
            side.unlink(missing_ok=True); mail_ids.build(index, sidecar_db=side)
        else:
            with L:
                cc = mail_ids._connect(side)
                with cc: cc.execute("DELETE FROM global_ids"); cc.execute("DELETE FROM meta")
                cc.close(); mail_ids.build(index, sidecar_db=side)
    except Exception as e: errs.append(repr(e))
A = threading.Thread(target=rebuild, name="A"); B = threading.Thread(target=rebuild, name="B")
A.start(); seen.wait(30); B.start(); A.join(); B.join()
cc = sqlite3.connect(side)
print(f"variant={variant} errs={len(errs)} {errs[:2]} rows={cc.execute('SELECT count(*) FROM global_ids').fetchone()[0]}/{N}")
