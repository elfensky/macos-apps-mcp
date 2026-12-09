"""Phase 05.13 D-60 proof: can the installed bundle read a window and post keys?

Run it AS the installed bundle, so its grants are the ones under test:

    open -g -n -W --stdout R/<step>.txt --stderr R/<step>.err \
        -a /Applications/macos-apps-mcp.app --args -E -s -P <this file> <subcommand>

  ax             -> `ax: trusted=yes|no read=match|differs|none`
  key            -> `key: changed=yes|no`
  read-hash      -> `read-hash: <12 hex of SHA-256 of the TextEdit text>`
  windows OWNER  -> `windows: <n>` on-screen windows owned by OWNER
  mail-quote open  -> opens Mail Settings at Composing: `quote-box: found value=<v>`
  mail-quote press -> presses the quote checkbox: `quote-click: before=<v> after=<v>`

The text in the TextEdit window is made up. The script prints verdicts, counts and
hashes only. Standard library plus pyobjc; no prompting form of an API is called.
"""

import ctypes
import hashlib
import subprocess
import sys
import time
from pathlib import Path

_HI = "/System/Library/Frameworks/ApplicationServices.framework/Frameworks/HIServices.framework"
_CGFW = "/System/Library/Frameworks/CoreGraphics.framework"
_CF = "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
KNOWN = "ax proof text 7f3a91"
DOC = Path.home() / "acceptance/proof/ax-proof.txt"
KEYS = (6, 12, 6, 12)  # kVK_ANSI_Z, kVK_ANSI_Q, Z, Q

_B: dict = {}


def say(line: str) -> None:
    print(line, flush=True)


def _bind() -> dict:
    if _B:
        return _B
    import Foundation  # noqa: F401  registers the CF types, so a str is a CFString
    import objc

    hi = objc.loadBundle("HIServices", {}, bundle_path=_HI)
    objc.loadBundleFunctions(
        hi,
        _B,
        [
            ("AXIsProcessTrusted", b"Z"),  # never the ...WithOptions (prompting) form
            ("AXUIElementGetTypeID", b"Q"),
            ("AXUIElementCreateApplication", b"^{__AXUIElement=}i"),
            ("AXUIElementCopyAttributeValue", b"i^{__AXUIElement=}^{__CFString=}o^@"),
            ("AXUIElementSetAttributeValue", b"i^{__AXUIElement=}^{__CFString=}@"),
            ("AXUIElementPerformAction", b"i^{__AXUIElement=}^{__CFString=}"),
        ],
    )
    objc.registerCFSignature(
        "AXUIElementRef", b"^{__AXUIElement=}", _B["AXUIElementGetTypeID"]()
    )
    cg = objc.loadBundle("CoreGraphics", {}, bundle_path=_CGFW)
    objc.loadBundleFunctions(cg, _B, [("CGWindowListCopyWindowInfo", b"@II")])
    return _B


def _ax(el, attr):
    err, val = _bind()["AXUIElementCopyAttributeValue"](el, attr, None)
    return val if err == 0 else None


def _text_area(node, depth=0):
    if depth > 12:
        return None
    if _ax(node, "AXRole") == "AXTextArea":
        return node
    for child in _ax(node, "AXChildren") or []:
        found = _text_area(child, depth + 1)
        if found is not None:
            return found
    return None


def _pid() -> int | None:
    done = subprocess.run(["pgrep", "-x", "TextEdit"], capture_output=True, text=True)
    return int(done.stdout.split()[0]) if done.stdout.split() else None


def _area(pid: int):
    app = _bind()["AXUIElementCreateApplication"](pid)
    for win in _ax(app, "AXWindows") or []:
        area = _text_area(win)
        if area is not None:
            return area
    return None


def _read(pid: int) -> str | None:
    area = _area(pid)
    val = _ax(area, "AXValue") if area is not None else None
    return str(val) if isinstance(val, str) else None


