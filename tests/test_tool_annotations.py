"""#57: every registered tool is annotated (readOnlyHint/destructiveHint) from the
read/write seam, and its docstring states read-only-vs-side-effect + which macOS
permission it needs. The permission map is checked against the live tool list, so adding
a tool without classifying it fails here.
"""

from __future__ import annotations

import ast
import asyncio
import inspect

from fastmcp import Client

import macos_apps_mcp.registry as registry
import macos_apps_mcp.server as srv
import macos_apps_mcp.tiers as tiers

# Card 2 (GATE-04): these three used to be hand-maintained tables. They are now VIEWS
# over registry.TOOLS — the record set by server.py's _tool(...) decorator at
# registration — so a new tool cannot silently skip classification by being forgotten
# in a second, parallel edit. tests/test_registry.py pins the develop-era literals
# (frozen there BEFORE this refactor) against these views, so the move changes no fact.
_ADDITIVE_TOOLS = frozenset(
    n for n, r in registry.TOOLS.items() if r.tier == "additive"
)
# Writes that modify/overwrite/delete existing state, or run arbitrary automation —
# the destructive tier plus outbound sends (both destructiveHint=True, #57).
_DESTRUCTIVE_TOOLS = frozenset(
    n for n, r in registry.TOOLS.items() if r.tier in ("destructive", "send")
)
# The full write half of the read/write seam. Everything else is read-only.
_WRITE_TOOLS = _ADDITIVE_TOOLS | _DESTRUCTIVE_TOOLS

# The permission keyword(s) each tool's docstring must name — () for a meta tool (no
# keyword). A view over the record's own `permission` field.
_PERMISSION = {n: r.permission for n, r in registry.TOOLS.items()}


def _tools():
    async def _run():
        async with Client(srv.mcp) as c:
            return await c.list_tools()

    return asyncio.run(_run())


def test_every_tool_is_annotated_from_the_read_write_seam():
    for t in _tools():
        a = t.annotations
        assert a is not None, f"{t.name} has no annotations"
        assert isinstance(a.read_only_hint, bool), f"{t.name} readOnlyHint not set"
        expected_readonly = t.name not in _WRITE_TOOLS
        assert a.read_only_hint is expected_readonly, (
            f"{t.name} readOnlyHint={a.read_only_hint}, expected {expected_readonly}"
        )
        # reads + additive writes (create/open) are non-destructive; only
        # modify/overwrite/delete/run-automation tools are destructive (#57).
        want_destructive = t.name in _DESTRUCTIVE_TOOLS
        assert a.destructive_hint is want_destructive, (
            f"{t.name} destructiveHint={a.destructive_hint}, want {want_destructive}"
        )


def test_run_shortcut_carries_open_world_hint():
    # C6c: a shortcut can reach off-machine (post to a webhook), so run_shortcut
    # carries openWorldHint — but it stays in the destructive write tier, NOT the send
    # tier: most shortcuts are local ("unknown world" is the honest label), and the
    # send tier would silently unregister the tool for every existing user.
    # Read the record directly (every record, registered or not, GATE-07/D-01) —
    # run_shortcut is gated off under MACOS_APPS_READ_ONLY=1, so the live FastMCP
    # tool list never contains it in that mode.
    assert registry.TOOLS["run_shortcut"].annotations["openWorldHint"] is True


def test_safari_open_is_an_outbound_tool():
    # A URL carries data off this machine, so safari_open is in the send tier: absent
    # unless MACOS_APPS_ALLOW_SEND names `safari`, openWorldHint set, dry_run on by
    # default. Read the record directly (every record, registered or not, GATE-07/D-01).
    record = registry.TOOLS["safari_open"]
    assert record.tier == "send" and record.adapter == "safari"
    assert record.annotations["openWorldHint"] is True
    assert inspect.signature(record.fn).parameters["dry_run"].default is True
    assert ("safari_open" in {t.name for t in _tools()}) is tiers.allow_send("safari")


def test_safari_open_dry_run_makes_no_native_call():
    # tests/conftest.py refuses the real osascript seam, so a native call fails here.
    out = srv.safari_open("example.com")
    assert out["summary"] == "would open https://example.com"


def test_permission_map_matches_registered_tools():
    # a new tool that isn't classified here (read/write + permission) fails loudly.
    # Robust to MACOS_APPS_READ_ONLY=1 (writes unregistered): only unclassified tools
    # or a missing READ tool are failures.
    live = {t.name for t in _tools()}
    unclassified = live - set(_PERMISSION)
    assert not unclassified, (
        f"tools with no read/write + permission class: {unclassified}"
    )
    missing = set(_PERMISSION) - live
    assert missing <= _WRITE_TOOLS, f"read tool(s) missing from registration: {missing}"


