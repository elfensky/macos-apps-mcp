"""GATE-04/GATE-06: one registration record per tool.

Each test pins one property of the ``registry.TOOLS`` record store: the live FastMCP
tool list equals exactly the registered records (in every capability-gate mode), a
duplicate name at import is a bug, an unprefixed write must state its verb explicitly
(no silent "write" fallback), and the GATE-06 audit-verb map holds for the twelve
tools CONTEXT.md names.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest
from fastmcp import Client

import macos_apps_mcp.audit as au
import macos_apps_mcp.deploy as deploy
import macos_apps_mcp.registry as reg
import macos_apps_mcp.server as srv
import macos_apps_mcp.tiers as tiers

# The hand tables exactly as they stood on develop before this plan (01-12) turned
# tests/test_tool_annotations.py's three hand tables into views over registry.TOOLS —
# frozen here as the pin, so that move changes no fact. Copied verbatim from that
# file's _ADDITIVE_TOOLS/_DESTRUCTIVE_TOOLS/_PERMISSION before editing it.
_DEVELOP_ADDITIVE = frozenset(
    {
        "create_reminder",
        "create_reminder_list",
        "create_event",
        "create_contact",
        "create_draft",
        "mail_reply",
        "create_note",
        "create_mailbox",
        "save_mail_attachment",
        "export_mail",
        "export_photo",
        "music_control",
        "play_playlist",
        "set_volume",
        "set_mode",
    }
)
_DEVELOP_DESTRUCTIVE = frozenset(
    {
        "update_reminder",
        "complete_reminder",
        "delete_reminder",
        "update_event",
        "delete_event",
        "delete_note",
        "run_shortcut",
        "safari_open",  # send tier: the URL leaves this machine
        "update_note",
        "delete_draft",
        "move_mail",
        "trash_mail",
        "mail_undo",
        "update_mail_status",
        "send_mail",
        "reply_all",
        "forward_mail",
    }
)
_DEVELOP_PERMISSION = {
    "ping": None,
    "now": None,
    "doctor": None,
    "audit": None,
    "usage": None,
    "reminders": ("EventKit", "Full Disk Access"),
    "events": "EventKit",
    "free_busy": "EventKit",
    "reminder_lists": "EventKit",
    "calendars": "EventKit",
    "create_reminder": "EventKit",
    "create_reminder_list": "EventKit",
    "update_reminder": "EventKit",
    "complete_reminder": ("EventKit", "Full Disk Access"),
    "delete_reminder": ("EventKit", "Full Disk Access"),
    "create_event": "EventKit",
    "update_event": "EventKit",
    "delete_event": "EventKit",
    "contacts": "Automation",
    "mail": "Automation",
    "mail_body": "Automation",
    "mail_bodies": "Full Disk Access",
    "mail_attachments": "Automation",
    "mail_needs_response": "Automation",
    "mail_awaiting_reply": "Automation",
    "mail_index_bodies": "Full Disk Access",
    "mail_index_ids": "Full Disk Access",
    "mail_thread": "Full Disk Access",
    "mail_overview": ("Full Disk Access", "Automation"),
    "mail_search": ("Full Disk Access", "Automation"),
    "create_draft": "Automation",
    "mail_reply": ("Automation", "Accessibility"),
    "drafts": "Automation",
    "delete_draft": "Automation",
    "create_mailbox": ("Automation", "Full Disk Access"),
    "mail_stats": "Full Disk Access",
    "export_mail": "Full Disk Access",
    "save_mail_attachment": ("Automation", "Full Disk Access"),
    "move_mail": ("Automation", "Full Disk Access"),
    "trash_mail": ("Automation", "Full Disk Access"),
    "mail_undo": ("Automation", "Full Disk Access"),
    "mail_duplicates": "Full Disk Access",
    "update_mail_status": "Automation",
    "send_mail": "Automation",
    "reply_all": ("Automation", "Accessibility"),
    "forward_mail": "Automation",
    "notes": "Automation",
    "notes_all": "Automation",
    "note_bodies": "Automation",
    "photos": "Full Disk Access",
    "photo_albums": "Full Disk Access",
    "photo_info": "Full Disk Access",
    "export_photo": "Full Disk Access",
    "messages_chats": "Automation",
    "messages_search": "Full Disk Access",
    "messages_with": "Full Disk Access",
    "message_body": "Full Disk Access",
    "safari_tabs": "Automation",
    "delete_note": "Automation",
    "create_note": "Automation",
    "update_note": "Automation",
    "create_contact": "Automation",
    "safari_open": "Automation",
    "shortcuts": "Shortcuts CLI",
    "run_shortcut": "Shortcuts CLI",
    "music_search": "Automation",
    "now_playing": "Automation",
    "music_control": "Automation",
    "play_playlist": "Automation",
    "set_volume": "Automation",
    "set_mode": "Automation",
}


def _live() -> set[str]:
    async def _run():
        async with Client(srv.mcp) as c:
            return {t.name for t in await c.list_tools()}

    return asyncio.run(_run())


def _subprocess_registry_snapshot(env_extra: dict[str, str]) -> dict:
    """Run a fresh interpreter with ``env_extra`` set BEFORE import — the only way to
    exercise the import-time registration gate (MACOS_APPS_READ_ONLY /
    MACOS_APPS_ALLOW_SEND are read once, at module import)."""
    code = (
        "import asyncio, json; "
        "import macos_apps_mcp.server as srv, macos_apps_mcp.registry as reg; "
        "from fastmcp import Client\n"
        "async def _run():\n"
        "    async with Client(srv.mcp) as c:\n"
        "        return sorted(t.name for t in await c.list_tools())\n"
        "print(json.dumps({"
        "'tools': asyncio.run(_run()), "
        "'registered': sorted(n for n, r in reg.TOOLS.items() if r.registered), "
        "'all_recorded': sorted(reg.TOOLS), "
        "'adapters': {n: r.adapter for n, r in reg.TOOLS.items()}}))"
    )
    env = {"PATH": "/usr/bin:/bin", "HOME": os.environ["HOME"], **env_extra}
    out = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_fastmcp_lists_exactly_the_registered_records():
    # default (this process): the live FastMCP list equals the registered records.
    live = _live()
    registered = {n for n, r in reg.TOOLS.items() if r.registered}
    assert registered == live
    # gated-off outbound tools are still RECORDED — never simply absent (GATE-04's
    # elevation-of-privilege mitigation, and what lets doctor say "mail: off").
    # Robust to MACOS_APPS_ALLOW_SEND=mail already being set in THIS process,
    # mirroring test_tool_annotations.py's convention.
    send_gate_on = tiers.allow_send("mail")
    for name in ("send_mail", "reply_all", "forward_mail"):
        assert name in reg.TOOLS
        assert reg.TOOLS[name].registered is send_gate_on

    # MACOS_APPS_ALLOW_SEND=mail: the outbound tools also register.
    got_send = _subprocess_registry_snapshot({"MACOS_APPS_ALLOW_SEND": "mail"})
    assert got_send["tools"] == got_send["registered"]
    assert {"send_mail", "reply_all", "forward_mail"} <= set(got_send["tools"])

    # MACOS_APPS_READ_ONLY=1: no write/send tool is LISTED, but every one is still
    # RECORDED (registered=False) — that is the whole point of the record.
    got_ro = _subprocess_registry_snapshot({"MACOS_APPS_READ_ONLY": "1"})
    assert got_ro["tools"] == got_ro["registered"]
    assert "create_event" not in got_ro["tools"]
    assert "send_mail" not in got_ro["tools"]
    assert "create_event" in got_ro["all_recorded"]
    assert "send_mail" in got_ro["all_recorded"]


_PHOTOS_TOOLS = {"photos", "photo_albums", "photo_info", "export_photo"}
_META_TOOLS = {"ping", "now", "doctor", "audit", "usage"}


def test_adapters_off_env_unregisters_the_adapter_but_keeps_the_records():
    # D-02: an OFF adapter's tools are ABSENT (never registered-and-erroring) but still
    # RECORDED; meta tools (adapter=None) are never gated.
    got = _subprocess_registry_snapshot({"MACOS_APPS_ADAPTERS_OFF": "photos"})
    assert got["tools"] == got["registered"]
    assert not _PHOTOS_TOOLS & set(got["tools"])
    assert set(got["all_recorded"]) >= _PHOTOS_TOOLS
    assert set(got["tools"]) >= _META_TOOLS


def test_adapters_off_file_is_read_only_in_the_daemon_role(tmp_path):
    # D-01: the file is the daemon's fallback, the twin of allow_send. HOME is a tmp dir
    # so the subprocess reads <tmp>/.local/state/macos-apps-mcp/adapters_off.
    f = tmp_path / ".local/state/macos-apps-mcp/adapters_off"
    f.parent.mkdir(parents=True)
    f.write_text("photos\n")
    daemon = _subprocess_registry_snapshot(
        {"HOME": str(tmp_path), "MACOS_APPS_MCP_ROLE": "daemon"}
    )
    assert not _PHOTOS_TOOLS & set(daemon["tools"])
    assert set(daemon["all_recorded"]) >= _PHOTOS_TOOLS
    stdio = _subprocess_registry_snapshot({"HOME": str(tmp_path)})
    assert set(stdio["tools"]) >= _PHOTOS_TOOLS


def test_the_server_import_reads_the_deny_list_once(tmp_path):
    # IN-05: one snapshot per import, so a file change mid-import cannot register part
    # of an adapter. An audit hook counts the opens of the adapters_off file.
    f = tmp_path / ".local/state/macos-apps-mcp/adapters_off"
    f.parent.mkdir(parents=True)
    f.write_text("photos\n")
    code = (
        "import sys, json\n"
        "n = []\n"
        "sys.addaudithook(lambda ev, a: ev == 'open' and str(a[0]).endswith("
        "'adapters_off') and n.append(1))\n"
        "import macos_apps_mcp.server, macos_apps_mcp.registry as reg\n"
        "print(json.dumps({'opens': len(n), 'photos': sorted(k for k, r in "
        "reg.TOOLS.items() if r.adapter == 'photos' and r.registered)}))"
    )
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(tmp_path),
        "MACOS_APPS_MCP_ROLE": "daemon",
    }
    out = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout.strip().splitlines()[-1])
    assert got == {"opens": 1, "photos": []}


def test_adapter_enabled_decides_from_the_snapshot_it_is_given(monkeypatch):
    monkeypatch.setenv("MACOS_APPS_ADAPTERS_OFF", "mail")
    assert tiers.adapter_enabled("mail", off=set()) is True
    assert tiers.adapter_enabled("photos", off={"photos"}) is False
    assert tiers.adapter_enabled("mail", off={deploy.ADAPTERS_ALL_OFF}) is False
    assert tiers.adapter_enabled("mail") is False  # no snapshot: reads as today


def test_adapters_off_wins_over_allow_send_for_mail():
    # T-05-04: allow_send=mail must not re-open Mail's send tools while Mail is OFF.
    got = _subprocess_registry_snapshot(
        {"MACOS_APPS_ALLOW_SEND": "mail", "MACOS_APPS_ADAPTERS_OFF": "mail"}
    )
    assert got["tools"] == got["registered"]
    mail = {n for n, a in got["adapters"].items() if a == "mail"}
    assert mail and not mail & set(got["tools"])


def test_duplicate_registration_raises():
    # "ping" is already registered by the real server import above — registering it
    # again must raise, never silently overwrite (GATE-04 adjacency edge).
    dup = reg.ToolRecord(
        name="ping",
        tier="read",
        adapter=None,
        permission=(),
        audit_verb=None,
        notice=True,
        backup_notice=False,
        removes_content=False,
        snapshot=None,
        open_world=False,
        registered=True,
        fn=lambda: None,
    )
    with pytest.raises(TypeError):
        reg.add(dup)


def test_unprefixed_write_without_verb_raises():
    with pytest.raises(TypeError):
        reg.derive_audit_verb("frobnicate", "destructive", None)


def test_no_record_carries_a_generic_write_verb():
    assert all(v != "write" for v in reg.audit_verbs().values())


def test_gate06_verbs():
    # CONTEXT.md's discretion note: the twelve writes with no create/update/delete/
    # complete prefix each carry an explicit, non-generic verb.
    want = {
        "export_mail": "export",
        "export_photo": "export",
        "save_mail_attachment": "save",
        "mail_reply": "reply",
        "move_mail": "move",
        "trash_mail": "trash",
        "mail_undo": "undo",
        "run_shortcut": "action",
        "safari_open": "open",
        "music_control": "control",
        "play_playlist": "play",
        "set_volume": "set",
        "set_mode": "set",
    }
    for name, verb in want.items():
        assert reg.TOOLS[name].audit_verb == verb, name


def test_every_registered_write_has_its_own_verb():
    for name, r in reg.TOOLS.items():
        if r.is_write and r.registered:
            assert r.audit_verb, name
            assert r.audit_verb != "write", name


def test_audit_op_is_gone():
    assert not hasattr(au, "_audit_op")


def test_tier_reproduces_the_develop_era_additive_and_destructive_sets():
    # Card 2 (GATE-04): test_tool_annotations.py's _ADDITIVE_TOOLS/_DESTRUCTIVE_TOOLS
    # became views over registry.TOOLS in this plan — pin them against the tables as
    # they stood on develop BEFORE that move, so the move changes no fact.
    additive = {n for n, r in reg.TOOLS.items() if r.tier == "additive"}
    destructive = {n for n, r in reg.TOOLS.items() if r.tier in ("destructive", "send")}
    assert additive == _DEVELOP_ADDITIVE
    assert destructive == _DEVELOP_DESTRUCTIVE


def test_permission_reproduces_the_develop_era_hand_map():
    # Same pin for the 67-entry permission map — registry.ToolRecord.permission
    # normalises a single grant to a 1-tuple and "none" (a meta tool) to ().
    want = {
        n: (() if p is None else (p,) if isinstance(p, str) else tuple(p))
        for n, p in _DEVELOP_PERMISSION.items()
    }
    got = {n: r.permission for n, r in reg.TOOLS.items()}
    assert got == want


def test_no_notice_and_backup_notice_reproduce_the_hand_sets():
    # Card 2 Task 2 (GATE-04): the notice exemption and the #163 backup advisory used
    # to be notices.py's own hand-maintained NO_NOTICE_TOOLS/_BACKUP_NOTICE_TOOLS sets.
    # They are registry-derived views now — this pins the same develop-era facts.
    assert reg.no_notice() == {"ping", "now", "doctor", "usage"}
    assert reg.backup_notice_tools() == {"move_mail", "trash_mail", "mail_undo"}


def test_meta_tools_have_no_adapter_permission_or_notice():
    # ping/now/doctor/usage make no native call and return no user-store content — no
    # adapter, no permission, and exempt from the untrusted-data notice. audit DOES
    # carry the notice: its entries embed (truncated) user-store args (#53).
    for name in ("ping", "now", "doctor", "usage"):
        r = reg.TOOLS[name]
        assert r.adapter is None, name
        assert r.permission == (), name
        assert r.notice is False, name
    r = reg.TOOLS["audit"]
    assert r.adapter is None
    assert r.permission == ()
    assert r.notice is True


def test_every_other_tool_names_its_adapter():
    # GATE-04: every tool except the five meta tools declares adapter= at its call
    # site — a new tool that dispatches to an adapter but forgets adapter= fails here.
    meta = {"ping", "now", "doctor", "usage", "audit"}
    for name, r in reg.TOOLS.items():
        if name in meta:
            continue
        assert r.adapter is not None, f"{name}: no adapter= declared"


@pytest.mark.skipif(
    tiers.read_only(),
    reason="create_contact is additive — unregistered under MACOS_APPS_READ_ONLY, "
    "so the live MCP Client cannot call it (GATE-07 is Phase 2's concern, not this "
    "test's; this test is about the verb, not about registration gating)",
)
def test_create_contact_is_logged_with_its_verb(monkeypatch):
    from macos_apps_mcp.contracts import ContactData, Pointer

    class _FakeContacts:
        def create_contact(self, data: ContactData) -> Pointer:
            return Pointer(id="C-9", summary="s", deeplink="d")

    monkeypatch.setattr(srv, "_contacts", _FakeContacts())
    records = []
    monkeypatch.setattr(au, "audit_write", records.append)
    monkeypatch.setattr(au, "usage_log", lambda tool: None)

    async def _run():
        async with Client(srv.mcp) as c:
            return await c.call_tool("create_contact", {"given_name": "Jane"})

    asyncio.run(_run())
    assert len(records) == 1
    assert records[0]["tool"] == "create_contact"
    assert records[0]["op"] == "create"


# --- GATE-05 (D-04): dry-run defaults are correct by construction ---------------------


def _dry_run_offenders(records):
    """The fail-closed rule itself, factored out so both the real-registry test and
    its own proof (fed synthetic records) call the identical check. A tool is an
    offender if its dispatched ``fn`` has no ``dry_run`` parameter at all, or has one
    whose default is not exactly ``True``. Returns the SORTED list of offender names
    — the D-04 test's failure message must name every offender, not only the first."""
    offenders = []
    for name, rec in records:
        param = inspect.signature(rec.fn).parameters.get("dry_run")
        if param is None or param.default is not True:
            offenders.append(name)
    return sorted(offenders)


