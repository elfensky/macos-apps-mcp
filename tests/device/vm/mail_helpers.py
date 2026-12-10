"""The Mail helpers of the VM checks M13 to M17 (Phase 05.13, plan 06).

D-15: Mail's Drafts autosave lands 5 to 70 s late (docs/mail-applescript-facts.md
sections 2 and 4e). So every Mail write of the run calls `wrote(vm)` right after it
returns, and every Drafts read (a presence or absence read, or a baseline) first waits
until the last write of the RUN + 120 s (`read_due`). A read in one test therefore
also waits for the last write of an earlier test.

A broken fixture (no original, a quote key that does not read back) is a
HarnessError, never a failed check (D-06, D-40).
"""

from __future__ import annotations

import asyncio
import re
import shlex
import time

from macos_apps_mcp.adapters import mail_addressing
from scripts import vm_golden
from scripts.vm_tart import HarnessError, public_line
from tests.device.vm.driver import Driver
from tests.device.vm.probe_run import probe

MAIL = "com.apple.mail"
DRAFTS_WAIT_S = 120  # D-15: a Drafts read waits until the last write + 2 min
LATE_WAIT_S = 900  # M17's second read: the send's return + 15 min
# FIX-36: a drafts_copy_reason with one of these codes means a read bound of the
# Drafts sweep sits below normal mail (#626)
READ_BOUND_CODES = frozenset(
    {"combining_run", "header_too_large", "message_too_large", "too_many_rows"}
)
# which -> (the subject, the Message-ID, a line that only the original's quote holds:
# the signature original's last line is also in the sig account's signature, #609)
FIXTURES = {
    "test": (
        vm_golden.ORIGINAL_SUBJECT,
        vm_golden.ORIGINAL_ID,
        "It is the original message that the reply checks answer.",
    ),
    "signature": (
        vm_golden.SIGNATURE_SUBJECT,
        vm_golden.SIGNATURE_ID,
        "It is the original message for the account that has a signature.",
    ),
}


def read_due(t_return: float | None, seconds: float, now: float) -> float:
    """The rest of the wait before a read at `t_return + seconds`; 0.0 when no write
    of the run returned yet, or when the bound is reached."""
    if t_return is None:
        return 0.0
    return max(0.0, t_return + seconds - now)


def wrote(vm) -> float:
    """Call right after each Mail write returns: the last write of the run."""
    t = time.monotonic()
    vm.state["mail_write_t"] = t
    return t


def wait_after_write(vm, seconds: float = DRAFTS_WAIT_S) -> None:
    time.sleep(read_due(vm.state.get("mail_write_t"), seconds, time.monotonic()))


def baseline(vm) -> str:
    """The Drafts baseline (rowids in a guest file), taken no earlier than the last
    write of the run + 120 s. Returns the guest path, the token of `drafts-since`."""
    wait_after_write(vm)
    token = f"{vm.guest_dir}/drafts-{time.time_ns()}.json"
    probe(vm, "drafts-baseline", token)
    return token


def wait_and_read_drafts(vm, token: str, t_return: float | None, seconds: float) -> int:
    """New `Re:` rows in Drafts since the baseline, read at `t_return + seconds`."""
    time.sleep(read_due(t_return, seconds, time.monotonic()))
    return int(probe(vm, "drafts-since", token, "Re:")["new"])


def call(guard, tool: str, bound: float = 180, *, stamps: dict | None = None, **args):
    """One tool call through the Guard on its own connection, bounded (D-16).
    Returns `(is_error, data, error_text, seconds)`. `stamps["connect"]` gets the
    monotonic time the shim connection was up, right before the tool call."""

    async def go():
        async with guard.connect():
            if stamps is not None:
                stamps["connect"] = time.monotonic()
            return await guard.call(tool, **args)

    try:
        return asyncio.run(asyncio.wait_for(go(), bound))
    except TimeoutError:
        raise HarnessError(f"{tool} did not return within {bound:g} s") from None


def must_call(guard, tool: str, bound: float = 180, **args):
    """`call`, where an error is a broken fixture. Returns the data."""
    is_error, data, text, _ = call(guard, tool, bound, **args)
    if is_error:
        raise HarnessError(f"{tool} failed: {public_line(text[:200])}")
    return data


def drafts_rows(guard) -> list[dict]:
    """The `drafts()` rows. A truncated answer cannot prove that a draft is absent."""
    data = must_call(guard, "drafts", 120) or {}
    if data.get("truncated"):
        raise HarnessError("drafts() is truncated: an absence cannot be proven")
    return data.get("results") or []


