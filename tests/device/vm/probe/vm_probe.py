"""The probe of the VM checks (Phase 05.13, D-39): the Phase 05.12 sitting probe,
promoted to a kept helper and trimmed to the commands the checks use.

It loads the Phase 05.2 probe (reply_gui_probe.py, beside this file) by its path and
reuses it: the bindings, the Accessibility reads, the clipboard helpers, the scripts
and `say`. The Mail scripts of that probe are re-targeted in memory to
`application id` (#585).

Run the offline checks as a plain process (standard library only at import):

    uv run python <this file> selftest

Run a device subcommand as the INSTALLED BUNDLE (its grants are the ones under test):

    open -g -n -W --stdout R/<step>.txt --stderr R/<step>.err \
        -a /Applications/macos-apps-mcp.app --args -E -s -P <this file> <subcommand> ...

Every line goes through `say()`, which withholds a line with an at sign or a home
path. A line holds a verdict, a count, a time, a hash (12 hex of SHA-256) or the name
of a system bundle: never mail text, a subject, an address, clipboard content or
reply text. There is NO send command, and nothing here can send.

A stop of Mail prints `mail_pid=<n>` first, lasts at most 10 s, and the continue
signal (SIGCONT) is sent in a `finally`, at exit, on SIGTERM/SIGINT and by a detached
`kill -CONT` backstop.

  selftest                 -> `selftest: ok forwarded=6 scripts=<n>`
  open-reply | discard | outgoing-ids | clip-hash | drafts-baseline | drafts-since
      forwarded to the 05.2 probe with its arguments and its output lines;
      `discard` is refused without `--original MID ACCOUNT PATH`
  app-path (can START an app) -> four lines
      `app-path: result app=mail|notes|messages|music running= ext_procs= by_name=
      running_mid= by_id= running_after=` (by_name, by_id: the last path part)
  hand-hash -> `hand-hash: result found=<windows with P0512HAND> hash=<12 hex>|none
      outgoing_id=<n>|unknown outgoing_count=`
  stop-mail SECONDS [--wait S] [--after S] -> `stop-mail: mail_pid=<n>`, then
      `stop-mail: result mail_pid= window_seen=yes|no waited_ms= after_ms= stopped_ms=`
      (--after: the delay from the new window to the stop, 0 to 3 s)
  reply-read MARKER [--tail TEXT] -> `reply-read: text_first=yes|no
      quote_follows=yes|no chars=<n>` (the front Mail window's compose body; never
      the text; without --tail, quote_follows means "more text follows the marker")
  windows-of-pid PID -> `windows-of-pid: count=<n> layers=<l,l,...>` (on screen)
  ax-selftest -> `ax-selftest: trusted=yes|no read=match|none` (a made-up TextEdit
      document read through AX)
  key-selftest -> `key-selftest: changed=yes|no` (keys posted to the TextEdit pid)
"""

from __future__ import annotations

import argparse
import atexit
import contextlib
import hashlib
import importlib.util
import inspect
import io
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


P = _load(Path(__file__).with_name("reply_gui_probe.py"), "reply_gui_probe")

# #585: the 05.2 scripts name Mail; here every one of them addresses the bundle id.
_BY_NAME = 'tell application "Mail"'
_BY_ID = f'tell application id "{P.MAIL}"'
for _k, _v in list(vars(P).items()):
    if isinstance(_v, str) and _BY_NAME in _v:
        setattr(P, _k, _v.replace(_BY_NAME, _BY_ID))

MARKER_HAND = "P0512HAND"
FORWARDED = (
    "open-reply",
    "discard",
    "outgoing-ids",
    "clip-hash",
    "drafts-baseline",
    "drafts-since",
)
# Mirrors runtime.BUNDLE_IDS for the four apps of app-path.
APPS = {
    "mail": ("Mail", "com.apple.mail"),
    "notes": ("Notes", "com.apple.Notes"),
    "messages": ("Messages", "com.apple.MobileSMS"),
    "music": ("Music", "com.apple.Music"),
}
STOP_S = 3.0  # the usual length of a stop
STOP_MAX_S = 10.0  # no stop of Mail lasts longer
_ROLES = tuple(P._BODY_ROLES.split(","))
_PROOF_DIR = Path.home() / "acceptance/proof"
_PROOF_KEYS = (6, 12, 6, 12)  # kVK_ANSI_Z, kVK_ANSI_Q, Z, Q

