"""Phase 05.13 D-60 proof: can the installed bundle read a window and post keys?

Run it AS the installed bundle, so its grants are the ones under test:

    open -g -n -W --stdout R/<step>.txt --stderr R/<step>.err \
        -a /Applications/macos-apps-mcp.app --args -E -s -P <this file> <subcommand>

  ax             -> `ax: trusted=yes|no read=match|differs|none`
  key            -> `key: changed=yes|no`
  read-hash      -> `read-hash: <12 hex of SHA-256 of the TextEdit text>`
  windows OWNER  -> `windows: <n>` on-screen windows owned by OWNER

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


def _key(pid: int, code: int) -> None:
    lib = ctypes.CDLL(_CGFW + "/CoreGraphics")
    lib.CGEventCreateKeyboardEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_bool]
    lib.CGEventCreateKeyboardEvent.restype = ctypes.c_void_p
    lib.CGEventPostToPid.argtypes = [ctypes.c_int, ctypes.c_void_p]
    release = ctypes.CDLL(_CF).CFRelease
    release.argtypes = [ctypes.c_void_p]
    for down in (True, False):
        ev = lib.CGEventCreateKeyboardEvent(None, code, down)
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
    else:
        say("usage: ax | key | read-hash | windows OWNER")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