def test_content_removing_tools_default_to_dry_run():
    # GATE-05 (D-04): every tool in the "removes or replaces content" class defaults
    # dry_run=True. The selection deliberately repeats the delete_* prefix rule
    # ALONGSIDE reading removes_content — so a bug in the registry builder (which is
    # supposed to fold the prefix into removes_content itself) cannot silently drop a
    # delete_* tool from this check.
    selected = [
        (n, r)
        for n, r in reg.TOOLS.items()
        if r.removes_content or n.startswith("delete_")
    ]
    offenders = _dry_run_offenders(selected)
    assert offenders == [], f"tools missing a dry_run=True default: {offenders}"


def test_dry_run_rule_catches_offenders():
    # The rule's own fail-closed proof — fed two synthetic records directly, never by
    # registering a fake tool through the live server.
    def _no_dry_run_param():
        pass

    def _dry_run_defaults_false(dry_run=False):
        pass

    fake_records = [
        ("delete_x", SimpleNamespace(fn=_dry_run_defaults_false)),
        ("delete_y", SimpleNamespace(fn=_no_dry_run_param)),
    ]
    assert _dry_run_offenders(fake_records) == ["delete_x", "delete_y"]


def test_removes_content_class_is_exactly_the_named_tools():
    # D-02/D-03/D-04: exactly the eight tools CONTEXT.md names — no more, no fewer.
    # update_note joins here (D-02): a full-replace write with no recoverable
    # before-state (notes.snapshot is title-only) is exactly the "removes or
    # replaces content" class D-04 exists to catch.
    assert reg.removes_content_tools() == frozenset(
        {
            "delete_event",
            "delete_reminder",
            "delete_draft",
            "delete_note",
            "update_note",
            "move_mail",
            "trash_mail",
            "mail_undo",
        }
    )