def original(vm, guard, which: str) -> dict:
    """The seeded original (`test` or `signature`): exactly one INBOX row with the
    fixture's subject and Message-ID, else a broken fixture. The Guard then owns it,
    so `mail_reply` and `reply_all` may answer it. Returns {"id", "mailbox"}."""
    subject, mid, _ = FIXTURES[which]
    data = must_call(guard, "mail_search", 60, subject=subject, mailbox="INBOX")
    rows = (data or {}).get("results") or []
    if len(rows) != 1 or rows[0].get("id", "").strip("<>") != mid:
        raise HarnessError(
            f"the {which} fixture: mail_search found {len(rows)} rows, need its one "
            "original"
        )
    row = rows[0]
    # the fixture has no run marker, so adopt_mail cannot own it: its exact id is
    # proven above (the vm profile only)
    guard.owned.mail.add(row["id"])
    return {"id": row["id"], "mailbox": row["folder"]}


def parse_ids(text: str) -> set[int]:
    return {int(i) for i in text.replace(" ", "").split(",") if i}


def outgoing_ids(vm) -> set[int]:
    """Mail's outgoing message ids (the compose windows), read by the driver."""
    return parse_ids(
        Driver(vm).osascript(
            f'tell application id "{MAIL}" to get id of every outgoing message'
        )
    )


def discard_reply(vm, orig: dict, before: set[int]) -> bool:
    """Discard the reply window opened since `before` through the probe, which acts
    only when its subject ends with the original's (F6). False when no window opened
    (a refusal that cleaned up); the discarded id must read gone (-1728)."""
    new = outgoing_ids(vm) - before
    if not new:
        return False
    if len(new) != 1:
        raise HarnessError(f"{len(new)} new compose windows to discard, need 1")
    account, path = mail_addressing.mailbox_args(orig["mailbox"])
    out = probe(
        vm,
        "discard",
        str(new.pop()),
        "--original",
        orig["id"].strip("<>"),
        account,
        path,
    )
    wrote(vm)
    if out.get("discard") != "dead-1728":
        raise HarnessError(f"the reply discard read {out.get('discard')!r}")
    return True


def guest_rc(done, what: str, ok: tuple[int, ...] = (0, 1)) -> int:
    """The exit code of a guest read that decides a verdict. Any other code (ssh's
    255 for a dropped session, a tool's own error) is a HarnessError, never "no"."""
    if done.returncode not in ok:
        raise HarnessError(f"{what}: the guest read failed (exit {done.returncode})")
    return done.returncode


def mail_running(vm) -> bool:
    return guest_rc(vm.sh("pgrep", "-x", "Mail", timeout=30), "pgrep Mail") == 0


MAIL_APP = "/System/Applications/Mail.app/"
# D-44 and facts section 7 tie #585 to Mail's QUICK LOOK extension. The share and the
# storage extensions may run too, but they do not count: one carries Mail's name only
# in CFBundleDisplayName (05.12-RESEARCH), and MailCacheDelete runs with Mail quit.
QUICK_LOOK = MAIL_APP + "Contents/PlugIns/MailQuickLookExtension.appex/"
# the session start pushes the fixtures; Quick Look of an `.eml` runs
# MailQuickLookExtension while qlmanage runs (seen in a clone, 2026-12-10)
QL_FILE = "fixtures/test-original.eml"  # under vm.guest_dir


def quick_look_procs(ps_text: str) -> int:
    """Processes of MailQuickLookExtension in a `ps -o comm=` list."""
    return sum(1 for ln in ps_text.splitlines() if ln.strip().startswith(QUICK_LOOK))


def read_quick_look(vm) -> int:
    return quick_look_procs(vm.must("/bin/ps", "-axww", "-o", "comm=", timeout=30))


def start_quick_look(vm, bound: float = 20) -> int:
    """Make MailQuickLookExtension run (D-44, A17): when it does not run, a Quick
    Look preview of the fixture `.eml` starts it (it runs while qlmanage runs; stop
    it with `pkill -x qlmanage`). Returns the count read back; 0 means it could not
    be started."""
    n = read_quick_look(vm)
    if n:
        return n
    path = f"{vm.guest_dir}/{QL_FILE}"
    vm.must(
        "sh",
        "-c",
        f"nohup qlmanage -p {shlex.quote(path)} >/dev/null 2>&1 </dev/null &",
        timeout=60,
    )
    end = time.monotonic() + bound
    while time.monotonic() < end:
        n = read_quick_look(vm)
        if n:
            return n
        time.sleep(2)
    return 0