def _open_doc() -> int:
    """Open the made-up document in TextEdit and wait until its text can be read."""
    DOC.parent.mkdir(parents=True, exist_ok=True)
    DOC.write_text(KNOWN)
    subprocess.run(["open", "-a", "TextEdit", str(DOC)], check=False)
    for _ in range(40):
        pid = _pid()
        if pid and _read(pid):
            return pid
        time.sleep(0.5)
    return _pid() or 0


def cmd_ax() -> None:
    trusted = bool(_bind()["AXIsProcessTrusted"]())
    pid = _open_doc() if trusted else 0
    text = _read(pid) if pid else None
    verdict = "none" if text is None else "match" if text.strip() == KNOWN else "differs"
    say(f"ax: trusted={'yes' if trusted else 'no'} read={verdict}")


_FLAG_CMD = 0x100000  # kCGEventFlagMaskCommand


def _key(pid: int, code: int, flags: int = 0) -> None:
    lib = ctypes.CDLL(_CGFW + "/CoreGraphics")
    lib.CGEventCreateKeyboardEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_bool]
    lib.CGEventCreateKeyboardEvent.restype = ctypes.c_void_p
    lib.CGEventPostToPid.argtypes = [ctypes.c_int, ctypes.c_void_p]
    lib.CGEventSetFlags.argtypes = [ctypes.c_void_p, ctypes.c_uint64]
    release = ctypes.CDLL(_CF).CFRelease
    release.argtypes = [ctypes.c_void_p]
    for down in (True, False):
        ev = lib.CGEventCreateKeyboardEvent(None, code, down)
        lib.CGEventSetFlags(ev, flags)
        lib.CGEventPostToPid(pid, ev)  # ONE process, never the global post
        release(ev)


def cmd_key() -> None:
    pid = _pid() or _open_doc()
    before = _read(pid) if pid else None
    area = _area(pid) if pid else None
    if area is not None:
        _bind()["AXUIElementSetAttributeValue"](area, "AXFocused", True)
    for code in KEYS:
        if pid:
            _key(pid, code)
            time.sleep(0.2)
    time.sleep(1)
    after = _read(pid) if pid else None
    say(f"key: changed={'yes' if before is not None and after != before else 'no'}")


def cmd_read_hash() -> None:
    pid = _pid()
    text = _read(pid) if pid else None
    say("read-hash: " + ("none" if text is None else hashlib.sha256(text.encode()).hexdigest()[:12]))


def cmd_windows(owner: str) -> None:
    raw = _bind()["CGWindowListCopyWindowInfo"](1 | 16, 0) or []  # on screen, no desktop
    say(f"windows: {sum(1 for w in raw if str(w.get('kCGWindowOwnerName') or '') == owner)}")


def _label(el) -> str:
    for attr in ("AXTitle", "AXDescription"):
        value = _ax(el, attr)
        if isinstance(value, str) and value:
            return value
    return ""


def _find_all(node, pred, found, depth=0, budget=None):
    budget = budget if budget is not None else [5000]
    if depth > 18 or budget[0] <= 0:
        return found
    budget[0] -= 1
    if pred(node):
        found.append(node)
    for child in _ax(node, "AXChildren") or []:
        _find_all(child, pred, found, depth + 1, budget)
    return found


def _mail_app():
    done = subprocess.run(["pgrep", "-x", "Mail"], capture_output=True, text=True)
    if not done.stdout.split():
        return None, None
    pid = int(done.stdout.split()[0])
    return pid, _bind()["AXUIElementCreateApplication"](pid)


def _settings_windows(app) -> list:
    """Every Mail window but the main one: the mailbox window holds thousands of rows,
    and a walk through it would outlast the caller's bound."""
    main = _ax(app, "AXMainWindow")
    return [w for w in _ax(app, "AXWindows") or [] if main is None or w != main]


def _quote_boxes(app) -> list:
    def is_box(el) -> bool:
        return (
            _ax(el, "AXRole") == "AXCheckBox"
            and "quote the text" in _label(el).lower()
        )

    found: list = []
    for win in _settings_windows(app):
        _find_all(win, is_box, found)
    return found