def test_unrelated_write_tools_are_not_in_the_removes_content_class():
    # D-03: these keep their current (non-dry-run-defaulting) signatures and must
    # never join the class.
    excluded = reg.removes_content_tools()
    for name in (
        "update_event",
        "update_reminder",
        "complete_reminder",
        "update_mail_status",
        "run_shortcut",
    ):
        assert name not in excluded, name


def test_delete_reminder_registration_record():
    # REM-01 (D-17, D-20): destructive, audit verb "delete", dry_run=True by default,
    # in the removes-content class, with its OWN snapshotter — never the adapter shared
    # by update/complete, whose before-state must stay EventKit-only.
    from macos_apps_mcp.adapters.reminders import ReminderDeleteSnapshotter

    r = reg.TOOLS["delete_reminder"]
    assert r.tier == "destructive" and r.audit_verb == "delete" and r.removes_content
    assert r.permission == ("EventKit", "Full Disk Access")
    assert isinstance(r.snapshot, ReminderDeleteSnapshotter)
    assert inspect.signature(r.fn).parameters["dry_run"].default is True
    assert "delete_reminder" in reg.removes_content_tools()


def test_dry_run_defaults_match_d02():
    # #222 / D-02. Reads registry.TOOLS (every record, registered or not), so it holds
    # under MACOS_APPS_READ_ONLY=1 and with the send tools off.
    got = reg.dry_run_defaults()
    assert {n for n, d in got.items() if d} == {
        "delete_draft",
        "move_mail",
        "trash_mail",
        "mail_undo",
        "send_mail",
        "reply_all",
        "forward_mail",
        "delete_reminder",
        "delete_event",
        "delete_note",
        "update_note",
        "safari_open",
    }
    assert got["update_mail_status"] is False
    assert got["run_shortcut"] is False
    assert set(got) == {n for n, d in got.items() if d} | {
        "update_mail_status",
        "run_shortcut",
    }