def quit_mail(vm, bound: float = 60) -> None:
    """Quit Mail through the driver and wait until no Mail process runs."""
    if mail_running(vm):
        Driver(vm).quit(MAIL)
    end = time.monotonic() + bound
    while time.monotonic() < end:
        if not mail_running(vm):
            return
        time.sleep(1)
    raise HarnessError(f"Mail did not quit within {bound:g} s")


def open_mail(vm, bound: float = 60) -> None:
    vm.must("open", "-g", "-b", MAIL)
    end = time.monotonic() + bound
    while time.monotonic() < end:
        if mail_running(vm):
            time.sleep(5)  # the accounts load after the process starts
            return
        time.sleep(1)
    raise HarnessError(f"Mail did not start within {bound:g} s")


def quote_setting(vm, on: bool) -> None:
    """Mail's "Quote the text of the original message": quit Mail, write the manifest
    key, read it back, open Mail. Never written while Mail runs (Pitfall 5): Mail
    can write its own value back at quit."""
    key = vm.manifest.get("quote_key")
    if not key:
        raise HarnessError("the manifest has no quote_key")
    want = vm_golden.on_value(vm.manifest.get("quote_on"))
    value = want if on else 1 - want
    quit_mail(vm)
    wrote(vm)  # the quit is a Mail write: Mail may save open windows
    vm.must("defaults", "write", MAIL, key, "-bool", "true" if value else "false")
    if vm.must("defaults", "read", MAIL, key) != str(value):
        raise HarnessError("the Mail quote setting did not read back")
    open_mail(vm)


def names_mail(text: str) -> bool:
    """A refusal names Mail: its exact name as a word, or its bundle id."""
    return MAIL in text or re.search(r"(?<![\w.])Mail(?![\w])", text) is not None


def window_check_refusal(text: str) -> bool:
    """D-45's refusal: the text HOLDS `window check:`. The app wraps it, as in
    `mail_reply did not complete (window check: ...)`, so it never starts with it."""
    return "window check:" in text


def guest_time(vm) -> str:
    """The guest clock, in the form `log show --start` takes."""
    return vm.must("date", "+%Y-%m-%d %H:%M:%S")


def tcc_prompts(vm, since: str) -> int | None:
    """Prompting lines of the TCC log since `since` (A16); None when the predicate
    finds no TCC line at all (the log is not readable this way). A failed read is a
    HarnessError: it can never read as 0 prompts."""
    done = vm.sh(
        "/usr/bin/log",
        "show",
        "--style",
        "compact",
        "--start",
        since,
        "--predicate",
        'subsystem == "com.apple.TCC"',
        timeout=180,
    )
    guest_rc(done, "the TCC log", ok=(0,))
    lines = [ln for ln in (done.stdout or "").splitlines() if "TCC" in ln]
    if not lines:
        return None
    marks = ("AUTHREQ_PROMPTING", "Prompting for access")
    return sum(1 for ln in lines if any(m in ln for m in marks))


def note(vm, name: str, line: str) -> None:
    """One evidence line in `$E/<name>.txt` (through public_line, D-56)."""
    vm.evidence.mkdir(parents=True, exist_ok=True)
    with (vm.evidence / f"{name}.txt").open("a") as f:
        f.write(public_line(line) + "\n")


def repair_smtp(vm) -> None:
    """A golden made before its `smtp` step keeps the host `127.0.0.1:25` with port
    0, and Mail cannot send. The step runs in the next `maintain` too (`setup` runs
    the sitting steps unless `--scripted-only`). Until a golden holds it, set the
    values of `vm_golden.SMTP_SET` in this clone only; the golden is never changed
    here (D-13). Read back, else a broken fixture."""
    driver = Driver(vm)
    driver.osascript(vm_golden.SMTP_SET)
    problem = vm_golden.smtp_problem(driver.osascript(vm_golden.SMTP_READ))
    if problem:
        raise HarnessError(problem)


# --- M16 (D-47): the owner's strict rule of 2026-12-10 ---------------------------

SETTLE = "did not appear in the reply within"
RESIDUAL = "(the #610 residual)"


def m16_try(is_error: bool, text: str, out: dict, changed: bool) -> str | None:
    """One try of M16: "passed", a failure text, or None (try again). EVERY changed
    hand window fails and names the #610 residual. A pass needs the settle refusal
    AND a real stop (the window was seen, Mail was stopped)."""
    settle = is_error and SETTLE in text
    if changed:
        what = "a settle refusal" if settle else "a refusal" if is_error else "a reply"
        return f"the hand window changed after {what} {RESIDUAL}"
    stopped = out.get("window_seen") == "yes" and int(out.get("stopped_ms") or 0) > 0
    return "passed" if settle and stopped else None