def test_every_tool_docstring_states_permission_and_is_nontrivial():
    for t in _tools():
        doc = t.description or ""
        assert len(doc) > 20, f"{t.name} docstring is too thin"
        # A record's permission is a tuple — several entries mean the tool needs
        # SEVERAL grants (e.g. sqlite counts under Full Disk Access plus an osascript
        # label lookup under Automation), so the docstring has to name every one of
        # them, not just the cheapest. () = meta tool, nothing to assert.
        for kw in _PERMISSION[t.name]:
            assert kw.lower() in doc.lower(), (
                f"{t.name} docstring must name its permission ({kw!r})"
            )


def test_every_write_tool_is_audit_classified():
    # Read registry.TOOLS directly (every record, registered or not, GATE-07/D-01) —
    # registry.write_tools()/snapshot_sources() filter to r.registered, which is
    # empty under MACOS_APPS_READ_ONLY=1. registry.TOOLS keeps send_mail/reply_all/
    # forward_mail in every mode, so they are envelope_only unconditionally rather
    # than gated on tiers.allow_send("mail").

    # writes with no id-addressed before-state: creates + non-id actions
    envelope_only = {
        "create_reminder",
        "create_reminder_list",
        "create_event",
        "create_note",
        "create_contact",
        "create_draft",
        "mail_reply",
        "create_mailbox",
        "save_mail_attachment",
        "export_mail",
        "export_photo",
        "move_mail",
        "trash_mail",
        "mail_undo",
        "update_mail_status",
        "safari_open",
        "run_shortcut",
        "music_control",
        "play_playlist",
        "set_volume",
        "set_mode",
        "send_mail",
        "reply_all",
        "forward_mail",
    }
    all_writes = {n for n, r in registry.TOOLS.items() if r.is_write}
    all_snapshot_sources = {
        n for n, r in registry.TOOLS.items() if r.snapshot is not None
    }
    assert all_snapshot_sources | envelope_only == all_writes


# #159: a destructive MAIL write either rides the recoverable plane (backup → log →
# act, with an undo) or is one of these documented exemptions. Each exemption is a
# reason, not an oversight:
#   delete_draft        an unsent draft has no server copy and no bytes worth
#                       preserving; it is a single-target write with its own preview.
#   update_mail_status  flips two booleans and an integer. Re-issuing it with the
#                       opposite value IS the undo, so a backup directory per flag flip
#                       would be ceremony, not safety.
#   send/reply_all/forward  past the `send` verb there is no rollback at all
#                       (device-verified #135) — which is why they are the OUTBOUND
#                       tier, gated separately, rather than recoverable writes.
_PLANE_EXEMPT = frozenset(
    {"delete_draft", "update_mail_status", "send_mail", "reply_all", "forward_mail"}
)
_RECOVERABLE_MAIL_TOOLS = frozenset({"move_mail", "trash_mail", "mail_undo"})


def _mail_tools() -> set[str]:
    """Tool names in server.py that dispatch to the mail adapter — DERIVED from the
    dispatch bodies, never hand-listed, so a new mail tool cannot skip the check below
    by being forgotten in a set."""
    tree = ast.parse(inspect.getsource(srv))
    observed = {
        node.name
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and "_mail." in ast.unparse(node)
    }
    # Card 2: the record DECLARES adapter="mail" at each call site; this AST pass is
    # the independent oracle that catches a declaration that lies (or a mail dispatch
    # declared under a different adapter name).
    assert observed == registry.by_adapter("mail"), observed ^ registry.by_adapter(
        "mail"
    )
    return observed


def test_every_destructive_mail_write_is_recoverable_or_documented_as_exempt():
    # The registration-guard pattern (#159, mirroring _send_tool): a new destructive
    # mail write fails HERE unless it is declared to ride the plane or exempted with a
    # reason — rather than silently shipping a mail write with no backup and no undo.
    destructive_mail = _mail_tools() & _DESTRUCTIVE_TOOLS
    assert destructive_mail == _RECOVERABLE_MAIL_TOOLS | _PLANE_EXEMPT, (
        "destructive mail tools not classified against the recoverable plane: "
        f"{destructive_mail ^ (_RECOVERABLE_MAIL_TOOLS | _PLANE_EXEMPT)}"
    )
    assert not (_RECOVERABLE_MAIL_TOOLS & _PLANE_EXEMPT)


def test_send_tools_registered_only_when_gate_is_on():
    # "Never sends" is the default: with MACOS_APPS_ALLOW_SEND unset, the outbound
    # tools are not registered at all — absent, not erroring. Consistent with
    # test_every_write_tool_is_audit_classified's convention (F6 review): rather than
    # skipping this test under the gate into uselessness, assert the tools ARE
    # registered when the operator opted in — this is exactly the scenario
    # `MACOS_APPS_ALLOW_SEND=mail uv run pytest` must exercise and pass.
    live = {t.name for t in _tools()}
    send_tools = {"send_mail", "reply_all", "forward_mail"}
    if tiers.allow_send("mail"):
        assert send_tools <= live
    else:
        assert not (send_tools & live)
