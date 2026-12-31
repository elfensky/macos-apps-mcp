"""Safari adapter — Safari.app via osascript (Automation TCC). List tabs + open a URL.

Lists every open tab across windows. ``Pointer.id`` and ``deeplink`` are the tab URL;
``summary`` is the page title. ``open_url`` opens a URL in a new tab. User input goes
via argv (no injection). Pointers, not page content.
"""

from __future__ import annotations

from .. import runtime
from ..contracts import Pointer
from ..text import STRIP_FRAMING, Field, clean_summary, parse_framed

MAX_TABS = 50  # cap a tab hoarder's windows; a listing tool, not an export

# with timeout (#56): bound the Apple Events so an orphaned osascript can't pin the app.
# US/RS-framed (#68); URL and page title pass through the shared STRIP_FRAMING handler.
_TABS = (
    STRIP_FRAMING
    + """

with timeout of 120 seconds
tell application id "com.apple.Safari"
  set us to character id 31
  set rs to character id 30
  set out to ""
  repeat with w in windows
    repeat with t in tabs of w
      set out to out & (my stripFraming(URL of t)) & us & ¬
        (my stripFraming(name of t)) & rs
    end repeat
  end repeat
  return out
end tell
end timeout"""
)

# A new tab in the front window, or a fresh document if Safari has no window open.
_OPEN = """on run argv
  set u to item 1 of argv
  with timeout of 120 seconds
  tell application id "com.apple.Safari"
    if (count of windows) is 0 then
      make new document with properties {URL:u}
    else
      tell front window to make new tab with properties {URL:u}
    end if
  end tell
  end timeout
  return u
end run"""


def _parse(raw: str) -> list[Pointer]:
    """Parse the _TABS payload: US/RS-framed (url, title) records."""
    return [
        Pointer(
            id=r["url"],
            summary=clean_summary(r["title"]) or r["url"],
            deeplink=r["url"],
        )
        for r in parse_framed(raw, [Field("url"), Field("title")], min_fields=1)
    ]


def _normalize_url(url: str) -> str:
    """Trim, default a bare host to https://, and refuse non-web hierarchical schemes.

    An explicit ``scheme://`` must be http/https — this stops safari_open from being
    steered (e.g. by prompt injection) into ``file://`` (local files) or app schemes
    (``shortcuts://`` …). Schemeless input (a bare host or ``host:port``) gets https://.
    """
    u = url.strip()
    if not u:
        raise ValueError("safari_open needs a URL (got an empty string)")
    if "://" in u:
        scheme = u.split("://", 1)[0].lower()
        if scheme not in ("http", "https"):
            raise ValueError(
                f"safari_open only opens http/https URLs; got {scheme!r}://"
            )
    else:
        u = "https://" + u
    return u


class SafariAdapter:
    def get_tabs(self) -> list[Pointer]:
        """The first MAX_TABS open Safari tabs (id/deeplink = URL, summary = title).

        ponytail: post-fetch slice — push the cap into the AppleScript repeat (exit
        repeat past MAX_TABS, cf. contacts) if enumeration itself ever gets slow."""
        return _parse(runtime.run_osascript(_TABS))[:MAX_TABS]

    def open_url(self, url: str, *, dry_run: bool = False) -> Pointer:
        """Open ``url`` in a new Safari tab (a new window if none is open). A dry run
        reports the normalized URL and makes no native call."""
        u = _normalize_url(url)
        if dry_run:
            return Pointer(id=u, summary=clean_summary(f"would open {u}"), deeplink=u)
        runtime.run_osascript(_OPEN, u)
        return Pointer(id=u, summary=clean_summary(f"opened {u}"), deeplink=u)
