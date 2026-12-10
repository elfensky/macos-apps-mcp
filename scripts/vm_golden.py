"""The golden VM image of the acceptance harness (Phase 05.13): setup, check, backup.

    uv run python scripts/vm_golden.py kit
    uv run python scripts/vm_golden.py setup --vm <clone> --scripted-only
    uv run python scripts/vm_golden.py check --vm <clone> --scripted-only
    uv run python scripts/vm_golden.py prompts --vm <clone> --since "<guest local time>"

D-13: only `boot` and `maintain` run `mcp-golden`. Every step of `setup` reads its state
first and prints `<step>: kept` or `<step>: done`, so a second run changes nothing. A
record line (`image-check:`, `<step>: kept|done`, `tcc-prompt-lines:`, `driver-route:`,
`slow_call_s:`, `old-build:`) passes `public_line`. Operator output (`next:` lines and
the made-up `.test` account values of `sitting mail`) is printed plain, never recorded.
The image holds made-up `.test` accounts only and sends no mail off the VM (D-08, D-55).
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

if __package__ in (None, ""):  # run as a script: put the repo root on the path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import vm_tart  # noqa: E402
from scripts.vm_tart import GOLDEN, HarnessError, public_line  # noqa: E402

FIXTURES = Path(__file__).resolve().parents[1] / "tests/device/vm/fixtures"
TEST_DOMAIN = "vm.test"
TEST_ADDRESS = f"test@{TEST_DOMAIN}"
SIGNATURE_ADDRESS = f"sig@{TEST_DOMAIN}"
SIGNATURE_TEXT = (
    "Made-up signature, line one.",
    "Made-up signature, line two.",
    "Made-up signature, line three.",
)
ORIGINAL_SUBJECT = "VMTEST original message"
SIGNATURE_SUBJECT = "VMTEST signature original"
TEST_CONTAINER = "macos-apps-mcp-test"  # tests/device/guard.py
BULK_COUNT = 3000
SLOW_CALL_FLOOR_S = 3.0
OPT = "/opt/homebrew"
KIT_NAME = "dovecot-kit.tar"
KIT_MARK = f"{OPT}/.macos-apps-mcp-kit-sha256"
DOVECOT_DIR = f"{OPT}/etc/dovecot"
DOVECOT_CONF = f"{DOVECOT_DIR}/dovecot.conf"
DOVECOT_USERS = f"{DOVECOT_DIR}/users"
DOVECOT_PLIST = "/Library/LaunchDaemons/test.vm.dovecot.plist"
POSTFIX_PLIST = "/Library/LaunchDaemons/test.vm.postfix.plist"
APPLE_POSTFIX_PLIST = "/System/Library/LaunchDaemons/com.apple.postfix.master.plist"
VMAILBOX = "/etc/postfix/vmailbox"
UPDATE_DOMAIN = "/Library/Preferences/com.apple.SoftwareUpdate"
UPDATE_KEYS = (
    "AutomaticCheckEnabled",
    "AutomaticDownload",
    "CriticalUpdateInstall",
    "ConfigDataInstall",
)
BUILD_STAMP = (
    f"{vm_tart.APP}/Contents/lib/python3.14/site-packages/macos_apps_mcp/build_stamp"
)
# The static postfix settings (D-25, D-55); the home-dependent ones come from
# `postfix_settings`. An empty relayhost and an `error:` default transport make every
# non-test recipient bounce at once.
POSTFIX = {
    "relayhost": "",
    "default_transport": "error:no outbound mail from the test VM",
    "inet_interfaces": "loopback-only",
    "virtual_mailbox_domains": TEST_DOMAIN,
    "virtual_mailbox_maps": f"hash:{VMAILBOX}",
}
LOOPBACK = ("127.0.0.1", "[::1]", "::1", "localhost")
AUTOMATION_TARGETS = ("System Events", "Finder", "Safari", "Mail", "TextEdit")
TARGET_IDS = {
    "System Events": "com.apple.systemevents",
    "Finder": "com.apple.finder",
    "Safari": "com.apple.Safari",
    "Mail": "com.apple.mail",
    "TextEdit": "com.apple.TextEdit",
    "Calendar": "com.apple.iCal",
}
# Needs System Events Automation AND Accessibility: an AX attribute read of a process.
ROUTE_PROOF = (
    'tell application id "com.apple.systemevents" to tell process "Finder" '
    'to get value of attribute "AXRole"'
)
ORIGINAL_ID = "vmtest-original-1@vm.test"
SIGNATURE_ID = "vmtest-signature-1@vm.test"
PROOF_SRC = (
    Path(__file__).resolve().parents[1]
    / ".planning/phases"
    / "05.13-vm-acceptance-harness-the-release-checks-run-unattended-in-a"
    / "05.13-proto/ax_key_proof.py"
)
STAMP = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d")
SHUTDOWN_POLLS = 100  # 3 s each: 300 s before any forced stop
BACKUP_NAME = re.compile(r"mcp-golden-[0-9]{8}-[0-9]{6}\.tvm")
FIRST_RUN_APPS = (
    ("Photos", "com.apple.Photos"),
    ("Music", "com.apple.Music"),
    ("Contacts", "com.apple.AddressBook"),
    ("Notes", "com.apple.Notes"),
    ("Calendar", "com.apple.iCal"),
    ("Reminders", "com.apple.reminders"),
    ("Messages", "com.apple.MobileSMS"),
    ("Safari", "com.apple.Safari"),
)
QUOTE_LABEL = "Quote the text of the original message"
MUSIC_FOLDER = "Music/Music/Media.localized/Automatically Add to Music.localized"
CALENDAR_CHECK = f"""
import EventKit as EK
s = EK.EKEventStore.alloc().init()
found = any(c.title() == "{TEST_CONTAINER}" for c in s.calendarsForEntityType_(0))
print("exists" if found else "missing")
"""
# The daemon keeps one long-lived event store that does not see a calendar made by
# another process, so the calendar is made and read by one-shot processes of the bundle.
CALENDAR_CODE = (
    CALENDAR_CHECK
    + f"""
if not found:
    src = next((x for x in s.sources() if x.sourceType() == 0), None)
    if src is None:
        print("no-local-source")
    else:
        c = EK.EKCalendar.calendarForEntityType_eventStore_(0, s)
        c.setTitle_("{TEST_CONTAINER}")
        c.setSource_(src)
        ok, _ = s.saveCalendar_commit_error_(c, True, None)
        print("created" if ok else "failed")