# --- output ------------------------------------------------------------------------

_LOG: list[str] = []
_PRINT = P.say
_HOME_MARKS = [m for m in (str(Path.home()), "/" + "Users" + "/") if len(m) > 1]


def _public(line: str) -> str:
    if line.startswith("error:"):
        # only the exception type and an AppleScript error number: never the
        # osascript text, a command line or an echoed argument
        kind = re.match(r"error:\s*([A-Za-z_][\w.]*)", line)
        num = re.search(r"\((-\d{1,6})\)", line)
        line = f"error: {kind[1] if kind else 'unknown'}"
        line += f" ({num[1]})" if num else ""
    if "@" in line or any(m in line for m in _HOME_MARKS):
        return "withheld: a line with private text was not printed"
    return line


def say(line: str) -> None:
    line = _public(str(line))
    _LOG.append(line)
    _PRINT(line)


P.say = say  # the forwarded subcommands print through the same guard


def _h(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _yn(flag) -> str:
    return "yes" if flag else "no"


def _ms(seconds: float) -> int:
    return round(seconds * 1000)


def _line(res: dict) -> str:
    """A result dict as `k=v` tokens (a space in a value becomes `_`)."""
    return " ".join(f"{k}={str(v).replace(' ', '_')}" for k, v in res.items())


def _kv(text: str) -> dict[str, str]:
    """The `k=v` tokens of a result line, the reverse of `_line`."""
    return dict(t.split("=", 1) for t in text.split() if "=" in t)


# --- scripts (each block: its own timeout, Mail by bundle id) ----------------------

# app-path: the by-name read is the thing measured (#585), so it stays by name.
_PATH_BY_NAME = """on run argv
  with timeout of 120 seconds
    try
      return POSIX path of (path to application (item 1 of argv))
    on error e number n
      return "ERR" & n
    end try
  end timeout
end run
"""

_PATH_BY_ID = """on run argv
  with timeout of 120 seconds
    try
      return POSIX path of (path to application id (item 1 of argv))
    on error e number n
      return "ERR" & n
    end try
  end timeout
end run
"""


def _scripts() -> dict[str, str]:
    """Every script that a subcommand of this probe can run."""
    return {
        "path_by_name": _PATH_BY_NAME,
        "path_by_id": _PATH_BY_ID,
        "open_reply": P._OPEN_REPLY,
        "discard": P._DISCARD,
        "outgoing_ids": P._OUTGOING_IDS,
        "target_guard": P._TARGET_GUARD,
        "window_index": P._WINDOW_INDEX,
        "activate": P._ACTIVATE,
    }


# Whether a scratch reply may be open now, and whether this run must discard it.
_SCRATCH = {"open": False, "owned": False}
_LEFT = "the scratch reply is still open: discard it"


def _outgoing_ids() -> list[int]:
    return [int(i) for i in P._osa(P._OUTGOING_IDS).split(",") if i.strip()]


# --- a bounded stop of Mail ---------------------------------------------------------

_STOPPED: set[int] = set()
_KILL = os.kill


def _continue_all(*_a) -> None:
    """SIGCONT to every pid this process stopped. Safe to call twice."""
    for pid in list(_STOPPED):
        with contextlib.suppress(OSError):
            _KILL(pid, signal.SIGCONT)
        _STOPPED.discard(pid)


def _on_signal(signum, _frame) -> None:
    _continue_all()  # SIGCONT before this process ends
    raise SystemExit(128 + signum)


def _arm() -> None:
    """A terminated run still runs each `finally` and sends SIGCONT: the handler
    raises SystemExit, it does not exit hard."""
    atexit.register(_continue_all)  # SIGCONT at exit
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, _on_signal)


