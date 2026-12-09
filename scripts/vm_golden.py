"""The golden VM image of the acceptance harness (Phase 05.13): setup, check, backup.

    uv run python scripts/vm_golden.py kit
    uv run python scripts/vm_golden.py setup --vm <clone> --scripted-only
    uv run python scripts/vm_golden.py check --vm <clone> --scripted-only
    uv run python scripts/vm_golden.py prompts --vm <clone> --since "<guest local time>"

D-13: only `boot` and `maintain` run `mcp-golden`. Every step of `setup` reads its state
first and prints `<step>: kept` or `<step>: done`, so a second run changes nothing. A
record line (`image-check:`, `<step>: kept|done`, `tcc-prompts:`, `driver-route:`,
`slow_call_s:`, `old-build:`) passes `public_line`. Operator output (`next:` lines and
the made-up `.test` account values of `sitting mail`) is printed plain, never recorded.
The image holds made-up `.test` accounts only and sends no mail off the VM (D-08, D-55).
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import plistlib
import re
import shlex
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
    for item in listeners:
        if item.rsplit(":", 1)[0] not in LOOPBACK:
            return "postfix port 25 listens on a non-loopback address"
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
    exports = sorted(folder.glob("mcp-golden-*.tvm"))
    gone = exports[:-keep] if keep else exports
    for old in gone:
        if old.is_dir():
            subprocess.run(["rm", "-rf", str(old)], check=True)
        else:
            old.unlink()
    return [p.name for p in gone]


def prompt_count(text: str) -> int | None:
    """Prompting lines in a TCC log text; None when the text holds no TCC line (A16)."""
    lines = text.splitlines()
    if not any("com.apple.TCC" in ln or "tccd" in ln for ln in lines):
        return None
    return sum("AUTHREQ_PROMPTING" in ln for ln in lines)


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
        return f'please untick, then re-tick "{QUOTE_LABEL}" once'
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

    def has(self, path: str) -> bool:
        return vm_tart.sh(self.dest, "test", "-e", path).returncode == 0

    def text(self, path: str) -> str | None:
        done = vm_tart.sh(self.dest, "cat", path)
        return done.stdout.strip() if done.returncode == 0 else None

    def out(self, *cmd: str, timeout: int = 60) -> str | None:
        done = vm_tart.sh(self.dest, *cmd, timeout=timeout)
        return done.stdout.strip() if done.returncode == 0 else None

    def do(self, *cmd: str, timeout: int = 120) -> str:
        return vm_tart.must(self.dest, *cmd, timeout=timeout)

    def put(self, path: str, text: str, sudo: bool = False, mode: str = "644") -> None:
        lead = "sudo -n " if sudo else ""
        script = f'printf %s "$1" | {lead}tee "$2" >/dev/null && {lead}chmod "$3" "$2"'
        self.do("sh", "-c", script, "_", text, path, mode)

    def tool(self, name: str, args: dict | None = None, bound: float = 60):
        is_error, data, _ = vm_tart.call(self.dest, name, args or {}, bound)
        if is_error:
            raise HarnessError(f"the tool {name} returned an error")
        return data

    def doctor(self) -> dict:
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
    apply: Callable[[Guest, Ctx], None]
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
    g.do("sudo", "-n", f"{OPT}/opt/dovecot/bin/doveconf", "-n", "-c", DOVECOT_CONF)


def dovecot_check(g: Guest, c: Ctx) -> bool:
    return (
        g.text(DOVECOT_PLIST) == dovecot_plist().strip()
        and _loaded(g, "test.vm.dovecot")
        and _port(g, 143)
    )


def dovecot_apply(g: Guest, c: Ctx) -> None:
    g.put(DOVECOT_PLIST, dovecot_plist(), sudo=True)
    g.do("sudo", "-n", "chown", "root:wheel", DOVECOT_PLIST)
    _load_daemon(g, DOVECOT_PLIST, "test.vm.dovecot")
    _wait_port(g, 143, "dovecot")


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


def seed_check(g: Guest, c: Ctx) -> bool:
    return all(g.has(p) for p in _original_paths(c))


def seed_apply(g: Guest, c: Ctx) -> None:
    for who in ("test", "sig"):
        base = c.maildir(who)
        g.do("mkdir", "-p", f"{base}/cur", f"{base}/new", f"{base}/tmp")
    test_path, sig_path = _original_paths(c)
    g.put(test_path, fixture("test-original.eml"))
    g.put(sig_path, fixture("signature-original.eml"))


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


def updates_check(g: Guest, c: Ctx) -> bool:
    return all(g.out("defaults", "read", UPDATE_DOMAIN, k) == "0" for k in UPDATE_KEYS)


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


def calendar_apply(g: Guest, c: Ctx) -> None:
    if g.eventkit(c.home, CALENDAR_CODE) not in ("created", "exists"):
        c.calendar_needs_driver = True
        g.do("touch", f"{c.home}/acceptance/calendar-needs-driver")
        operator("calendar: needs the driver")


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
        step.apply(g, c)
        say(f"{step.name}: done")


# --- the check -----------------------------------------------------------------------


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
        listeners_of(g.out("lsof", "-nP", "-iTCP:25", "-sTCP:LISTEN") or "", 25),
    )
    if problem:
        bad.append(problem)
    mail_listeners = listeners_of(
        g.out("lsof", "-nP", "-iTCP:143", "-sTCP:LISTEN") or "", 143
    )
    if any(x.rsplit(":", 1)[0] not in LOOPBACK for x in mail_listeners):
        bad.append("dovecot listens on a non-loopback address")
    if scripted_only:
        return bad
    have = read_manifest(g)
    for key in ("driver", "quote_key", "quote_on", "quote_off", "sitting"):
        if not have.get(key):
            bad.append(f"the manifest has no {key}")
    if float(have.get("slow_call_s") or 0) < SLOW_CALL_FLOOR_S:
        bad.append(f"slow_call_s is below {SLOW_CALL_FLOOR_S:g}")
    if have.get("old_build") != (g.text(BUILD_STAMP) or "-"):
        bad.append("the installed build differs from the manifest")
    shown = g.out(
        *("osascript", "-e"),
        'tell application id "com.apple.mail" to get email addresses of every account',
        timeout=90,
    )
    found = set(re.findall(r"[\w.+-]+@[\w.-]+", shown or ""))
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


def run_check(g: Guest, c: Ctx, scripted_only: bool = False) -> int:
    bad = check_problems(g, c, scripted_only)
    say("image-check: ok" if not bad else f"image-check: failed: {bad[0]}")
    for extra in bad[1:]:
        say(f"image-check: also: {extra}")
    return 0 if not bad else 1


# --- maintenance ---------------------------------------------------------------------


def maintain(ops, old_build: Path) -> int:
    """boot, install, setup, check, shutdown, then export (D-22).

    Never an export after a failed check."""
    ops.boot()
    try:
        ops.install(old_build)
        ops.setup()
        ok = ops.check()
    finally:
        ops.shutdown()
    if ok:
        ops.backup()
    return 0 if ok else 1


def stamp_of(app: Path) -> str:
    path = app / "Contents/lib/python3.14/site-packages/macos_apps_mcp/build_stamp"
    return path.read_text().strip() if path.exists() else ""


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


def shutdown(dest: str) -> None:
    """A clean stop: shutdown in the guest, then wait for the stopped state."""
    vm_tart.sh(dest, "sudo", "-n", "shutdown", "-h", "now")
    for _ in range(30):
        vms = vm_tart.parse_list(vm_tart.tart("list", "--format", "json").stdout)
        if next((v for v in vms if v["Name"] == GOLDEN), {}).get("State") == "stopped":
            return
        time.sleep(3)
    vm_tart.down(GOLDEN, keep=True)


def backup() -> Path:
    root = vm_tart.ACCEPTANCE_ROOT / "golden-backup"
    root.mkdir(parents=True, exist_ok=True)
    out = root / f"{GOLDEN}-{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}.tvm"
    done = vm_tart.tart("export", GOLDEN, str(out), timeout=3600)
    if done.returncode != 0:
        raise HarnessError("tart export failed")
    prune_backups(root)
    return out


class Ops:
    """The real operations of `maintain`."""

    def __init__(self):
        self.dest = ""
        self.g: Guest | None = None
        self.c: Ctx | None = None

    def boot(self):
        self.dest = boot()
        self.g = Guest(self.dest)
        self.c = make_ctx(GOLDEN, self.g)

    def install(self, app: Path):
        want = stamp_of(app)
        if want and want == (self.g.text(BUILD_STAMP) or ""):
            say("old-build: kept")
            return
        stage = self.c.stage
        subprocess.run(["rm", "-rf", str(stage / app.name)], check=True)
        subprocess.run(["ditto", str(app), str(stage / app.name)], check=True)
        self.g.do("sudo", "-n", "rm", "-rf", vm_tart.APP)
        self.g.do("ditto", "--noqtn", self.c.share(app.name), vm_tart.APP)
        driver_run(
            self.g, f'tell application "Finder" to open POSIX file "{vm_tart.APP}"'
        )
        vm_tart._wait_daemon(self.dest)
        say("old-build: done")

    def setup(self):
        setup(self.g, self.c)

    def check(self):
        return run_check(self.g, self.c) == 0

    def shutdown(self):
        shutdown(self.dest)

    def backup(self):
        backup()


# --- the sitting ---------------------------------------------------------------------


def driver_run(g: Guest, script: str, route: str = "ssh", timeout: int = 150) -> tuple:
    """Run one osascript as the driver. Returns (ok, output-or-error)."""
    if route == "ssh":
        done = vm_tart.sh(g.dest, "osascript", "-e", script, timeout=timeout)
        return done.returncode == 0, (done.stdout or done.stderr or "").strip()
    job = "$HOME/acceptance/job"
    cmd = (
        f"osascript -e {shlex.quote(script)} > {job}.out 2>&1; echo done > {job}.done\n"
    )
    g.do("sh", "-c", f'rm -f "{job}.done"; printf %s "$1" > "{job}.command"', "_", cmd)
    g.do("sh", "-c", f'chmod +x "{job}.command"; open -a Terminal "{job}.command"')
    for _ in range(timeout // 3):
        if vm_tart.sh(g.dest, "sh", "-c", f'test -e "{job}.done"').returncode == 0:
            body = vm_tart.sh(g.dest, "sh", "-c", f'cat "{job}.out"').stdout.strip()
            return "(-" not in body, body
        time.sleep(3)
    return False, "the Terminal job did not finish"


def error_kind(text: str) -> str:
    num = re.search(r"\((-\d{1,6})\)", text)
    return {
        "-1743": "automation",
        "-25211": "accessibility",
        "-1719": "accessibility",
    }.get(num[1] if num else "", "other")


def sitting(
    step: str, g: Guest, c: Ctx, route: str = "ssh", phase: str = "open"
) -> int:
    cal = g.has(f"{c.home}/acceptance/calendar-needs-driver")
    if step != "driver" or phase == "open":
        operator(f"next: {next_text(step, route, cal)}")
        time.sleep(3)
    if step == "mail":
        operator(f"account 1: {TEST_ADDRESS}, password vm-test-account-1")
        operator(f"account 2: {SIGNATURE_ADDRESS}, password vm-test-account-2")
        operator("incoming: IMAP 127.0.0.1 port 143, no TLS")
        operator("outgoing: SMTP 127.0.0.1 port 25, no sign-in")
        g.do("sh", "-c", 'printf %s "$1" | pbcopy', "_", "\n".join(SIGNATURE_TEXT))
        g.do("open", "-b", "com.apple.mail")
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
        for target in [*AUTOMATION_TARGETS, *(["Calendar"] if cal else [])]:
            operator(f"next: an Allow prompt for {target} appears now")
            driver_run(g, f'tell application "{target}" to get name', route)
        ok, body = driver_run(
            g, 'tell application "System Events" to get name of first process', route
        )
        say(
            f"driver-route: {route} ok"
            if ok
            else f"driver-route: {route} failed: {error_kind(body)}"
        )
        if ok:
            write_manifest(g, driver=route)
        return 0 if ok else 1
    elif step == "quote":
        return quote(g, c)
    return 0


def _mail_defaults(g: Guest) -> str:
    return g.out("defaults", "export", "com.apple.mail", "-") or ""


def _plist_diff(before: str, after: str) -> dict:
    a = plistlib.loads(before.encode()) if before else {}
    b = plistlib.loads(after.encode()) if after else {}
    return {k: (a.get(k), v) for k, v in b.items() if a.get(k) != v}


CLICK = """
tell application "System Events" to tell process "Mail"
  repeat with e in (entire contents of window 1)
    if role of e is "AXCheckBox" and title of e contains "Quote the text" then
      click e
      return "clicked"
    end if
  end repeat
  return "not found"