"""
)


# --- pure rules ----------------------------------------------------------------------


def postfix_settings(home: str, uid: str, gid: str) -> dict[str, str]:
    return {
        **POSTFIX,
        "virtual_mailbox_base": home,
        "virtual_uid_maps": f"static:{uid}",
        "virtual_gid_maps": f"static:{gid}",
    }


def listeners_of(lsof_text: str, port: int) -> list[str]:
    """`host:port` of every listener in `lsof -nP -iTCP:<port> -sTCP:LISTEN` output."""
    return re.findall(rf"TCP (\S+:{port}) \(LISTEN\)", lsof_text)


def postfix_problem(relayhost: str, transport: str, listeners: list[str]) -> str | None:
    """Why the mail path could leave the VM, or None (D-25, D-55)."""
    if relayhost.strip():
        return "postfix has a relayhost"
    if not transport.startswith("error:"):
        return "postfix default_transport does not start with error:"
    if not listeners:
        return "postfix has no listener on port 25"
    for item in listeners:
        if item.rsplit(":", 1)[0] not in LOOPBACK:
            return "postfix port 25 listens on a non-loopback address"
    return None


def dovecot_problem(listeners: list[str]) -> str | None:
    """Why IMAP could be reached from outside the VM, or None (D-25)."""
    if not listeners:
        return "dovecot has no listener on port 143"
    if any(x.rsplit(":", 1)[0] not in LOOPBACK for x in listeners):
        return "dovecot listens on a non-loopback address"
    return None


def manifest_missing(have: dict, keys: tuple[str, ...]) -> list[str]:
    """Keys the manifest lacks. A False or 0 value counts as set."""
    return [k for k in keys if have.get(k) is None or have.get(k) == ""]


def quote_candidates(changed: dict) -> dict:
    """The changed keys that can be the quote switch: no NS* window or toolbar state,
    and a bool value. A checkbox writes a bool; an int key (a tab index) moves when
    Settings opens, and a string or data key is never a checkbox."""
    return {
        k: v
        for k, v in changed.items()
        if not k.startswith("NS") and isinstance(v[1], bool)
    }


def press_changed(text: str) -> bool:
    """True when the press line `quote-click: before=<v> after=<w>` shows a change."""
    seen = re.search(r"before=(\S+) after=(\S+)", text)
    return bool(seen) and seen[1] != seen[2]


def candidate_text(changed: dict) -> str:
    """`name: old->new` per key (key names and bool values only; operator output)."""

    def shown(value) -> str:
        return (
            "unset" if value is None else str(value) if isinstance(value, bool) else "?"
        )

    return ", ".join(
        f"{k}: {shown(v[0])}->{shown(v[1])}" for k, v in sorted(changed.items())
    )


def on_value(on) -> int:
    """The stored `quote_on` as 0 or 1. An old manifest may hold the text "True"."""
    if isinstance(on, bool | int) and on in (0, 1):
        return int(on)
    if on in ("True", "1"):
        return 1
    if on in ("False", "0"):
        return 0
    raise HarnessError("the manifest quote_on is not a bool")


def quote_values(was, now):
    """The (on, off) values of the quote key from the diff, or None when unknown.

    A bool is on when it is not off (a fresh Mail holds no key, so `was` is None).
    """
    if isinstance(now, bool):
        return (not now, now)
    return None


def bulk_message(n: int) -> bytes:
    """One made-up bulk message: valid RFC 5322, on the reserved .test domain."""
    body = "".join(
        f"Made-up test text, paragraph {i} of message {n}.\r\n" for i in range(40)
    )
    head = (
        f"From: Test Sender <{TEST_ADDRESS}>\r\n"
        f"To: Test Sender <{TEST_ADDRESS}>\r\n"
        f"Subject: VMBULK {n}\r\n"
        "Date: Mon, 07 Dec 2026 10:00:00 +0000\r\n"
        f"Message-ID: <vmbulk-{n}@{TEST_DOMAIN}>\r\n"
        "MIME-Version: 1.0\r\n"
        "Content-Type: text/plain; charset=us-ascii\r\n\r\n"
    )
    return (head + body).encode("ascii")


def bulk_file(n: int) -> str:
    return f"{1796000000 + n}.M{n}.vmtest:2,S"


def bulk_tar(path: Path, start: int, end: int) -> None:
    """A tar of the bulk messages start..end-1, relative to the test Maildir."""
    with tarfile.open(path, "w") as tar:
        for n in range(start, end):
            data = bulk_message(n)
            info = tarfile.TarInfo(f".Bulk/cur/{bulk_file(n)}")
            info.size = len(data)
            info.mtime = 1796000000 + n
            tar.addfile(info, io.BytesIO(data))


def prune_backups(folder: Path, keep: int = 2) -> list[str]:
    """Keep the newest `keep` exports (UTC stamp sorts); return removed names."""
    exports = sorted(p for p in folder.glob("*") if BACKUP_NAME.fullmatch(p.name))
    gone = exports[:-keep] if keep else exports
    for old in gone:
        if old.is_dir():
            shutil.rmtree(old)
        else:
            old.unlink()
    return [p.name for p in gone]


def prompt_count(text: str) -> int | None:
    """Prompting lines in a TCC log text; None when the text holds no TCC line (A16)."""
    lines = text.splitlines()
    if not any("com.apple.TCC" in ln or "tccd" in ln for ln in lines):
        return None
    # System tccd logs AUTHREQ_PROMPTING; an Automation prompt is shown by the user
    # tccd and logged as "Prompting for access to indirect object <target> by <client>"
    return sum(
        "AUTHREQ_PROMPTING" in ln or "Prompting for access to indirect object" in ln
        for ln in lines
    )


def lines_until(text: str, until: str) -> str:
    """Lines of a compact-style log text stamped up to `until` (YYYY-MM-DD HH:MM:SS).

    A line without a stamp goes with the stamped line before it."""
    kept, past = [], False
    for ln in text.splitlines():
        if STAMP.match(ln):
            past = ln[:19] > until
        if not past:
            kept.append(ln)
    return "\n".join(kept)


def guest_time(value: str) -> str:
    """argparse type: a guest clock time, `YYYY-MM-DD HH:MM:SS` (not ISO, not host)."""
    if not STAMP.fullmatch(value):
        raise argparse.ArgumentTypeError("use the guest clock: YYYY-MM-DD HH:MM:SS")
    return value


def automation_requests(text: str, target: str) -> int:
    """Authorization requests that the target app made for an Apple event (compact
    style: the process name opens the line). Logged when the event arrives, even while
    an earlier prompt still holds the queue, so it names the target at once."""
    return sum(
        f"{target}[" in ln and "TCCAccessRequestIndirect with pid" in ln
        for ln in text.splitlines()
    )


def next_text(step: str, route: str = "ssh", calendar: bool = False) -> str:
    """What appears in the VM window and what the owner does (D-59)."""
    if step == "mail":
        return (
            "Mail opens and asks for an account. Add the two made-up test accounts "
            "with the values printed below (Add Account, Other Mail Account), then "
            "paste the made-up signature, which is on the VM clipboard, into the "
            "signature editor of the second account (Mail, Settings, Signatures)."
        )
    if step == "first-run":
        names = ", ".join(name for name, _ in FIRST_RUN_APPS)
        return f"{names} open in turn. Dismiss the first-run dialog of each."
    if step == "driver":
        targets = list(AUTOMATION_TARGETS) + (["Calendar"] if calendar else [])
        prompts = ", ".join(targets)
        if route == "terminal":
            item = (
                "click +, open Applications, then Utilities, choose Terminal, "
                "turn its switch on"
            )
        else:
            item = (
                "click +, press Cmd-Shift-G, type /usr/libexec/sshd-keygen-wrapper, "
                "choose Open, turn its switch on"
            )
        return (
            f"System Settings opens at Privacy and Security, Accessibility: {item}. "
            f"Then one Allow prompt appears for each of: {prompts}. "
            "Click Allow on each."
        )
    if step == "quote":
        return (
            "Mail Settings opens at Composing and the quote checkbox toggles by "
            "itself; no action."
        )
    if step == "quote-click":
        return (
            f'Mail Settings is open at Composing: please untick "{QUOTE_LABEL}" once '
            "(untick only; do not tick it again)"
        )
    if step == "quote-manual":
        return (
            f'Open Mail, then Settings, then Composing: please untick "{QUOTE_LABEL}" '
            "once (untick only; do not tick it again), then say go."
        )
    raise HarnessError(f"unknown sitting step: {step}")


def say(line: str) -> None:
    """Print a record line."""
    print(public_line(line), flush=True)


def operator(line: str) -> None:
    """Print operator output: never goes into a record."""
    print(line, flush=True)


# --- the guest -----------------------------------------------------------------------


class Guest:
    """A VM reached over ssh. `has`, `text` and `out` never change the guest."""

    def __init__(self, dest: str):
        self.dest = dest

    def _read(self, *cmd: str, timeout: int = 60):
        """A read-only command. An ssh failure (255) is a HarnessError, never a value:
        a failed read must not look like an empty or missing state (a manifest write
        would erase the sitting's fields)."""
        done = vm_tart.sh(self.dest, *cmd, timeout=timeout)
        if done.returncode == 255:
            raise HarnessError("the ssh connection to the VM failed")
        return done

    def has(self, path: str) -> bool:
        return self._read("test", "-e", path).returncode == 0

    def text(self, path: str) -> str | None:
        done = self._read("cat", path)
        return done.stdout.strip() if done.returncode == 0 else None

    def out(self, *cmd: str, timeout: int = 60) -> str | None:
        done = self._read(*cmd, timeout=timeout)
        return done.stdout.strip() if done.returncode == 0 else None

    def do(self, *cmd: str, timeout: int = 120) -> str:
        return vm_tart.must(self.dest, *cmd, timeout=timeout)

    def put(self, path: str, text: str, sudo: bool = False, mode: str = "644") -> None:
        lead = "sudo -n " if sudo else ""
        script = (  # a temp file, then mv: a reader never sees a half-written file
            f'printf %s "$1" | {lead}tee "$2.tmp" >/dev/null '
            f'&& {lead}chmod "$3" "$2.tmp" && {lead}mv "$2.tmp" "$2"'
        )
        self.do("sh", "-c", script, "_", text, path, mode)

    def tool(self, name: str, args: dict | None = None, bound: float = 60):
        is_error, data, _ = vm_tart.call(self.dest, name, args or {}, bound)
        if is_error:
            raise HarnessError(f"the tool {name} returned an error")
        return data

    def doctor(self) -> dict:
        vm_tart.start_apps(self.dest)
        return vm_tart.doctor(self.dest, 60)

    def eventkit(self, home: str, code: str) -> str:
        """Run Python as the installed bundle (its EventKit grant); last output line."""
        run = f"{home}/acceptance/run"
        self.do("sh", "-c", f'mkdir -p "{run}"; rm -f "{run}/ek.txt" "{run}/ek.err"')
        self.do(
            *("open", "-n", "-W", "--stdout", f"{run}/ek.txt"),
            *("--stderr", f"{run}/ek.err", "-a", vm_tart.APP),
            *("--args", "-E", "-s", "-P", "-c", code),
            timeout=90,
        )
        lines = (self.text(f"{run}/ek.txt") or "").splitlines()
        return lines[-1] if lines else ""


@dataclass
class Ctx:
    vm: str
    home: str
    uid: str
    gid: str
    stage: Path
    kit_sha: str = ""
    kit_version: str = ""
    bulk: int = BULK_COUNT
    calendar_needs_driver: bool = False
    log: list[str] = field(default_factory=list)

    def share(self, name: str) -> str:
        return f"{vm_tart.GUEST_SHARE}/{name}"

    def maildir(self, who: str) -> str:
        return f"{self.home}/Maildir-{who}/Maildir"


def make_ctx(vm: str, g: Guest, bulk: int = BULK_COUNT) -> Ctx:
    stage = vm_tart.ACCEPTANCE_ROOT / "stage"
    sha_file = stage / f"{KIT_NAME}.sha256"
    kit_sha = sha_file.read_text().split()[0] if sha_file.exists() else ""
    ver_file = stage / f"{KIT_NAME}.version"
    kit_version = ver_file.read_text().strip() if ver_file.exists() else ""
    return Ctx(
        vm,
        g.do("pwd"),
        g.do("id", "-u"),
        g.do("id", "-g"),
        stage,
        kit_sha,
        kit_version,
        bulk,
    )


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text()


def users_text(ctx: Ctx) -> str:
    return (
        fixture("users")
        .replace("{{HOME}}", ctx.home)
        .replace("{{UID}}", ctx.uid)
        .replace("{{GID}}", ctx.gid)
    )


def vmailbox_text() -> str:
    return (
        f"{TEST_ADDRESS} Maildir-test/Maildir/\n"
        f"{SIGNATURE_ADDRESS} Maildir-sig/Maildir/\n"
    )


def dovecot_plist() -> str:
    spec = {
        "Label": "test.vm.dovecot",
        "ProgramArguments": [
            f"{OPT}/opt/dovecot/sbin/dovecot",
            "-F",
            "-c",
            DOVECOT_CONF,
        ],
        "RunAtLoad": True,
        "KeepAlive": True,
    }
    return plistlib.dumps(spec).decode()


def postfix_plist(apple: bytes) -> str:
    """Apple's on-demand postfix job as an always-on job under a new label (A4)."""
    spec = plistlib.loads(apple)
    spec["Label"] = "test.vm.postfix"
    args = list(spec.get("ProgramArguments", []))
    while "-e" in args:  # drop `-e 60`: the master process must not exit when idle
        i = args.index("-e")
        del args[i : i + 2]
    spec["ProgramArguments"] = args
    spec.pop("QueueDirectories", None)
    spec["RunAtLoad"] = True
    spec["KeepAlive"] = True
    return plistlib.dumps(spec).decode()


# --- the steps -----------------------------------------------------------------------


@dataclass
class Step:
    name: str
    check: Callable[[Guest, Ctx], bool]
    apply: Callable[[Guest, Ctx], str | None]  # a word replaces `done` in the record
    sitting: bool = False  # needs the owner sitting first


def _port(g: Guest, port: int) -> bool:
    return g.out("nc", "-z", "127.0.0.1", str(port)) is not None


def _loaded(g: Guest, label: str) -> bool:
    return g.out("sudo", "-n", "launchctl", "print", f"system/{label}") is not None


def _load_daemon(g: Guest, plist: str, label: str) -> None:
    script = (
        f'sudo -n launchctl bootout "system/{label}" 2>/dev/null; '
        f'sudo -n launchctl bootstrap system "{plist}"'
    )
    g.do("sh", "-c", script)


def _wait_port(g: Guest, port: int, what: str) -> None:
    for _ in range(10):
        if _port(g, port):
            return
        time.sleep(2)
    raise HarnessError(f"{what} did not listen on {port}")


def kit_check(g: Guest, c: Ctx) -> bool:
    return bool(c.kit_sha) and g.text(KIT_MARK) == c.kit_sha


def kit_apply(g: Guest, c: Ctx) -> None:
    if not c.kit_sha:
        raise HarnessError("no kit: run `vm_golden.py kit` on the host first")
    share = c.share(KIT_NAME)
    got = g.do("shasum", "-a", "256", share).split()[0]
    if got != c.kit_sha:
        raise HarnessError("the kit in the share does not match its sha256")
    g.do("sudo", "-n", "mkdir", "-p", OPT)
    g.do("sudo", "-n", "tar", "-xf", share, "-C", OPT)
    g.put(KIT_MARK, c.kit_sha, sudo=True)


def conf_check(g: Guest, c: Ctx) -> bool:
    return g.text(DOVECOT_CONF) == fixture("dovecot.conf").strip() and (
        g.text(DOVECOT_USERS) == users_text(c).strip()
    )


def conf_apply(g: Guest, c: Ctx) -> None:
    g.do("sudo", "-n", "mkdir", "-p", DOVECOT_DIR)
    g.put(DOVECOT_CONF, fixture("dovecot.conf"), sudo=True)
    g.put(DOVECOT_USERS, users_text(c), sudo=True)
    # a running dovecot keeps the old config: unload it BEFORE the config check, so a
    # bad config leaves no daemon (dovecot-daemon then fails) and a good one reloads
    unload = "sudo -n launchctl bootout system/test.vm.dovecot 2>/dev/null; true"
    g.do("sh", "-c", unload)
    g.do("sudo", "-n", f"{OPT}/opt/dovecot/bin/doveconf", "-n", "-c", DOVECOT_CONF)


def _imap_ready(g: Guest) -> bool:
    """The IMAP greeting, not only an open port: when the login process cannot start,
    port 143 still accepts and nothing answers (seen 2026-12-10)."""
    text = g.out("sh", "-c", "sleep 3 | nc -w 5 127.0.0.1 143") or ""
    return "Dovecot ready" in text


def dovecot_check(g: Guest, c: Ctx) -> bool:
    return (
        g.text(DOVECOT_PLIST) == dovecot_plist().strip()
        and _loaded(g, "test.vm.dovecot")
        and _imap_ready(g)
    )


def dovecot_apply(g: Guest, c: Ctx) -> None:
    g.put(DOVECOT_PLIST, dovecot_plist(), sudo=True)
    g.do("sudo", "-n", "chown", "root:wheel", DOVECOT_PLIST)
    _load_daemon(g, DOVECOT_PLIST, "test.vm.dovecot")
    _wait_port(g, 143, "dovecot")
    if not _imap_ready(g):
        raise HarnessError("dovecot listens on 143 but sends no IMAP greeting")


def postfix_check(g: Guest, c: Ctx) -> bool:
    for key, value in postfix_settings(c.home, c.uid, c.gid).items():
        if g.out("/usr/sbin/postconf", "-h", key) != value:
            return False
    return g.text(VMAILBOX) == vmailbox_text().strip() and g.has(VMAILBOX + ".db")


def postfix_apply(g: Guest, c: Ctx) -> None:
    g.put(VMAILBOX, vmailbox_text(), sudo=True)
    g.do("sudo", "-n", "/usr/sbin/postmap", VMAILBOX)
    for key, value in postfix_settings(c.home, c.uid, c.gid).items():
        g.do("sudo", "-n", "/usr/sbin/postconf", "-e", f"{key}={value}")
    g.do("sudo", "-n", "/usr/sbin/postfix", "check")


def postfix_daemon_check(g: Guest, c: Ctx) -> bool:
    return g.has(POSTFIX_PLIST) and _loaded(g, "test.vm.postfix") and _port(g, 25)


def postfix_daemon_apply(g: Guest, c: Ctx) -> None:
    apple = g.do("plutil", "-convert", "xml1", "-o", "-", APPLE_POSTFIX_PLIST)
    g.put(POSTFIX_PLIST, postfix_plist(apple.encode()), sudo=True)
    g.do("sudo", "-n", "chown", "root:wheel", POSTFIX_PLIST)
    _load_daemon(g, POSTFIX_PLIST, "test.vm.postfix")
    _wait_port(g, 25, "postfix")


def _original_paths(c: Ctx) -> tuple[str, str]:
    return (
        f"{c.maildir('test')}/cur/1796000001.M1.vmtest:2,S",
        f"{c.maildir('sig')}/cur/1796000002.M2.vmtest:2,S",
    )


def _has_message(g: Guest, base: str, message_id: str) -> bool:
    """A message with this Message-ID sits in cur or new, whatever its flags (a flag
    rename changes the file name, so a name check would seed a duplicate)."""
    cmd = (  # the header itself: a reply holds the id in In-Reply-To too
        f'grep -l "^Message-ID: <{message_id}>" '
        f'"{base}"/cur/* "{base}"/new/* 2>/dev/null | head -1'
    )
    return bool(g.out("sh", "-c", cmd))


def seed_check(g: Guest, c: Ctx) -> bool:
    return _has_message(g, c.maildir("test"), ORIGINAL_ID) and _has_message(
        g, c.maildir("sig"), SIGNATURE_ID
    )


def seed_apply(g: Guest, c: Ctx) -> None:
    for who in ("test", "sig"):
        base = c.maildir(who)
        g.do("mkdir", "-p", f"{base}/cur", f"{base}/new", f"{base}/tmp")
    for path, name in zip(
        _original_paths(c), ("test-original.eml", "signature-original.eml"), strict=True
    ):
        base, leaf = path.rsplit("/cur/", 1)
        held = f"{base}/tmp/{leaf}"  # Maildir rule: write in tmp/, then move to cur/
        g.put(held, fixture(name))
        g.do("mv", held, path)


def _bulk_count(g: Guest, c: Ctx) -> int:
    cmd = f'ls "{c.maildir("test")}/.Bulk/cur" 2>/dev/null | wc -l'
    return int((g.out("sh", "-c", cmd) or "0").split()[0])


def bulk_check(g: Guest, c: Ctx) -> bool:
    return _bulk_count(g, c) >= c.bulk


def bulk_apply(g: Guest, c: Ctx) -> None:
    have = _bulk_count(g, c)
    base = c.maildir("test")
    name = f"bulk-{c.vm}.tar"
    c.stage.mkdir(parents=True, exist_ok=True)
    bulk_tar(c.stage / name, have, c.bulk)
    g.do("mkdir", "-p", f"{base}/.Bulk/cur", f"{base}/.Bulk/new", f"{base}/.Bulk/tmp")
    g.do("touch", f"{base}/.Bulk/maildirfolder")
    g.do("tar", "-xf", c.share(name), "-C", base, timeout=600)


def gatekeeper_check(g: Guest, c: Ctx) -> bool:
    return "assessments enabled" in (g.out("spctl", "--status") or "")


def gatekeeper_apply(g: Guest, c: Ctx) -> None:
    g.do("sudo", "-n", "spctl", "--global-enable")  # D-24
    if "assessments enabled" not in (g.out("spctl", "--status") or ""):
        raise HarnessError("Gatekeeper stayed off after --global-enable")


# macOS 27 removes AutomaticCheckEnabled after each boot (seen 2026-12-10); the other
# three keys hold, and a check with no download and no install changes nothing
HELD_UPDATE_KEYS = tuple(k for k in UPDATE_KEYS if k != "AutomaticCheckEnabled")


def updates_check(g: Guest, c: Ctx) -> bool:
    return all(
        g.out("defaults", "read", UPDATE_DOMAIN, k) == "0" for k in HELD_UPDATE_KEYS
    )


def updates_apply(g: Guest, c: Ctx) -> None:
    for key in UPDATE_KEYS:  # D-22
        g.do("sudo", "-n", "defaults", "write", UPDATE_DOMAIN, key, "-bool", "false")
    if not updates_check(g, c):
        raise HarnessError("an automatic update key did not read back as off")


def awake_check(g: Guest, c: Ctx) -> bool:
    power = g.out("pmset", "-g") or ""
    saver = g.out(
        "defaults", "-currentHost", "read", "com.apple.screensaver", "idleTime"
    )
    return (
        re.search(r"^\s*displaysleep\s+0\b", power, re.M) is not None
        and re.search(r"^\s*sleep\s+0\b", power, re.M) is not None
        and saver == "0"
    )


def awake_apply(g: Guest, c: Ctx) -> None:
    g.do("sudo", "-n", "pmset", "-a", "displaysleep", "0", "sleep", "0")
    g.do(
        *("defaults", "-currentHost", "write", "com.apple.screensaver"),
        *("idleTime", "-int", "0"),
    )


def _names(data) -> list[str]:
    return [str(v) for p in (data or []) if isinstance(p, dict) for v in p.values()]


def list_check(g: Guest, c: Ctx) -> bool:
    return TEST_CONTAINER in _names(g.tool("reminder_lists"))


def list_apply(g: Guest, c: Ctx) -> None:
    g.tool("create_reminder_list", {"name": TEST_CONTAINER})


def calendar_check(g: Guest, c: Ctx) -> bool:
    return g.eventkit(c.home, CALENDAR_CHECK) == "exists"


def calendar_apply(g: Guest, c: Ctx) -> str | None:
    if g.eventkit(c.home, CALENDAR_CODE) not in ("created", "exists"):
        c.calendar_needs_driver = True
        g.do("touch", f"{c.home}/acceptance/calendar-needs-driver")
        return "needs the driver"  # the record line must not say `done`
    return None


def music_check(g: Guest, c: Ctx) -> bool:
    return g.has(f"{c.home}/acceptance/music-track.done")


def music_apply(g: Guest, c: Ctx) -> None:
    folder = f"{c.home}/{MUSIC_FOLDER}"
    if not g.has(folder):
        raise HarnessError("Music has no first run yet: run the sitting first")
    tone = f"{c.home}/acceptance/vm-test-tone.aiff"
    g.do("say", "-o", tone, "test")
    g.do("mv", tone, folder)
    g.do("touch", f"{c.home}/acceptance/music-track.done")


# The SMTP server of each test account: Mail's account sheet stored the typed
# `127.0.0.1 port 25` as the host `127.0.0.1:25` with port 0, and Mail then greets
# postfix, quits and keeps every message in the Outbox (05.13-06, 2026-12-10).
SMTP_HOST, SMTP_PORT = "127.0.0.1", 25
SMTP_SET = (
    'tell application id "com.apple.mail"\n'
    "  repeat with s in smtp servers\n"
    f'    set server name of s to "{SMTP_HOST}"\n'
    f"    set port of s to {SMTP_PORT}\n"
    "  end repeat\nend tell"
)
SMTP_READ = (
    'tell application id "com.apple.mail" to get {server name, port} of every '
    "smtp server"
)


def smtp_problem(text: str | None) -> str | None:
    """`text` is SMTP_READ's answer: the hosts, then the ports. None when every SMTP
    server is SMTP_HOST on SMTP_PORT."""
    words = [w.strip() for w in (text or "").split(",")]
    half = len(words) // 2
    hosts, ports = words[:half], words[half:]
    if not half or set(hosts) != {SMTP_HOST} or set(ports) != {str(SMTP_PORT)}:
        return f"an SMTP server of Mail is not {SMTP_HOST} port {SMTP_PORT}"
    return None


def smtp_check(g: Guest, c: Ctx) -> bool:
    return smtp_problem(g.out("osascript", "-e", SMTP_READ, timeout=90)) is None


def smtp_apply(g: Guest, c: Ctx) -> None:
    g.do("osascript", "-e", SMTP_SET, timeout=90)


def owned_manifest(g: Guest, c: Ctx) -> dict:
    return {
        "image": GOLDEN,
        "macos": g.out("sw_vers", "-productVersion") or "",
        "old_build": g.text(BUILD_STAMP) or "",
        "dovecot": c.kit_version,
        "kit_sha256": c.kit_sha,
    }


def read_manifest(g: Guest) -> dict:
    return json.loads(g.text(vm_tart.MANIFEST) or "{}")


def write_manifest(g: Guest, **fields) -> None:
    now = {**read_manifest(g), **fields, "updated": datetime.now(UTC).isoformat()}
    g.put(vm_tart.MANIFEST, json.dumps(now, indent=2, sort_keys=True) + "\n", sudo=True)


def manifest_check(g: Guest, c: Ctx) -> bool:
    have = read_manifest(g)
    return all(have.get(k) == v for k, v in owned_manifest(g, c).items())


def manifest_apply(g: Guest, c: Ctx) -> None:
    write_manifest(g, **owned_manifest(g, c))


def steps(c: Ctx) -> list[Step]:
    return [
        Step("kit", kit_check, kit_apply),
        Step("dovecot-config", conf_check, conf_apply),
        Step("dovecot-daemon", dovecot_check, dovecot_apply),
        Step("postfix-config", postfix_check, postfix_apply),
        Step("postfix-daemon", postfix_daemon_check, postfix_daemon_apply),
        Step("seed", seed_check, seed_apply),
        Step("bulk", bulk_check, bulk_apply),
        Step("gatekeeper", gatekeeper_check, gatekeeper_apply),
        Step("updates", updates_check, updates_apply),
        Step("awake", awake_check, awake_apply),
        Step("reminder-list", list_check, list_apply),
        Step("calendar", calendar_check, calendar_apply),
        Step("music-track", music_check, music_apply, sitting=True),
        Step("smtp", smtp_check, smtp_apply, sitting=True),
        Step("manifest", manifest_check, manifest_apply),
    ]


def setup(g: Guest, c: Ctx, scripted_only: bool = False) -> None:
    g.do("mkdir", "-p", f"{c.home}/acceptance")
    for step in steps(c):
        if step.sitting and scripted_only:
            continue
        if step.check(g, c):
            say(f"{step.name}: kept")
            continue
        result = step.apply(g, c)
        say(f"{step.name}: {result or 'done'}")


# --- the check -----------------------------------------------------------------------


def _listeners(g: Guest, port: int) -> list[str]:
    """Listeners of a port. `sudo`: postfix and dovecot run as root, and lsof lists
    only the caller's own processes without it."""
    text = g.out("sudo", "-n", "lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN")
    return listeners_of(text or "", port)


def check_problems(g: Guest, c: Ctx, scripted_only: bool = False) -> list[str]:
    """Everything that is wrong with the image; an empty list is `image-check: ok`."""
    bad = [
        f"{s.name} is not in place"
        for s in steps(c)
        if not (s.sitting and scripted_only) and not s.check(g, c)
    ]
    problem = postfix_problem(
        g.out("/usr/sbin/postconf", "-h", "relayhost") or "",
        g.out("/usr/sbin/postconf", "-h", "default_transport") or "",
        _listeners(g, 25),
    )
    if problem:
        bad.append(problem)
    problem = dovecot_problem(_listeners(g, 143))
    if problem:
        bad.append(problem)
    if scripted_only:
        return bad
    have = read_manifest(g)
    keys = ("driver", "quote_key", "quote_on", "quote_off", "sitting")
    bad += [f"the manifest has no {k}" for k in manifest_missing(have, keys)]
    problem = quote_problem(g, have)
    if problem:
        bad.append(problem)
    if float(have.get("slow_call_s") or 0) < SLOW_CALL_FLOOR_S:
        bad.append(f"slow_call_s is below {SLOW_CALL_FLOOR_S:g}")
    if have.get("old_build") != (g.text(BUILD_STAMP) or "-"):
        bad.append("the installed build differs from the manifest")
    accounts = g.out(
        *("osascript", "-e"),
        'tell application id "com.apple.mail" to get email addresses of every account',
        timeout=90,
    )
    found = set(re.findall(r"[\w.+-]+@[\w.-]+", accounts or ""))
    if found != {TEST_ADDRESS, SIGNATURE_ADDRESS}:
        bad.append("Mail does not hold exactly the two test accounts")
    if not g.out("sh", "-c", f'ls -d "{c.home}"/Pictures/*.photoslibrary'):
        bad.append("Photos has no library")
    try:
        if not vm_tart.doctor_ok(g.doctor()):
            bad.append("doctor() is not 12 of 12")
    except HarnessError as exc:
        bad.append(f"doctor(): {exc}")
    return bad


def quote_problem(g: Guest, have: dict) -> str | None:
    """The live quote setting must be the on value the sitting stored (D-26)."""
    key, on = have.get("quote_key"), have.get("quote_on")
    if not key or on is None:
        return None  # the missing manifest field is reported on its own
    try:
        want = str(on_value(on))
    except HarnessError as exc:
        return str(exc)
    shown = g.out("defaults", "read", "com.apple.mail", key)
    return None if shown == want else "Mail quote setting differs from the manifest"


def run_check(g: Guest, c: Ctx, scripted_only: bool = False) -> int:
    bad = check_problems(g, c, scripted_only)
    say("image-check: ok" if not bad else f"image-check: failed: {bad[0]}")
    for extra in bad[1:]:
        say(f"image-check: also: {extra}")
    return 0 if not bad else 1


# --- maintenance ---------------------------------------------------------------------


def maintain(ops, old_build: Path) -> int:
    """boot, install, setup, check, shutdown, then export (D-22).

    The shutdown runs after any failure, a failed boot included. Export only after a
    passing check and a clean (not forced) shutdown."""
    ok = False
    clean = False
    try:
        ops.boot()
        ops.install(old_build)
        ops.setup()
        ok = ops.check()
    finally:
        clean = ops.shutdown() is not False
    if ok and clean:
        ops.backup()
    return 0 if ok and clean else 1


def stamp_of(app: Path) -> str:
    path = app / "Contents/lib/python3.14/site-packages/macos_apps_mcp/build_stamp"
    return path.read_text().strip() if path.exists() else ""


def golden_state() -> str:
    vms = vm_tart.parse_list(vm_tart.tart("list", "--format", "json").stdout)
    return next((v for v in vms if v["Name"] == GOLDEN), {}).get("State", "missing")


def boot() -> str:
    """The only code that runs the golden (D-13)."""
    stage = vm_tart.ACCEPTANCE_ROOT / "stage"
    stage.mkdir(parents=True, exist_ok=True)
    problem = vm_tart.golden_problem(
        vm_tart.parse_list(vm_tart.tart("list", "--format", "json").stdout)
    )
    if problem:
        raise HarnessError(problem)
    return vm_tart.start(GOLDEN, stage)


def shutdown(dest: str) -> bool:
    """A clean stop: shutdown in the guest, then wait for the stopped state.

    Returns False when the VM had to be force-stopped: that is a failure (no export)."""
    with contextlib.suppress(HarnessError):  # the connection can hang as it goes down
        vm_tart.sh(dest, "sudo", "-n", "shutdown", "-h", "now")
    for _ in range(SHUTDOWN_POLLS):  # whatever the command said: poll first
        if golden_state() == "stopped":
            return True
        time.sleep(3)
    vm_tart.stop(GOLDEN)
    return False


def backup() -> Path:
    root = vm_tart.ACCEPTANCE_ROOT / "golden-backup"
    root.mkdir(parents=True, exist_ok=True)
    out = root / f"{GOLDEN}-{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}.tvm"
    try:
        failed = vm_tart.tart("export", GOLDEN, str(out), timeout=3600).returncode != 0
    except HarnessError:
        failed = True
    if failed:  # a partial export must never count as the newest backup
        if out.is_dir():
            shutil.rmtree(out)
        else:
            out.unlink(missing_ok=True)
        raise HarnessError("tart export failed")
    prune_backups(root)
    return out


def _copy_app(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    subprocess.run(["ditto", str(src), str(dst)], check=True)


class Ops:
    """The real operations of `maintain`."""

    def __init__(self):
        self.dest = ""
        self.booted = False  # this run launched the golden, so only this run stops it
        self.g: Guest | None = None
        self.c: Ctx | None = None

    def boot(self):
        try:
            self.dest = boot()
        finally:  # `start` registers its process before it waits for ssh
            self.booted = vm_tart.GOLDEN in vm_tart._PROCS
        self.g = Guest(self.dest)
        self.c = make_ctx(GOLDEN, self.g)

    def install(self, app: Path):
        app = Path(app)
        if app.suffix != ".app" or not app.stem or not app.is_dir():
            raise HarnessError("--old-build must name a macos-apps-mcp .app folder")
        stage = self.c.stage.resolve()
        if stage in (app.resolve(), *app.resolve().parents):
            raise HarnessError("--old-build must sit outside the stage folder")
        want = stamp_of(app)
        g = self.g
        if want and want == (g.text(BUILD_STAMP) or ""):
            say("old-build: kept")
            return
        staged = self.c.stage / app.name
        if staged.parent != self.c.stage:
            raise HarnessError("the staged build must sit in the stage folder")
        _copy_app(app, staged)
        # an update (docs/DAEMON.md): replace the bundle while the old daemon runs,
        # then restart the daemon. No bootout (it unloads the agent), no pkill (the
        # job's KeepAlive restarts the old code at once).
        g.do("sudo", "-n", "rm", "-rf", vm_tart.APP)
        g.do("ditto", "--noqtn", self.c.share(app.name), vm_tart.APP)
        kick = f'launchctl kickstart -k "gui/$(id -u)/{vm_tart.BUNDLE_ID}"'
        if g.out("sh", "-c", kick) is None:  # the open-after-update path (#568)
            bundle = TARGET_IDS["Finder"]
            script = (
                f'tell application id "{bundle}" to open POSIX file "{vm_tart.APP}"'
            )
            driver_run(g, script)
        vm_tart._wait_daemon(self.dest)
        self._wait_build(want)
        say("old-build: done")

    def _running_build(self) -> str | None:
        """The build the RUNNING daemon reports: GET /identity, or doctor() when the
        daemon is older than #568 and answers 404."""
        try:
            return vm_tart.identity(self.dest).get("build")
        except vm_tart.NoIdentityRoute:
            return vm_tart.doctor(self.dest, 60).get("build")

    def _wait_build(self, want: str, polls: int = 24) -> None:
        """The RUNNING daemon reports the installed build (a stamp file would not show
        an old process that kept running)."""
        for _ in range(polls):
            try:
                got = self._running_build()
            except HarnessError:
                got = None
            if got == want or not want:
                return
            time.sleep(5)
        raise HarnessError("the running daemon does not report the installed build")

    def setup(self):
        setup(self.g, self.c)

    def check(self):
        return run_check(self.g, self.c) == 0

    def shutdown(self):
        if not self.booted or golden_state() != "running":
            return True  # a golden that another run holds is not ours to stop
        dest = self.dest
        for _ in range(SHUTDOWN_POLLS):  # a boot that failed early has no IP yet
            if dest:
                break
            try:
                dest = vm_tart.dest_of(GOLDEN)
            except HarnessError:
                time.sleep(3)
        if not dest:
            vm_tart.stop(GOLDEN)
            return False
        return shutdown(dest)

    def backup(self):
        backup()


# --- the sitting ---------------------------------------------------------------------


def driver_run(
    g: Guest, script: str, route: str = "ssh", timeout: int = 150, args=()
) -> tuple:
    """Run one osascript as the driver. Returns (ok, output-or-error).

    A timeout is a result, not an exception: one unanswered prompt must not stop
    the loop."""
    if route == "ssh":
        try:
            done = vm_tart.sh(g.dest, "osascript", "-e", script, *args, timeout=timeout)
        except HarnessError as exc:
            return False, str(exc)
        return done.returncode == 0, (done.stdout or done.stderr or "").strip()
    job = "$HOME/acceptance/job"
    line = shlex.join(["osascript", "-e", script, *args])
    cmd = f"{line} > {job}.out 2>&1; echo done > {job}.done\n"
    g.do("sh", "-c", f'rm -f "{job}.done"; printf %s "$1" > "{job}.command"', "_", cmd)
    g.do("sh", "-c", f'chmod +x "{job}.command"; open -a Terminal "{job}.command"')
    for _ in range(timeout // 3):
        if vm_tart.sh(g.dest, "sh", "-c", f'test -e "{job}.done"').returncode == 0:
            body = vm_tart.sh(g.dest, "sh", "-c", f'cat "{job}.out"').stdout.strip()
            return "(-" not in body, body
        time.sleep(3)
    return False, "the Terminal job did not finish"


def error_kind(text: str) -> str:
    if "did not finish" in text:
        return "no answer"
    num = re.search(r"\((-\d{1,6})\)", text)
    return {
        "-1743": "automation",
        "-25211": "accessibility",
        "-1719": "accessibility",
        "-1712": "no answer",
    }.get(num[1] if num else "", "other")


def probe_script() -> str:
    """The doctor probe: an Apple event that really reaches the app, so macOS asks.

    `name`, `id` and `running` resolve on the host with no Apple event and no TCC
    check, so they would show no Automation prompt (doctor.py _PROBE)."""
    from macos_apps_mcp import doctor

    return doctor._PROBE


def driver_prompts(g: Guest, route: str, calendar: bool) -> list[str]:
    """Send one real Apple event per target; return the targets that did not answer."""
    unanswered = []
    for target in [*AUTOMATION_TARGETS, *(["Calendar"] if calendar else [])]:
        operator(f"next: an Allow prompt for {target} appears now")
        ok, body = driver_run(g, probe_script(), route, args=(TARGET_IDS[target],))
        if not ok and error_kind(body) in ("automation", "no answer"):
            unanswered.append(target)
    say(
        "driver-targets: all answered"
        if not unanswered
        else f"driver-targets: unanswered: {', '.join(unanswered)}"
    )
    return unanswered


def driver_route(g: Guest, route: str) -> bool:
    """Prove the route with a read that needs Automation AND Accessibility."""
    ok, body = driver_run(g, ROUTE_PROOF, route)
    ok = ok and bool(body)
    say(
        f"driver-route: {route} ok"
        if ok
        else f"driver-route: {route} failed: {error_kind(body)}"
    )
    if ok:
        write_manifest(g, driver=route)
    return ok


def sitting(
    step: str,
    g: Guest,
    c: Ctx,
    route: str = "ssh",
    phase: str | None = None,
    key: str | None = None,
) -> int:
    phase = phase or {"driver": "open", "quote": "click"}.get(step, "")
    cal = g.has(f"{c.home}/acceptance/calendar-needs-driver")
    if (step, phase) not in (("driver", "prompts"), ("quote", "manual")):
        operator(f"next: {next_text(step, route, cal)}")
        time.sleep(3)
    if step == "mail":
        operator(f"account 1: {TEST_ADDRESS}, password vm-test-account-1")
        operator(f"account 2: {SIGNATURE_ADDRESS}, password vm-test-account-2")
        operator("incoming: IMAP 127.0.0.1 port 143, no TLS")
        operator("outgoing: SMTP 127.0.0.1 port 25, no sign-in")
        g.do("open", "-b", "com.apple.mail")  # Mail first: the clipboard survives it
        g.do("sh", "-c", 'printf %s "$1" | pbcopy', "_", "\n".join(SIGNATURE_TEXT))
    elif step == "first-run":
        for name, bundle in FIRST_RUN_APPS:
            operator(f"opening {name}")
            g.do("open", "-b", bundle)
            time.sleep(15)
    elif step == "driver":
        if phase == "open":
            pane = "x-apple.systempreferences:com.apple.preference.security"
            g.do("open", f"{pane}?Privacy_Accessibility")
            return 0
        unanswered = driver_prompts(g, route, cal)
        return 0 if driver_route(g, route) and not unanswered else 1
    elif step == "quote":
        return quote(g, c, phase, key)
    return 0


def _mail_defaults(g: Guest) -> str:
    return g.out("defaults", "export", "com.apple.mail", "-") or ""


def _snapshot(g: Guest, path: str) -> None:
    """Mail's preferences as an XML plist in a guest file (`defaults export <file>`
    writes binary, which `Guest.text` cannot read back)."""
    g.do("sh", "-c", 'defaults export com.apple.mail - > "$1"', "_", path)


def _plist_diff(before: str, after: str) -> dict:
    a = plistlib.loads(before.encode()) if before else {}
    b = plistlib.loads(after.encode()) if after else {}
    return {k: (a.get(k), v) for k, v in b.items() if a.get(k) != v}


def stage_proof(c: Ctx) -> None:
    c.stage.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(PROOF_SRC, c.stage / "ax_key_proof.py")


def run_proof(g: Guest, c: Ctx, sub: str, *args: str) -> str:
    """Run `ax_key_proof.py <sub>` AS the installed bundle (it holds Accessibility)."""
    run = f"{c.home}/acceptance/run"
    proof = f"{c.home}/acceptance/proof"
    g.do(
        "sh",
        "-c",
        f'mkdir -p "{run}" "{proof}"; cp "{c.share("ax_key_proof.py")}" "{proof}/"; '
        f'rm -f "{run}/{sub}.txt" "{run}/{sub}.err"',
    )
    g.do(
        *("open", "-g", "-n", "-W", "--stdout", f"{run}/{sub}.txt"),
        *("--stderr", f"{run}/{sub}.err", "-a", vm_tart.APP),
        *("--args", "-E", "-s", "-P", f"{proof}/ax_key_proof.py", sub, *args),
        timeout=120,
    )
    return g.text(f"{run}/{sub}.txt") or ""


def _finish_quote(g: Guest, c: Ctx, key: str | None = None) -> int:
    """Diff Mail's preferences against the snapshot, store the key, write it back."""
    saved = f"{c.home}/acceptance/quote-before.plist"
    before = g.text(saved)
    if before is None:
        raise HarnessError("no snapshot: run `sitting quote --phase click` first")
    changed = quote_candidates(_plist_diff(before, _mail_defaults(g)))
    if key:
        if key not in changed:
            say("quote: the named key is not a changed bool key")
            operator("changed keys: " + candidate_text(changed))
            return 1
        changed = {key: changed[key]}
    if len(changed) != 1:
        say(f"quote: {len(changed)} keys changed, need 1")
        operator("changed keys: " + candidate_text(changed))
        if len(changed) > 1:
            operator("choose one: run the manual phase again with --key NAME")
        return 1
    ((key, (was, now)),) = changed.items()
    values = quote_values(was, now)
    if values is None:
        say("quote: the changed key has no known off value")
        operator(f"changed key: {key}")
        return 1
    on, off = values
    # stored BEFORE Mail quits: a failure below must not lose the key
    write_manifest(
        g,
        quote_key=key,
        quote_on=on,
        quote_off=off,
        sitting=datetime.now(UTC).isoformat(),
    )
    # no Apple event: the terminal route has no Mail Automation, and a failed quit
    # must stop the write (Mail would write its own value back on exit)
    g.do("sh", "-c", "pkill -x Mail; true")
    for _ in range(10):
        if g.out("pgrep", "-x", "Mail") is None:
            break
        time.sleep(1)
    else:
        raise HarnessError("Mail did not quit: the key was not written")
    g.do("defaults", "write", "com.apple.mail", key, "-bool", "true" if on else "false")
    if g.out("defaults", "read", "com.apple.mail", key) != str(int(on)):
        say("quote: the key did not read back")
        return 1
    say("quote: done")
    return 0


def quote(g: Guest, c: Ctx, phase: str = "click", key: str | None = None) -> int:
    """Find the quote preference key by a defaults diff and store it (D-46).

    `click`: the installed bundle opens Mail Settings at Composing and presses the
    checkbox through Accessibility (no driver grant, no owner action). `manual`: the
    owner has unticked it after a failed click; diff against the same snapshot."""
    if phase == "manual":
        return _finish_quote(g, c, key)
    saved = f"{c.home}/acceptance/quote-before.plist"
    stage_proof(c)
    opened = run_proof(g, c, "mail-quote", "open")
    if "quote-box: found" not in opened:
        # the owner unticks by hand: the manual phase diffs against this snapshot
        _snapshot(g, saved)
        say("quote: the settings checkbox was not found")
        operator(f"next: {next_text('quote-manual')}")
        return 1
    time.sleep(2)
    # the snapshot is taken with Settings open at Composing: opening it moves keys
    _snapshot(g, saved)
    pressed = run_proof(g, c, "mail-quote", "press").strip()
    say(pressed or "quote-click: no output")
    time.sleep(3)
    code = _finish_quote(g, c)
    if code and press_changed(pressed):
        # a second click by the owner would tick the box again
        operator("the box is already unticked: do not click it; run the manual phase")
    elif code:
        operator(f"next: {next_text('quote-click')}")
    return code


def prompts(
    g: Guest, since: str, until: str | None = None, target: str | None = None
) -> None:
    text = g.out(
        "/usr/bin/log",
        *("show", "--start", since, "--style", "compact"),
        *("--predicate", 'subsystem == "com.apple.TCC"'),
        timeout=170,
    )
    if until:  # `log show --end` was seen to pass later lines, so cut here
        text = lines_until(text or "", until)
    if target:
        say(f"driver-prompts: {target} {automation_requests(text or '', target)}")
        return
    n = prompt_count(text or "")
    # lines, not prompts: one prompt can be logged in two forms
    say("tcc-prompt-lines: not readable" if n is None else f"tcc-prompt-lines: {n}")


def calibrate(g: Guest) -> None:
    t0 = time.monotonic()
    is_error, _, _ = vm_tart.call(g.dest, "mail_index_bodies", {"rebuild": True}, 600)
    if is_error:
        raise HarnessError("mail_index_bodies returned an error")
    seconds = round(time.monotonic() - t0, 1)
    write_manifest(g, slow_call_s=seconds)
    say(f"slow_call_s: {seconds}")


# --- kit -----------------------------------------------------------------------------


def kit() -> None:
    """Pack the Homebrew `dovecot` closure for the guest (D-25). Core formula only."""
    env = {**os.environ, "HOMEBREW_NO_AUTO_UPDATE": "1", "HOMEBREW_NO_ANALYTICS": "1"}
    have = subprocess.run(
        ["brew", "list", "--versions", "dovecot"],
        capture_output=True,
        text=True,
        env=env,
    )
    if not have.stdout.strip():  # homebrew/core only, no tap
        brew = subprocess.run(
            ["brew", "install", "dovecot"], capture_output=True, env=env
        )
        if brew.returncode != 0:
            raise HarnessError("brew install dovecot failed")
    deps = subprocess.run(
        ["brew", "deps", "--installed", "--formula", "dovecot"],
        capture_output=True,
        text=True,
        env=env,
        check=True,
    ).stdout.split()
    members = ["dovecot", *deps]
    versions = {}
    for name in members:
        listed = subprocess.run(
            ["brew", "list", "--versions", name],
            capture_output=True,
            text=True,
            env=env,
            check=True,
        ).stdout.split()
        versions[name] = listed[-1]
    allowed = tuple(f"{OPT}/{d}/{n}/" for n in members for d in ("Cellar", "opt"))
    binaries = [f"{OPT}/opt/dovecot/sbin/dovecot"] + [
        str(p)
        for p in Path(f"{OPT}/opt/dovecot/libexec/dovecot").glob("*")
        if p.is_file()
    ]
    for binary in binaries:
        for line in subprocess.run(
            ["otool", "-L", binary], capture_output=True, text=True
        ).stdout.splitlines()[1:]:
            lib = line.split()[0] if line.split() else ""
            if (
                lib
                and not lib.startswith(("/usr/lib/", "/System/"))
                and not lib.startswith(allowed)
            ):
                raise HarnessError(f"a library outside the closure: {Path(lib).name}")
    stage = vm_tart.ACCEPTANCE_ROOT / "stage"
    stage.mkdir(parents=True, exist_ok=True)
    out = stage / KIT_NAME

    def root(info: tarfile.TarInfo) -> tarfile.TarInfo:
        info.uid, info.gid, info.uname, info.gname = 0, 0, "root", "wheel"
        return info

    with tarfile.open(out, "w") as tar:
        for name in members:
            tar.add(
                f"{OPT}/Cellar/{name}/{versions[name]}",
                f"Cellar/{name}/{versions[name]}",
                filter=root,
            )
            tar.add(f"{OPT}/opt/{name}", f"opt/{name}", filter=root)
    sha = hashlib.sha256(out.read_bytes()).hexdigest()
    (stage / f"{KIT_NAME}.sha256").write_text(f"{sha}  {KIT_NAME}\n")
    (stage / f"{KIT_NAME}.version").write_text(versions["dovecot"] + "\n")
    say(f"kit: dovecot {versions['dovecot']} sha256 {sha[:8]}")


# --- CLI -----------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("kit", "boot", "shutdown", "backup"):
        sub.add_parser(name)
    for name in ("setup", "check", "calibrate", "prompts", "sitting", "clock"):
        p = sub.add_parser(name)
        p.add_argument("--vm", required=True)
        if name in ("setup", "check"):
            p.add_argument("--scripted-only", action="store_true")
        if name == "setup":
            p.add_argument("--bulk", type=int, default=BULK_COUNT)
        if name == "prompts":
            p.add_argument("--since", required=True, type=guest_time)
            p.add_argument("--until", type=guest_time)
            p.add_argument("--target", choices=sorted(TARGET_IDS))
        if name == "sitting":
            p.add_argument(
                "step", choices=["list", "mail", "first-run", "driver", "quote"]
            )
            p.add_argument("--route", choices=["ssh", "terminal"], default="ssh")
            # driver: `open` shows the pane, `prompts` runs the Automation prompts once
            # the owner said go. quote: `click` presses the box through Accessibility as
            # the bundle, `manual` diffs after the owner unticked it. A session waits
            # between two phases and relays each `next:` line itself.
            p.add_argument(
                "--phase", choices=["open", "prompts", "click", "manual"], default=None
            )
            p.add_argument("--key", help="quote manual: the key, when several changed")
    p = sub.add_parser("maintain")
    p.add_argument("--old-build", required=True, type=Path)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "kit":
            kit()
        elif args.cmd == "boot":
            boot()
            operator("boot: the VM is up; continue with setup, do not run boot again")
        elif args.cmd == "shutdown":
            if not shutdown(vm_tart.dest_of(GOLDEN)):
                say("shutdown: forced stop")
                return 1
        elif args.cmd == "backup":
            backup()
        elif args.cmd == "maintain":
            return maintain(Ops(), args.old_build)
        else:
            g = Guest(vm_tart.dest_of(args.vm))
            c = make_ctx(args.vm, g, getattr(args, "bulk", BULK_COUNT))
            if args.cmd == "setup":
                setup(g, c, args.scripted_only)
            elif args.cmd == "check":
                return run_check(g, c, args.scripted_only)
            elif args.cmd == "calibrate":
                calibrate(g)
            elif args.cmd == "clock":  # the time source for prompts --since/--until
                operator(g.out("date", "+%Y-%m-%d %H:%M:%S") or "")
            elif args.cmd == "prompts":
                prompts(g, args.since, args.until, args.target)
            elif args.step == "list":
                for i, s in enumerate(["mail", "first-run", "driver", "quote"], 1):
                    operator(f"{i}. {s}: {next_text(s)}")
            else:
                return sitting(args.step, g, c, args.route, args.phase, args.key)
    except HarnessError as exc:
        say(f"harness: error: {exc}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