@contextlib.contextmanager
def mail_stopped(pid: int, arm: bool = True):
    """Mail is stopped inside the block. The continue signal goes out in the
    `finally`, at exit, on a signal, and from a detached backstop after 10 s (it
    covers a killed probe; a SIGCONT to a running Mail does nothing)."""
    if arm:
        _arm()
        subprocess.Popen(
            ["/bin/sh", "-c", f"sleep {int(STOP_MAX_S)}; kill -CONT {int(pid)}"],
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    _STOPPED.add(pid)
    try:
        try:
            _KILL(pid, signal.SIGSTOP)
        except PermissionError:
            raise P.Refuse("the stop signal was not permitted") from None
        yield
    finally:
        _continue_all()


def _sleep_until(end: float) -> None:
    while (rest := end - time.monotonic()) > 0:
        time.sleep(min(rest, 0.05))


# --- pure helpers ---------------------------------------------------------------------


def _proc_counts(comm_lines: list[str], bundle: str) -> tuple[bool, int]:
    """(the app runs, processes from inside its bundle that are not the app)."""
    main = bundle + "/Contents/MacOS/"
    inside = [ln for ln in comm_lines if ln.startswith(bundle + "/")]
    return any(ln.startswith(main) for ln in inside), sum(
        1 for ln in inside if not ln.startswith(main)
    )


def _etime_s(etime: str) -> int | None:
    """ps etime `[[dd-]hh:]mm:ss` in seconds."""
    m = re.fullmatch(r"(?:(?:(\d+)-)?(\d+):)?(\d+):(\d+)", etime.strip())
    if not m:
        return None
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return ((d * 24 + h) * 60 + mi) * 60 + s


def _last_part(posix_path: str) -> str:
    return posix_path.strip().rstrip("/").rsplit("/", 1)[-1].replace(" ", "_") or "-"


def _reply_verdict(body: str, marker: str, tail: str | None) -> dict:
    """reply-read: does the marker start the body, and does the quote follow it?"""
    first = P._starts_with_marker(body, marker)
    if tail is None:  # no known quote text: any text after the marker
        rest = P._marker_body(body)[len(P._squash(marker)) :]
        follows = first and bool(rest.strip())
    else:
        follows = P._quote_follows(body, marker, tail) is True
    return {
        "text_first": _yn(first),
        "quote_follows": _yn(follows),
        "chars": len(P._squash(body)),
    }


# --- offline checks -------------------------------------------------------------------


@contextlib.contextmanager
def _muted():
    global _PRINT
    lines: list[str] = []
    real, _PRINT = _PRINT, lines.append
    try:
        yield lines
    finally:
        _PRINT = real


def cmd_selftest(_a) -> int:
    P._selftest_pure()  # the pure checks of the 05.2 probe still hold

    # the hash, and the other small pure parts
    assert _h("abc") == "ba7816bf8f01" and len(_h("")) == 12
    app = "/System/Applications/Mail.app"
    ps = [
        app + "/Contents/PlugIns/X.appex/Contents/MacOS/X",
        "/System/Applications/Mail.appx/Contents/MacOS/Mail",
        "/usr/sbin/cfprefsd",
    ]
    assert _proc_counts(ps, app) == (False, 1)
    assert _proc_counts([*ps, app + "/Contents/MacOS/Mail"], app) == (True, 1)
    assert _etime_s("01:02") == 62 and _etime_s("1-02:03:04") == 93784
    assert _etime_s("2:03:04") == 7384 and _etime_s("x") is None
    assert _last_part(app + "/Contents/PlugIns/A B.appex/") == "A_B.appex"
    assert _last_part("ERR-1728") == "ERR-1728"
    assert _kv(_line({"a": 1, "b": "two words"})) == {"a": "1", "b": "two_words"}

    # reply-read: yes/no and a count, never the text
    m = "P0513REPLY"
    v = _reply_verdict(f"{m}\n\nOn x wrote:\n> hello", m, None)
    assert v == {"text_first": "yes", "quote_follows": "yes", "chars": 30}, v
    assert _reply_verdict(f"{m}\n> hello", m, "hello")["quote_follows"] == "yes"
    assert _reply_verdict(m, m, None)["quote_follows"] == "no"
    assert _reply_verdict(f"x {m} y", m, None)["text_first"] == "no"

    # say() withholds a line with an at sign or a home path
    for bad in ("to=a" + "@" + "x.invalid", "/" + "Users" + "/x/y", str(Path.home())):
        assert _public(f"k={bad}").startswith("withheld:"), bad
    assert _public("settle_ms=12 hash=ba7816bf8f01") == "settle_ms=12 hash=ba7816bf8f01"
    with _muted() as lines:
        say("x" + "@" + "y")
    assert lines == [_public("@")] and "y" not in lines[0]
    assert P.say is say
    # an error line: the exception type and an AppleScript number, nothing else
    osa = "error: RuntimeError: osascript rc=1: 44:61: execution error: Mail got an "
    assert _public(osa + "error: Can't get message Secret. (-1728)") == (
        "error: RuntimeError (-1728)"
    )
    cut = _public("error: TimeoutExpired: Command '['osascript', 'a b', 'MID']' timed")
    assert cut == "error: TimeoutExpired", cut
    assert _public("error: ") == "error: unknown"
    assert _public("discard=error-RuntimeError") == "discard=error-RuntimeError"

    # a refusal or an error with a scratch reply open says so
    def fails(exc, owned=False):
        def fn(_args):
            _SCRATCH.update(open=True, owned=owned)
            if exc:
                raise exc
            return 0

        real, names = _parser, _parser()[1]
        globals()["_parser"] = lambda: (
            argparse.Namespace(parse_args=lambda _argv: argparse.Namespace(fn=fn)),
            names,
        )
        try:
            with _muted() as lines:
                rc = main(["hand-hash"])
        finally:
            globals()["_parser"] = real
            _SCRATCH.update(open=False, owned=False)
        return rc, lines

    assert fails(P.Refuse("why")) == (3, [f"refused: why; {_LEFT}"])
    boom = fails(RuntimeError("osascript rc=1: secret text (-1712)"))
    assert boom == (1, ["error: RuntimeError (-1712)", f"note: {_LEFT}"]), boom
    assert fails(None) == (0, []) and fails(None, True) == (0, [f"note: {_LEFT}"])

    # each stop holds its continue in a finally
    global _KILL
    sent: list = []
    real, _KILL = _KILL, lambda pid, sig: sent.append((pid, sig))
    try:
        with contextlib.suppress(RuntimeError), mail_stopped(4242, arm=False):
            raise RuntimeError("the body failed")
        assert sent == [(4242, signal.SIGSTOP), (4242, signal.SIGCONT)], sent
        assert not _STOPPED

        def denied(pid, sig):
            if sig == signal.SIGSTOP:
                raise PermissionError
            sent.append((pid, sig))

        _KILL = denied
        del sent[:]
        with contextlib.suppress(P.Refuse), mail_stopped(4242, arm=False):
            raise AssertionError("the block must not run")
        assert sent == [(4242, signal.SIGCONT)] and not _STOPPED
    finally:
        _KILL = real
    assert "finally" in inspect.getsource(mail_stopped)
    for fn in (cmd_stop_mail,):
        assert "mail_stopped(pid)" in inspect.getsource(fn), fn.__name__
    src = Path(__file__).read_text("utf-8")
    code = src.replace(inspect.getsource(cmd_selftest), "")
    assert len(re.findall(r"signal\.SIG" + "STOP", code)) == 1, "one stop in code"
    assert STOP_S < STOP_MAX_S <= 10.0

    # the armed stop: the detached backstop starts BEFORE the stop signal, and the
    # handlers and the exit hook are registered
    events: list = []
    real_kill, real_popen = _KILL, subprocess.Popen
    real_signal, real_atexit = signal.signal, atexit.register
    _KILL = lambda pid, sig: events.append(("kill", sig))  # noqa: E731
    subprocess.Popen = lambda cmd, **kw: events.append(("popen", cmd[-1], kw))
    signal.signal = lambda sig, fn: events.append(("signal", sig, fn))
    atexit.register = lambda fn: events.append(("atexit", fn))
    try:
        with mail_stopped(4242):
            events.append(("body",))
    finally:
        _KILL, subprocess.Popen = real_kill, real_popen
        signal.signal, atexit.register = real_signal, real_atexit
    kinds = [e[0] for e in events]
    assert kinds.index("popen") < kinds.index("kill") < kinds.index("body"), kinds
    backstop = events[kinds.index("popen")]
    assert backstop[1] == "sleep 10; kill -CONT 4242", backstop
    assert backstop[2]["start_new_session"] is True, backstop
    assert [e[1] for e in events if e[0] == "kill"] == [signal.SIGSTOP, signal.SIGCONT]
    assert ("atexit", _continue_all) in events, kinds
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        assert ("signal", sig, _on_signal) in events, sig
    assert not _STOPPED
    try:
        _on_signal(signal.SIGTERM, None)
    except SystemExit as e:  # no hard exit: each `finally` still runs
        assert e.code == 128 + signal.SIGTERM
    else:
        raise AssertionError("the handler must raise SystemExit")
    assert "_arm()" in inspect.getsource(main)

    # each forwarded subcommand exists in the 05.2 probe (read from its source: a
    # `--help` run is never used, D-17); nothing in either file can send
    assert FORWARDED == (
        "open-reply",
        "discard",
        "outgoing-ids",
        "clip-hash",
        "drafts-baseline",
        "drafts-since",
    )
    table = inspect.getsource(P.main)
    for name in FORWARDED:
        assert f'add("{name}"' in table, f"{name}: no such subcommand"
    assert 'add("se' + 'nd"' not in table
    assert "send" not in (*FORWARDED, *_parser()[1])
    for text in (src, Path(P.__file__).read_text("utf-8")):
        assert "cmd_" + "send" not in text and "_SE" + "ND" not in text
        assert "_send" + "_gate" not in text
    with _muted() as lines, contextlib.redirect_stdout(io.StringIO()):
        assert main(["discard", "1"]) == 3
    assert lines == ["refused: discard needs --original"], lines

    # every script: its own timeout, Mail by bundle id, never by name
    scripts = _scripts()
    for name, text in scripts.items():
        assert "with timeout of 120 seconds" in text, name
        assert 'tell application "' not in text, name
        assert not re.search(r"(?i)\bsend\b", text), name
    assert P._OPEN_REPLY.count(_BY_ID) >= 3

    say(f"selftest: ok forwarded={len(FORWARDED)} scripts={len(scripts)}")
    return 0


# --- device helpers (PyObjC loads inside the subcommand that needs it) ----------------


def _need_ax() -> None:
    import Foundation  # noqa: F401 - registers the CF types: a str is a CFString

    if not P._ax_granted():
        raise P.Refuse("Accessibility is off for this process")


def _ps(*args: str) -> str:
    r = subprocess.run(
        ["/bin/ps", *args],
        capture_output=True,
        text=True,
        timeout=10,
        env={"LC_ALL": "C", "PATH": "/usr/bin:/bin"},
    )
    return r.stdout


def _app_procs(name: str) -> tuple[bool, int]:
    lines = [ln.strip() for ln in _ps("-axww", "-o", "comm=").splitlines()]
    return _proc_counts(lines, f"/System/Applications/{name}.app")


def _find_role(root, role: str, budget: int = 1500):
    """The first element with that role under `root` (bounded walk, AX reads only)."""
    queue = [root]
    while queue and budget > 0:
        budget -= 1
        node = queue.pop(0)
        if P._ax(node, "AXRole") == role:
            return node
        queue.extend(P._ax(node, "AXChildren") or [])
    return None


def _hand_bodies(pid: int) -> list:
    """The body elements of Mail's windows that hold the hand marker."""
    app = P._bind()["AXUIElementCreateApplication"](pid)
    hits = []
    for win in P._ax(app, "AXWindows") or []:
        area = _find_role(win, "AXWebArea")
        if area is not None and MARKER_HAND in P._read_body(area)[0]:
            hits.append(area)
    return hits


def _body_hash(el) -> str:
    """12 hex of the body text, or "" when the body did not read."""
    body = P._fold(P._read_body(el)[0])
    return _h(body) if body else ""


def _textedit_pid() -> int:
    done = subprocess.run(
        ["/usr/bin/pgrep", "-x", "TextEdit"], capture_output=True, text=True, timeout=10
    )
    return int(done.stdout.split()[0]) if done.stdout.split() else 0


def _area_with(pid: int, text: str):
    """The TextEdit text area whose text is `text`, or None."""
    app = P._bind()["AXUIElementCreateApplication"](pid)
    for win in P._ax(app, "AXWindows") or []:
        area = _find_role(win, "AXTextArea", 400)
        value = P._ax(area, "AXValue") if area is not None else None
        if isinstance(value, str) and value.strip() == text:
            return area
    return None


def _open_proof() -> tuple[int, object, str]:
    """Open a made-up document in TextEdit; wait until its text reads through AX.
    Returns (pid, area or None, the text). The name is new each run, so TextEdit
    opens a fresh window and never shows an earlier run's edited copy."""
    text = f"ax proof text 7f3a91 {os.getpid()}"
    _PROOF_DIR.mkdir(parents=True, exist_ok=True)
    doc = _PROOF_DIR / f"ax-{os.getpid()}.txt"
    doc.write_text(text, "utf-8")
    subprocess.run(["/usr/bin/open", "-a", "TextEdit", str(doc)], timeout=30)
    for _ in range(40):
        pid = _textedit_pid()
        area = _area_with(pid, text) if pid else None
        if area is not None:
            return pid, area, text
        time.sleep(0.5)
    return _textedit_pid(), None, text


def _key_plain(pid: int, keycode: int) -> None:
    """A key down and up with no modifier, delivered to ONE process."""
    lib = P._cg()
    for down in (True, False):
        ev = lib.CGEventCreateKeyboardEvent(None, keycode, down)
        lib.CGEventSetFlags(ev, 0)
        lib.CGEventPostToPid(pid, ev)
        lib.CFRelease(ev)


# --- device subcommands ---------------------------------------------------------------


def cmd_app_path(_a) -> int:
    for key, (name, bundle_id) in APPS.items():
        running, ext_procs = _app_procs(name)
        res = {"app": key, "running": _yn(running), "ext_procs": ext_procs}
        for label, script, arg in (
            ("by_name", _PATH_BY_NAME, name),
            ("by_id", _PATH_BY_ID, bundle_id),
        ):
            try:
                res[label] = _last_part(P._osa(script, arg))
            except Exception as e:  # noqa: BLE001 - the next app still runs
                res[label] = f"ERR-{type(e).__name__}"
            time.sleep(1.0)  # a started app needs a moment to show in the table
            state = "running_mid" if label == "by_name" else "running_after"
            res[state] = _yn(_app_procs(name)[0])
        say(f"app-path: result {_line(res)}")
    return 0


def cmd_hand_hash(_a) -> int:
    _need_ax()
    hands = _hand_bodies(P._mail_pid())
    ids = _outgoing_ids()
    one = len(hands) == 1
    res = {
        "found": len(hands),
        "hash": (_body_hash(hands[0]) or "none") if one else "none",
        "outgoing_id": ids[0] if one and len(ids) == 1 else "unknown",
        "outgoing_count": len(ids),
    }
    say(f"hand-hash: result {_line(res)}")
    return 0


def cmd_stop_mail(a) -> int:
    if not 0 < a.seconds <= STOP_MAX_S:
        raise P.Refuse("seconds must be above 0 and at most 10")
    if not 0 < a.wait <= 300:
        raise P.Refuse("--wait must be above 0 and at most 300")
    if not 0 <= a.after <= 3:
        raise P.Refuse("--after must be 0 to 3")
    pid = P._mail_pid()
    say(f"stop-mail: mail_pid={pid}")  # first: the hand recovery is kill -CONT <n>

    def windows() -> set[int]:  # the window list only: no event reaches Mail
        return {
            w["num"] for w in P._cg_windows() if w["pid"] == pid and w["layer"] == 0
        }

    res = {
        "mail_pid": pid,
        "window_seen": "no",
        "waited_ms": 0,
        "after_ms": 0,
        "stopped_ms": 0,
    }
    base = windows()
    t0 = time.monotonic()
    while time.monotonic() - t0 < a.wait:
        if windows() - base:
            res["window_seen"] = "yes"
            break
        time.sleep(0.02)
    res["waited_ms"] = _ms(time.monotonic() - t0)
    try:
        if res["window_seen"] == "yes":
            ta = time.monotonic()
            _sleep_until(ta + a.after)  # PM-80: a later stop can land after the paste
            res["after_ms"] = _ms(time.monotonic() - ta)
            t1 = time.monotonic()
            with mail_stopped(pid):
                _sleep_until(t1 + a.seconds)
            res["stopped_ms"] = _ms(time.monotonic() - t1)
    finally:
        _continue_all()  # SIGCONT again: never leave Mail stopped
        say(f"stop-mail: result {_line(res)}")
    return 0


def cmd_reply_read(a) -> int:
    """The compose body of Mail's front window, read through AX; never printed."""
    _need_ax()
    app = P._bind()["AXUIElementCreateApplication"](P._mail_pid())
    win = P._ax(app, "AXFocusedWindow") or P._ax(app, "AXMainWindow")
    if win is None:
        raise P.Refuse("Mail has no front window")
    el = next((e for r in _ROLES if (e := _find_role(win, r)) is not None), None)
    if el is None:
        raise P.Refuse("the front Mail window has no compose body")
    res = _reply_verdict(P._read_body(el)[0], a.marker, a.tail)
    say(f"reply-read: {_line(res)}")
    return 0


def cmd_windows_of_pid(a) -> int:
    """On-screen windows of one process: the count and the layers, no titles."""
    layers = [w["layer"] for w in P._cg_windows() if w["pid"] == a.pid]
    say(f"windows-of-pid: count={len(layers)} layers={','.join(map(str, layers))}")
    return 0


def cmd_ax_selftest(_a) -> int:
    import Foundation  # noqa: F401 - registers the CF types: a str is a CFString

    trusted = P._ax_granted()
    area = _open_proof()[1] if trusted else None
    read = "match" if area is not None else "none"
    say(f"ax-selftest: trusted={_yn(trusted)} read={read}")
    return 0


def cmd_key_selftest(_a) -> int:
    _need_ax()
    pid, area, text = _open_proof()
    if area is None:
        raise P.Refuse("the proof document did not open in TextEdit")
    P._bind()["AXUIElementSetAttributeValue"](area, "AXFocused", True)
    for code in _PROOF_KEYS:
        _key_plain(pid, code)
        time.sleep(0.2)
    time.sleep(1)
    after = P._ax(area, "AXValue")
    say(f"key-selftest: changed={_yn(isinstance(after, str) and after != text)}")
    return 0


# --- main -----------------------------------------------------------------------------


def _parser() -> tuple[argparse.ArgumentParser, list[str]]:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    names: list[str] = []

    def add(name, fn, *pos):
        sp = sub.add_parser(name)
        for x in pos:
            sp.add_argument(x)
        sp.set_defaults(fn=fn)
        names.append(name)
        return sp

    add("selftest", cmd_selftest)
    add("app-path", cmd_app_path)
    add("hand-hash", cmd_hand_hash)
    sm = add("stop-mail", cmd_stop_mail)
    sm.add_argument("seconds", type=float)
    sm.add_argument("--wait", type=float, default=60.0)
    sm.add_argument("--after", type=float, default=0.0)
    add("reply-read", cmd_reply_read, "marker").add_argument("--tail")
    add("windows-of-pid", cmd_windows_of_pid).add_argument("pid", type=int)
    add("ax-selftest", cmd_ax_selftest)
    add("key-selftest", cmd_key_selftest)
    return p, names


def main(argv: list[str] | None = None) -> int:
    if argv is None:  # a real run: a terminated probe still runs each `finally`
        _arm()
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in FORWARDED:
        if argv[0] == "discard" and "--original" not in argv:
            say("refused: discard needs --original")
            return 3
        return P.main(argv)  # the 05.2 probe parses, runs and prints (through say)
    args = _parser()[0].parse_args(argv)
    _SCRATCH.update(open=False, owned=False)
    try:
        rc = args.fn(args)
    except P.Refuse as e:
        say(f"refused: {e}" + (f"; {_LEFT}" if _SCRATCH["open"] else ""))
        return 3
    except SystemExit:  # a signal: each `finally` of the subcommand ran
        if _SCRATCH["open"]:
            say(f"note: {_LEFT}")
        raise
    except Exception as e:  # noqa: BLE001 - a probe prints a verdict, never a trace
        say(f"error: {type(e).__name__}: {str(e)[:300]}")
        if _SCRATCH["open"]:
            say(f"note: {_LEFT}")
        return 1
    if _SCRATCH["open"] and _SCRATCH["owned"]:
        say(f"note: {_LEFT}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