end tell
"""


def quote(g: Guest, c: Ctx) -> int:
    """Find the quote preference key by a defaults diff and store it (D-46)."""
    g.do("open", "-b", "com.apple.mail")
    before = _mail_defaults(g)
    driver_run(g, 'tell application "Mail" to activate')
    driver_run(
        g, 'tell application "System Events" to keystroke "," using command down'
    )
    time.sleep(2)
    driver_run(g, CLICK)
    time.sleep(2)
    changed = _plist_diff(before, _mail_defaults(g))
    if not changed:
        operator(f"next: {next_text('quote-click')}")
        time.sleep(30)
        changed = _plist_diff(before, _mail_defaults(g))
    candidates = {k: v for k, v in changed.items() if "uote" in k or "eply" in k}
    if len(candidates) != 1:
        say("quote: no single key found")
        return 1
    ((key, (was, now)),) = candidates.items()
    g.do("osascript", "-e", 'tell application "Mail" to quit')
    time.sleep(3)
    kind = "-bool" if isinstance(was, bool) or isinstance(now, bool) else "-int"
    on = "true" if was in (True, None) and kind == "-bool" else str(was)
    g.do("defaults", "write", "com.apple.mail", key, kind, on)
    if g.out("defaults", "read", "com.apple.mail", key) not in ("1", "0"):
        say("quote: the key did not read back")
        return 1
    write_manifest(
        g,
        quote_key=key,
        quote_off=str(now),
        quote_on=str(was),
        sitting=datetime.now(UTC).isoformat(),
    )
    say("quote: done")
    return 0


def prompts(g: Guest, since: str) -> None:
    text = g.out(
        "/usr/bin/log",
        *("show", "--start", since, "--style", "compact"),
        *("--predicate", 'subsystem == "com.apple.TCC"'),
        timeout=120,
    )
    n = prompt_count(text or "")
    say("tcc-prompts: not readable" if n is None else f"tcc-prompts: {n}")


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
    for name in ("setup", "check", "calibrate", "prompts", "sitting"):
        p = sub.add_parser(name)
        p.add_argument("--vm", required=True)
        if name in ("setup", "check"):
            p.add_argument("--scripted-only", action="store_true")
        if name == "setup":
            p.add_argument("--bulk", type=int, default=BULK_COUNT)
        if name == "prompts":
            p.add_argument("--since", required=True)
        if name == "sitting":
            p.add_argument(
                "step", choices=["list", "mail", "first-run", "driver", "quote"]
            )
            p.add_argument("--route", choices=["ssh", "terminal"], default="ssh")
            # driver: `open` shows the pane; `prompts` runs the Automation prompts once
            # the owner said go (the session waits between the two)
            p.add_argument("--phase", choices=["open", "prompts"], default="open")
    p = sub.add_parser("maintain")
    p.add_argument("--old-build", required=True, type=Path)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "kit":
            kit()
        elif args.cmd == "boot":
            vm_tart.sh(boot(), "true")
        elif args.cmd == "shutdown":
            shutdown(vm_tart.dest_of(GOLDEN))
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
            elif args.cmd == "prompts":
                prompts(g, args.since)
            elif args.step == "list":
                for i, s in enumerate(["mail", "first-run", "driver", "quote"], 1):
                    operator(f"{i}. {s}: {next_text(s)}")
            else:
                return sitting(args.step, g, c, args.route, args.phase)
    except HarnessError as exc:
        say(f"harness: error: {exc}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