def _dump(node, depth=0, budget=None):
    """Roles and labels of the tree, for a rehearsal in a VM with no accounts."""
    budget = budget if budget is not None else [400]
    if depth > 7 or budget[0] <= 0:
        return
    budget[0] -= 1
    say(f"{'  ' * depth}{_ax(node, 'AXRole')} [{_label(node)[:50]}]")
    for child in _ax(node, "AXChildren") or []:
        _dump(child, depth + 1, budget)


def cmd_mail_quote(mode: str) -> None:
    pid, app = _mail_app()
    if mode == "dump":
        wins = _ax(app, "AXWindows") or [] if app is not None else []
        say(f"mail windows: {len(wins)}")
        for attr in ("AXFocusedWindow", "AXMainWindow"):
            win = _ax(app, attr) if app is not None else None
            say(f"{attr}: {_ax(win, 'AXTitle') if win is not None else None}")
        for child in (_ax(app, "AXChildren") or []) if app is not None else []:
            say(f"app child: {_ax(child, 'AXRole')} [{_label(child)[:40]}]")
        for win in wins[1:]:
            _dump(win)
        return
    if pid is None:
        subprocess.run(["open", "-b", "com.apple.mail"], check=False)
        for _ in range(60):
            pid, app = _mail_app()
            if pid:
                break
            time.sleep(0.5)
        time.sleep(4)
    if pid is None:
        say("quote-box: mail did not start")
        return
    if mode == "open":
        subprocess.run(["open", "-b", "com.apple.mail"], check=False)  # activate
        time.sleep(1)
        _bind()["AXUIElementSetAttributeValue"](app, "AXFrontmost", True)
        time.sleep(1)
        items: list = []  # the menu item first: a posted key may not reach the menu
        bar = _ax(app, "AXMenuBar")
        if bar is not None:
            _find_all(
                bar,
                lambda e: _ax(e, "AXRole") == "AXMenuItem"
                and _label(e).startswith(("Settings", "Preferences")),
                items,
                budget=[600],
            )
        pressed = any(
            _bind()["AXUIElementPerformAction"](item, "AXPress") == 0 for item in items[:1]
        )
        label = _label(items[0]) if items else ""
        say(f"quote-box: item [{label}] pressed={'yes' if pressed else 'no'}")
        if not pressed:
            _key(pid, 43, _FLAG_CMD)  # Cmd-comma: Settings
        for _ in range(20):  # the window can take a few seconds to appear
            if len(_ax(app, "AXWindows") or []) > 1:
                break
            time.sleep(0.5)
        raw = _bind()["CGWindowListCopyWindowInfo"](0, 0) or []  # every window
        mail = [w for w in raw if str(w.get("kCGWindowOwnerName") or "") == "Mail"]
        say(f"quote-box: mail windows all={len(mail)} ax={len(_ax(app, 'AXWindows') or [])}")
        tabs: list = []
        for win in _settings_windows(app):
            _find_all(win, lambda e: _label(e) == "Composing", tabs)
        for tab in tabs:  # the first one that takes the press is the toolbar item
            if _bind()["AXUIElementPerformAction"](tab, "AXPress") == 0:
                break
        time.sleep(1)
    boxes = _quote_boxes(app)
    if not boxes:
        say("quote-box: not found")
        return
    if mode == "open":
        say(f"quote-box: found value={_ax(boxes[0], 'AXValue')}")
        return
    before = _ax(boxes[0], "AXValue")
    _bind()["AXUIElementPerformAction"](boxes[0], "AXPress")
    time.sleep(1)
    say(f"quote-click: before={before} after={_ax(boxes[0], 'AXValue')}")


def main(argv: list[str]) -> int:
    if not argv:
        say("usage: ax | key | read-hash | windows OWNER")
        return 2
    cmd, rest = argv[0], argv[1:]
    if cmd == "ax":
        cmd_ax()
    elif cmd == "key":
        cmd_key()
    elif cmd == "read-hash":
        cmd_read_hash()
    elif cmd == "windows" and rest:
        cmd_windows(rest[0])
    elif cmd == "mail-quote" and rest and rest[0] in ("open", "press", "dump"):
        cmd_mail_quote(rest[0])
    else:
        say("usage: ax | key | read-hash | windows OWNER")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
