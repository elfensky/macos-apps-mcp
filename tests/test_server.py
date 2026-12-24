"""Server tool tests — tools are thin dispatch; we swap fake adapters at the
boundary (no EventKit)."""

from __future__ import annotations

import asyncio
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError
from fastmcp.tools import ToolResult
from mcp.types import TextContent

import macos_apps_mcp.notices as notices
import macos_apps_mcp.registry as registry
import macos_apps_mcp.server as srv
import macos_apps_mcp.tiers as tiers
from macos_apps_mcp.contracts import (
    CLEAR_RECURRENCE,
    CalendarEventData,
    ContactData,
    Pointer,
    Recurrence,
    ReminderData,
    read_result,
)
from macos_apps_mcp.errors import AppNotRunning, AutomationDenied

# The 8 tests below assert "srv.<tool> raises ToolError" — true only when the write
# tier is registered: a gated-off tool's dispatch function is returned undecorated,
# without _guard (server.py's _tool), so a raw ValueError/NativeError escapes
# instead. Absence of the gated-off tool is proven separately by
# test_gate_on_dispatch.py; skipping here loses nothing.
_write_gate_on_only = pytest.mark.skipif(
    tiers.read_only(),
    reason="valid only when write tools are registered (see server.py's _tool gate)",
)


class _FakeSource:
    def __init__(self):
        self.queries: list[str] = []
        self.enumerated = 0

    def get_pointers(self, query: str) -> list[Pointer]:
        self.queries.append(query)
        return [Pointer(id="P-1", summary="s", deeplink="d")]

    def read(self, query: str) -> dict:
        # reminders(): the EventKit pointers in the {results, coverage?} envelope (#91)
        return read_result(self.get_pointers(query))

    def inbox_search(self, query: str) -> dict:
        # the mail read in its bounded-read envelope (#156), exactly as MailAdapter
        # wraps its own get_pointers
        return read_result(self.get_pointers(query), cap=25)

    def get_lists(self) -> list[Pointer]:
        self.enumerated += 1
        return [Pointer(id="L-1", summary="Home", deeplink="")]

    def get_calendars(self) -> list[Pointer]:
        self.enumerated += 1
        return [Pointer(id="C-1", summary="Work", deeplink="")]

    def get_all(self) -> list[Pointer]:
        self.enumerated += 1
        return [
            Pointer(id="N-1", summary="Milk", deeplink="", folder="iCloud / Groceries")
        ]

    def get_free_busy(self, start, end, calendars=None):
        self.queries.append((start, end, calendars))
        return {
            "busy": [{"start": start, "end": end}],
            "free": [],
        }

    def create(self, data):
        self.queries.append(("create", data.title, data.body, data.folder))
        return Pointer(id="x-coredata://S/ICNote/p9", summary=data.title, deeplink="")

    def update(self, ident, data, *, dry_run=False):
        self.queries.append(("update", ident, data.title, data.body))
        if dry_run:
            return {
                "dry_run": True,
                "would_update": {
                    "id": ident,
                    "current": {"title": "Old", "body_chars": 3},
                    "new": {"title": data.title, "body_chars": len(data.body)},
                },
            }
        return {"id": ident, "summary": data.title, "deeplink": ""}


def test_server_constructs():
    assert srv.mcp is not None


def test_reminders_tool_dispatches(monkeypatch):
    fake = _FakeSource()
    monkeypatch.setattr(srv, "_reminders", fake)
    out = srv.reminders("overdue")
    assert fake.queries == ["overdue"]
    assert out == {"results": [{"id": "P-1", "summary": "s", "deeplink": "d"}]}


def test_events_tool_dispatches(monkeypatch):
    fake = _FakeSource()
    monkeypatch.setattr(srv, "_calendar", fake)
    out = srv.events("week")
    assert fake.queries == ["week"]
    assert out[0]["id"] == "P-1"


def test_free_busy_tool_dispatches(monkeypatch):
    fake = _FakeSource()
    monkeypatch.setattr(srv, "_calendar", fake)
    out = srv.free_busy("2026-07-20T08:00:00", "2026-07-20T17:00:00", ["C-1"])
    assert fake.queries == [("2026-07-20T08:00:00", "2026-07-20T17:00:00", ["C-1"])]
    assert out == {
        "busy": [{"start": "2026-07-20T08:00:00", "end": "2026-07-20T17:00:00"}],
        "free": [],
    }


def test_contacts_tool_dispatches(monkeypatch):
    fake = _FakeSource()
    monkeypatch.setattr(srv, "_contacts", fake)
    out = srv.contacts("jane")
    assert fake.queries == ["jane"]
    assert out == [{"id": "P-1", "summary": "s", "deeplink": "d"}]


def test_mail_tool_dispatches(monkeypatch):
    fake = _FakeSource()
    monkeypatch.setattr(srv, "_mail", fake)
    out = srv.mail("invoice")
    assert fake.queries == ["invoice"]
    # #156: a mail read answers the envelope; one hit is under the cap, so no
    # `truncated` claim either way.
    assert out == {"results": [{"id": "P-1", "summary": "s", "deeplink": "d"}]}


def test_mail_needs_response_dispatches(monkeypatch):
    class _F:
        def get_needs_response(self):
            return read_result(
                [
                    Pointer(
                        id="<m@x>",
                        summary="s",
                        deeplink="message://m",
                        reason="flagged",
                    )
                ],
                cap=25,
            )

    monkeypatch.setattr(srv, "_mail", _F())
    out = srv.mail_needs_response()
    assert out == {
        "results": [
            {
                "id": "<m@x>",
                "summary": "s",
                "deeplink": "message://m",
                "reason": "flagged",
            }
        ]
    }


def test_mail_awaiting_reply_dispatches(monkeypatch):
    seen = {}

    class _F:
        def get_awaiting_reply(self, days=3):
            seen["days"] = days
            return read_result(
                [
                    Pointer(
                        id="<s@x>",
                        summary="s",
                        deeplink="message://s",
                        reason="awaiting-reply",
                    )
                ],
                cap=25,
            )

    monkeypatch.setattr(srv, "_mail", _F())
    out = srv.mail_awaiting_reply(7)
    assert seen["days"] == 7
    assert out["results"][0]["reason"] == "awaiting-reply"


def test_notes_tool_dispatches(monkeypatch):
    fake = _FakeSource()
    monkeypatch.setattr(srv, "_notes", fake)
    out = srv.notes("groceries")
    assert fake.queries == ["groceries"]
    assert out == {"results": [{"id": "P-1", "summary": "s", "deeplink": "d"}]}


def test_notes_all_dispatches(monkeypatch):
    fake = _FakeSource()
    monkeypatch.setattr(srv, "_notes", fake)
    out = srv.notes_all()
    assert fake.enumerated == 1
    assert out == [
        {
            "id": "N-1",
            "summary": "Milk",
            "deeplink": "",
            "folder": "iCloud / Groceries",
        }
    ]


def test_safari_tabs_dispatches(monkeypatch):
    class _FakeSafari:
        def get_tabs(self):
            return [Pointer(id="u", summary="t", deeplink="u")]

    monkeypatch.setattr(srv, "_safari", _FakeSafari())
    assert srv.safari_tabs() == [{"id": "u", "summary": "t", "deeplink": "u"}]


def test_photos_tool_dispatches(monkeypatch):
    fake = _FakeSource()
    monkeypatch.setattr(srv, "_photos", fake)
    out = srv.photos("beach")
    assert fake.queries == ["beach"]
    assert out == {"results": [{"id": "P-1", "summary": "s", "deeplink": "d"}]}


def test_photo_albums_tool_dispatches(monkeypatch):
    class _FakeAlbums:
        def albums(self):
            return read_result(
                [Pointer(id="AL-1", summary="Trips (2 photos)", deeplink="")]
            )

    monkeypatch.setattr(srv, "_photos", _FakeAlbums())
    assert srv.photo_albums() == {
        "results": [{"id": "AL-1", "summary": "Trips (2 photos)", "deeplink": ""}]
    }


def test_the_photos_tools_are_read_tools_naming_full_disk_access():
    for name in ("photos", "photo_albums", "photo_info"):
        rec = registry.TOOLS[name]
        assert rec.tier == "read" and rec.permission == ("Full Disk Access",)
        assert "Full Disk Access" in (rec.fn.__doc__ or "")


def test_messages_chats_dispatches(monkeypatch):
    class _FakeMessages:
        def get_chats(self):
            return [Pointer(id="g", summary="Family", deeplink="")]

    monkeypatch.setattr(srv, "_messages", _FakeMessages())
    assert srv.messages_chats() == [{"id": "g", "summary": "Family", "deeplink": ""}]


def test_shortcuts_tool_dispatches(monkeypatch):
    fake = _FakeSource()
    monkeypatch.setattr(srv, "_shortcuts", fake)
    out = srv.shortcuts("water")
    assert fake.queries == ["water"]
    assert out == [{"id": "P-1", "summary": "s", "deeplink": "d"}]


def test_reminder_lists_tool_dispatches(monkeypatch):
    fake = _FakeSource()
    monkeypatch.setattr(srv, "_reminders", fake)
    out = srv.reminder_lists()
    assert fake.enumerated == 1
    assert out == [{"id": "L-1", "summary": "Home", "deeplink": ""}]


def test_calendars_tool_dispatches(monkeypatch):
    fake = _FakeSource()
    monkeypatch.setattr(srv, "_calendar", fake)
    out = srv.calendars()
    assert fake.enumerated == 1
    assert out == [{"id": "C-1", "summary": "Work", "deeplink": ""}]


class _FakeWriter:
    def __init__(self):
        self.calls: list = []

    def create_reminder(self, data: ReminderData) -> Pointer:
        self.calls.append(("create_reminder", data))
        return Pointer(id="R-9", summary="s", deeplink="d")

    def update_reminder(self, ident: str, data: ReminderData) -> Pointer:
        self.calls.append(("update_reminder", ident, data))
        return Pointer(id=ident, summary="s", deeplink="d")

    def complete_reminder(self, ident: str) -> dict:
        self.calls.append(("complete_reminder", ident))
        return Pointer(id=ident, summary="done", deeplink="d").as_dict()

    def create_event(self, data: CalendarEventData) -> Pointer:
        self.calls.append(("create_event", data))
        return Pointer(id="E-9", summary="s", deeplink="d")

    def update_event(
        self, ident: str, data: CalendarEventData, span: str | None = None
    ) -> Pointer:
        self.calls.append(("update_event", ident, data, span))
        return Pointer(id=ident, summary="s", deeplink="d")

    def delete_event(self, ident: str, span: str | None = None, dry_run: bool = False):
        self.calls.append(("delete_event", ident, span))
        return {"deleted": ident}  # the adapter owns the envelope (C5d)

    def create_contact(self, data: ContactData) -> Pointer:
        self.calls.append(("create_contact", data))
        return Pointer(id="C-9", summary="s", deeplink="d")


def test_create_reminder_builds_typed_payload(monkeypatch):
    fake = _FakeWriter()
    monkeypatch.setattr(srv, "_reminders", fake)
    out = srv.create_reminder(
        "Call dentist", due="2026-06-23T18:00:00", list_name="Home"
    )
    kind, data = fake.calls[0]
    assert kind == "create_reminder"
    assert data == ReminderData(
        title="Call dentist",
        due=datetime(2026, 6, 23, 18, 0),
        list_name="Home",
        notes=None,
    )
    assert out == {"id": "R-9", "summary": "s", "deeplink": "d"}


def test_update_reminder_builds_typed_payload(monkeypatch):
    fake = _FakeWriter()
    monkeypatch.setattr(srv, "_reminders", fake)
    out = srv.update_reminder(
        "R-1", "Call dentist", due="2026-06-23T18:00:00", list_name="Home"
    )
    kind, ident, data = fake.calls[0]
    assert kind == "update_reminder" and ident == "R-1"
    assert data == ReminderData(
        title="Call dentist",
        due=datetime(2026, 6, 23, 18, 0),
        list_name="Home",
        notes=None,
    )
    assert out == {"id": "R-1", "summary": "s", "deeplink": "d"}


def test_complete_reminder_dispatches(monkeypatch):
    fake = _FakeWriter()
    monkeypatch.setattr(srv, "_reminders", fake)
    out = srv.complete_reminder("R-1")
    assert fake.calls[0] == ("complete_reminder", "R-1") and out["id"] == "R-1"


def test_create_event_builds_typed_payload(monkeypatch):
    fake = _FakeWriter()
    monkeypatch.setattr(srv, "_calendar", fake)
    srv.create_event("Standup", start="2026-06-24T09:00:00", end="2026-06-24T09:15:00")
    kind, data = fake.calls[0]
    assert kind == "create_event"
    assert data == CalendarEventData(
        title="Standup",
        start=datetime(2026, 6, 24, 9, 0),
        end=datetime(2026, 6, 24, 9, 15),
    )


def test_update_event_builds_typed_payload(monkeypatch):
    fake = _FakeWriter()
    monkeypatch.setattr(srv, "_calendar", fake)
    out = srv.update_event(
        "E-1", "Standup", start="2026-06-24T09:00:00", end="2026-06-24T09:15:00"
    )
    kind, ident, data, span = fake.calls[0]
    assert kind == "update_event" and ident == "E-1" and span is None
    assert data == CalendarEventData(
        title="Standup",
        start=datetime(2026, 6, 24, 9, 0),
        end=datetime(2026, 6, 24, 9, 15),
    )
    assert out == {"id": "E-1", "summary": "s", "deeplink": "d"}


def test_create_event_alarms_become_a_tuple(monkeypatch):
    fake = _FakeWriter()
    monkeypatch.setattr(srv, "_calendar", fake)
    srv.create_event(
        "Standup",
        start="2026-06-24T09:00:00",
        end="2026-06-24T09:15:00",
        alarms=[15, 60],
    )
    assert fake.calls[0][1].alarms == (15, 60)


def test_create_event_without_alarms_hands_none(monkeypatch):
    fake = _FakeWriter()
    monkeypatch.setattr(srv, "_calendar", fake)
    srv.create_event("Standup", start="2026-06-24T09:00:00", end="2026-06-24T09:15:00")
    assert fake.calls[0][1].alarms is None


def test_update_event_alarms_tri_state(monkeypatch):
    fake = _FakeWriter()
    monkeypatch.setattr(srv, "_calendar", fake)
    when = dict(start="2026-06-24T09:00:00", end="2026-06-24T09:15:00")
    srv.update_event("E-1", "Standup", **when)  # omitted → leave untouched
    srv.update_event("E-1", "Standup", alarms=[], **when)  # [] → clear
    srv.update_event("E-1", "Standup", alarms=[15], **when)
    assert [c[2].alarms for c in fake.calls] == [None, (), (15,)]


def test_delete_event_dispatches(monkeypatch):
    fake = _FakeWriter()
    monkeypatch.setattr(srv, "_calendar", fake)
    out = srv.delete_event("E-1", dry_run=False)  # GATE-05 (D-01): default is now True
    assert fake.calls[0] == ("delete_event", "E-1", None) and out == {"deleted": "E-1"}


def test_delete_event_bare_call_previews(monkeypatch):
    # GATE-05 (D-01): a bare call (no dry_run) now previews — the default flipped.
    calls = []

    class _Cal:
        def delete_event(self, ident, span=None, dry_run=False):
            calls.append((ident, span, dry_run))
            return {"dry_run": True, "would_delete": {}}

    monkeypatch.setattr(srv, "_calendar", _Cal())
    srv.delete_event("E-1")
    assert calls == [("E-1", None, True)]


def test_delete_reminder_dispatches_with_the_dry_run_default(monkeypatch):
    # REM-01 (#92): a bare call previews; the tool is one line to the adapter
    calls = []

    class _Rem:
        def delete_reminder(self, ident, *, dry_run=True, with_subtasks=False):
            calls.append((ident, dry_run, with_subtasks))
            return {"dry_run": True, "would_delete": {}}

    monkeypatch.setattr(srv, "_reminders", _Rem())
    srv.delete_reminder("R-1")
    srv.delete_reminder("R-1", dry_run=False, with_subtasks=True)
    assert calls == [("R-1", True, False), ("R-1", False, True)]


def test_update_event_passes_span(monkeypatch):
    fake = _FakeWriter()
    monkeypatch.setattr(srv, "_calendar", fake)
    srv.update_event(
        "E-1",
        "Standup",
        start="2026-06-24T09:00:00",
        end="2026-06-24T09:15:00",
        span="future-events",
    )
    assert fake.calls[0][0] == "update_event" and fake.calls[0][3] == "future-events"


def test_delete_event_passes_span(monkeypatch):
    fake = _FakeWriter()
    monkeypatch.setattr(srv, "_calendar", fake)
    srv.delete_event("E-1", span="this-event")
    assert fake.calls[0] == ("delete_event", "E-1", "this-event")


def test_create_contact_builds_typed_payload(monkeypatch):
    fake = _FakeWriter()
    monkeypatch.setattr(srv, "_contacts", fake)
    out = srv.create_contact("Jane", family_name="Doe", organization="Acme")
    kind, data = fake.calls[0]
    assert kind == "create_contact"
    assert data == ContactData(
        given_name="Jane", family_name="Doe", organization="Acme"
    )
    assert out == {"id": "C-9", "summary": "s", "deeplink": "d"}


def test_create_reminder_passes_priority_and_start(monkeypatch):
    fake = _FakeWriter()
    monkeypatch.setattr(srv, "_reminders", fake)
    srv.create_reminder("Pay rent", priority=1, start="2026-06-25T09:00:00")
    _, data = fake.calls[0]
    assert data.priority == 1 and data.start == datetime(2026, 6, 25, 9, 0)


@_write_gate_on_only
def test_create_reminder_rejects_out_of_range_priority(monkeypatch):
    monkeypatch.setattr(srv, "_reminders", _FakeWriter())
    with pytest.raises(ToolError, match="priority must be"):
        srv.create_reminder("x", priority=11)


def test_create_event_passes_all_day(monkeypatch):
    fake = _FakeWriter()
    monkeypatch.setattr(srv, "_calendar", fake)
    srv.create_event(
        "Holiday", start="2026-07-01T00:00:00", end="2026-07-02T00:00:00", all_day=True
    )
    _, data = fake.calls[0]
    assert data.all_day is True


def test_create_event_all_day_accepts_date_only(monkeypatch):
    # all_day takes a calendar DATE — date-only parses to naive local midnight.
    fake = _FakeWriter()
    monkeypatch.setattr(srv, "_calendar", fake)
    srv.create_event("Holiday", start="2026-07-01", end="2026-07-02", all_day=True)
    _, data = fake.calls[0]
    assert data.all_day is True
    assert data.start == datetime(2026, 7, 1) and data.end == datetime(2026, 7, 2)


@_write_gate_on_only
def test_create_event_all_day_rejects_utc_offset(monkeypatch):
    # an all-day instant with a UTC offset can land on the wrong calendar day —
    # rejected with the date-only hint, prefixed by the failing param's label.
    monkeypatch.setattr(srv, "_calendar", _FakeWriter())
    with pytest.raises(ToolError, match=r"start: .*date-only"):
        srv.create_event(
            "Holiday",
            start="2026-07-01T00:00:00Z",
            end="2026-07-02T00:00:00Z",
            all_day=True,
        )


@_write_gate_on_only
def test_update_event_all_day_rejects_utc_offset(monkeypatch):
    monkeypatch.setattr(srv, "_calendar", _FakeWriter())
    with pytest.raises(ToolError, match="date-only"):
        srv.update_event(
            "E-1",
            "Holiday",
            start="2026-07-01T00:00:00Z",
            end="2026-07-02T00:00:00Z",
            all_day=True,
        )


def test_create_event_parses_recurrence(monkeypatch):
    fake = _FakeWriter()
    monkeypatch.setattr(srv, "_calendar", fake)
    srv.create_event(
        "Standup",
        start="2026-06-24T09:00:00",
        end="2026-06-24T09:15:00",
        recurrence="FREQ=WEEKLY;INTERVAL=2",
    )
    _, data = fake.calls[0]
    assert data.recurrence == Recurrence(frequency="weekly", interval=2)


def test_create_reminder_parses_recurrence(monkeypatch):
    fake = _FakeWriter()
    monkeypatch.setattr(srv, "_reminders", fake)
    # a recurring reminder needs a due date (EventKit invariant)
    srv.create_reminder(
        "Water plants", due="2026-06-25T09:00:00", recurrence="FREQ=DAILY"
    )
    _, data = fake.calls[0]
    assert data.recurrence == Recurrence(frequency="daily")


@_write_gate_on_only
def test_create_reminder_recurrence_without_due_rejected(monkeypatch):
    monkeypatch.setattr(srv, "_reminders", _FakeWriter())
    with pytest.raises(ToolError, match="needs a due date"):
        srv.create_reminder("Water plants", recurrence="FREQ=DAILY")


@pytest.mark.parametrize("val", ["none", "None", "NONE", " none "])
def test_update_reminder_recurrence_none_is_clear_sentinel(monkeypatch, val):
    # tri-state: the literal 'none' is an explicit stop — the adapter clears the rule
    # instead of refusing the update.
    fake = _FakeWriter()
    monkeypatch.setattr(srv, "_reminders", fake)
    srv.update_reminder("R-1", "Call dentist", recurrence=val)
    _, _, data = fake.calls[0]
    assert data.recurrence is CLEAR_RECURRENCE


def test_update_reminder_recurrence_omitted_is_none(monkeypatch):
    # omitted stays None (unspecified) — the adapter refuses that on a repeating
    # target, so a rename can't silently kill the series.
    fake = _FakeWriter()
    monkeypatch.setattr(srv, "_reminders", fake)
    srv.update_reminder("R-1", "Call dentist")
    _, _, data = fake.calls[0]
    assert data.recurrence is None


def test_update_reminder_recurrence_rrule_parses(monkeypatch):
    fake = _FakeWriter()
    monkeypatch.setattr(srv, "_reminders", fake)
    srv.update_reminder(
        "R-1", "Water plants", due="2026-06-25T09:00:00", recurrence="FREQ=DAILY"
    )
    _, _, data = fake.calls[0]
    assert data.recurrence == Recurrence(frequency="daily")


@_write_gate_on_only
def test_create_event_rejects_bad_rrule(monkeypatch):
    monkeypatch.setattr(srv, "_calendar", _FakeWriter())
    with pytest.raises(ToolError, match="unsupported RRULE"):
        srv.create_event(
            "x",
            start="2026-06-24T09:00:00",
            end="2026-06-24T09:15:00",
            recurrence="FREQ=YEARLY;BYWEEKNO=20",
        )


def test_run_shortcut_dispatches(monkeypatch):
    class _FakeShortcuts:
        def __init__(self):
            self.calls = []

        def run_shortcut(self, name, input_text=None, *, dry_run=False):
            self.calls.append((name, input_text, dry_run))
            return Pointer(id=name, summary=f"ran {name}", deeplink="")

    fake = _FakeShortcuts()
    monkeypatch.setattr(srv, "_shortcuts", fake)
    out = srv.run_shortcut("Driving Mode", input_text="go")
    assert fake.calls == [("Driving Mode", "go", False)]  # dry_run defaults OFF
    assert out == {"id": "Driving Mode", "summary": "ran Driving Mode", "deeplink": ""}


def test_safari_open_dispatches(monkeypatch):
    class _FakeSafari:
        def __init__(self):
            self.calls = []

        def open_url(self, url, *, dry_run):
            self.calls.append((url, dry_run))
            return Pointer(id=url, summary=f"opened {url}", deeplink=url)

    fake = _FakeSafari()
    monkeypatch.setattr(srv, "_safari", fake)
    out = srv.safari_open("example.com")
    assert fake.calls == [("example.com", True)]  # dry_run defaults ON
    assert out == {
        "id": "example.com",
        "summary": "opened example.com",
        "deeplink": "example.com",
    }


@_write_gate_on_only
def test_create_event_rejects_empty_start():
    # Required event dates fail clearly at the tool boundary, not as an obscure
    # worker-thread crash: the label prefixes contracts.parse_datetime's message
    # verbatim (which rightly still offers the date-only form for timed events).
    with pytest.raises(ToolError, match=r"start: expected an ISO-8601 .* or date"):
        srv.create_event("Standup", start="", end="2026-06-24T09:15:00")


@pytest.mark.parametrize("val", ["1", "true", "TRUE", "yes", "Yes"])
def test_read_only_truthy(monkeypatch, val):
    monkeypatch.setenv("MACOS_APPS_READ_ONLY", val)
    assert tiers.read_only() is True


@pytest.mark.parametrize("val", ["", "0", "no", "false", "off"])
def test_read_only_falsy(monkeypatch, val):
    monkeypatch.setenv("MACOS_APPS_READ_ONLY", val)
    assert tiers.read_only() is False


def test_read_only_unset_is_false(monkeypatch):
    monkeypatch.delenv("MACOS_APPS_READ_ONLY", raising=False)
    assert tiers.read_only() is False


@pytest.mark.parametrize(
    "val,want",
    [
        ("", False),
        ("0", False),
        ("off", False),
        ("messages", False),
        ("1", True),
        ("true", True),
        ("yes", True),
        ("all", True),
        ("mail", True),
        ("mail,messages", True),
        ("MAIL", True),
        (" mail , ", True),
        ("mail,,", True),
    ],
)
def test_allow_send_parse(monkeypatch, val, want):
    monkeypatch.delenv("MACOS_APPS_READ_ONLY", raising=False)
    monkeypatch.setenv("MACOS_APPS_ALLOW_SEND", val)
    assert tiers.allow_send("mail") is want


def test_allow_send_unset_is_false(monkeypatch):
    monkeypatch.delenv("MACOS_APPS_READ_ONLY", raising=False)
    monkeypatch.delenv("MACOS_APPS_ALLOW_SEND", raising=False)
    assert tiers.allow_send("mail") is False


def test_read_only_beats_allow_send(monkeypatch):
    # READ_ONLY is the safe-deploy guard — a send tier cannot punch through it.
    monkeypatch.setenv("MACOS_APPS_READ_ONLY", "1")
    monkeypatch.setenv("MACOS_APPS_ALLOW_SEND", "all")
    assert tiers.allow_send("mail") is False


def test_allow_send_is_per_adapter(monkeypatch):
    monkeypatch.delenv("MACOS_APPS_READ_ONLY", raising=False)
    monkeypatch.setenv("MACOS_APPS_ALLOW_SEND", "mail")
    assert tiers.allow_send("mail") is True
    assert tiers.allow_send("messages") is False


def test_send_annotations_are_destructive_and_open_world():
    # Read the real records: a gated-off send tool still has one (registered=False).
    sends = [r for r in registry.TOOLS.values() if r.tier == "send"]
    assert sends, "no send-tier record in registry.TOOLS — the check is vacuous"
    for rec in sends:
        assert rec.annotations == {
            "readOnlyHint": False,
            "destructiveHint": True,
            "openWorldHint": True,
        }, rec.name


# Tools emit Pointer.as_dict() directly — the wire shape lives on the type.


def test_pointer_wire_shape_omits_folder_when_none():
    out = Pointer(id="P-1", summary="s", deeplink="d").as_dict()
    assert out == {"id": "P-1", "summary": "s", "deeplink": "d"}


def test_pointer_wire_shape_includes_folder_when_set():
    out = Pointer(
        id="P-1", summary="s", deeplink="d", folder="iCloud / Notes"
    ).as_dict()
    assert out == {
        "id": "P-1",
        "summary": "s",
        "deeplink": "d",
        "folder": "iCloud / Notes",
    }


def test_pointer_wire_shape_includes_reason_when_set():
    assert Pointer(id="i", summary="s", deeplink="d", reason="flagged").as_dict() == {
        "id": "i",
        "summary": "s",
        "deeplink": "d",
        "reason": "flagged",
    }
    assert "reason" not in Pointer(id="i", summary="s", deeplink="d").as_dict()


def test_note_bodies_dispatches(monkeypatch):
    class _FakeNotes:
        def get_bodies(self, ids):
            self.got = ids
            return [{"id": ids[0], "body": "B"}]

    fake = _FakeNotes()
    monkeypatch.setattr(srv, "_notes", fake)
    out = srv.note_bodies(["N-1"])
    assert fake.got == ["N-1"]
    assert out == [{"id": "N-1", "body": "B"}]


def test_delete_note_dispatches(monkeypatch):
    class _FakeNotes:
        def __init__(self):
            self.calls = []

        def delete(self, ident, expect_title=None, dry_run=False):
            self.calls.append((ident, expect_title))
            return {"deleted": ident}  # the adapter owns the envelope (C5d)

    fake = _FakeNotes()
    monkeypatch.setattr(srv, "_notes", fake)
    # GATE-05 (D-01): dry_run now defaults True — pass False to expect a real delete.
    out = srv.delete_note("N-1", expect_title="Milk", dry_run=False)
    assert fake.calls == [("N-1", "Milk")]
    assert out == {"deleted": "N-1"}


def test_delete_note_bare_call_previews(monkeypatch):
    calls = []

    class _Notes:
        def delete(self, ident, expect_title=None, dry_run=False):
            calls.append((ident, expect_title, dry_run))
            return {"dry_run": True, "would_delete": {}}

    monkeypatch.setattr(srv, "_notes", _Notes())
    srv.delete_note("N-1")
    assert calls == [("N-1", None, True)]


def test_delete_draft_bare_call_previews(monkeypatch):
    calls = []

    class _Mail:
        def delete_draft(self, ident, dry_run=False):
            calls.append((ident, dry_run))
            return {"dry_run": True, "would_delete": {}}

    monkeypatch.setattr(srv, "_mail", _Mail())
    srv.delete_draft("a@b")
    assert calls == [("a@b", True)]


def test_create_note_tool_dispatches(monkeypatch):
    fake = _FakeSource()
    monkeypatch.setattr(srv, "_notes", fake)
    out = srv.create_note("Title", "Body", "Ideas")
    assert fake.queries == [("create", "Title", "Body", "Ideas")]
    assert out == {"id": "x-coredata://S/ICNote/p9", "summary": "Title", "deeplink": ""}


def test_update_note_tool_dispatches(monkeypatch):
    # GATE-05 (D-02): dry_run now defaults True — pass False to expect the real update.
    fake = _FakeSource()
    monkeypatch.setattr(srv, "_notes", fake)
    out = srv.update_note("x-coredata://S/ICNote/p1", "New", "Body", dry_run=False)
    assert fake.queries == [("update", "x-coredata://S/ICNote/p1", "New", "Body")]
    assert out == {"id": "x-coredata://S/ICNote/p1", "summary": "New", "deeplink": ""}


def test_update_note_bare_call_previews(monkeypatch):
    fake = _FakeSource()
    monkeypatch.setattr(srv, "_notes", fake)
    out = srv.update_note("x-coredata://S/ICNote/p1", "New", "Body")
    assert fake.queries == [("update", "x-coredata://S/ICNote/p1", "New", "Body")]
    assert out == {
        "dry_run": True,
        "would_update": {
            "id": "x-coredata://S/ICNote/p1",
            "current": {"title": "Old", "body_chars": 3},
            "new": {"title": "New", "body_chars": 4},
        },
    }


# --- errors-as-results: the dispatch seam converts typed native failures (#47) --------


class _DeniedSource:
    """A read adapter whose native call is TCC-denied — the failure #47 must surface."""

    def get_pointers(self, query: str) -> list[Pointer]:
        raise AutomationDenied("grant Automation access, then restart macos-apps-mcp")

    def inbox_search(self, query: str) -> dict:
        return read_result(self.get_pointers(query), cap=25)


class _EmptySource:
    """A read adapter with a genuine no-match — must stay [], never an error."""

    def get_pointers(self, query: str) -> list[Pointer]:
        return []

    def read(self, query: str) -> dict:
        return read_result([])


def test_read_tool_converts_native_error_to_agent_directive(monkeypatch):
    # A denied read is a loud ToolError carrying the remediation — the model is told to
    # stop and ask the user, not handed a silent [] it would retry against.
    monkeypatch.setattr(srv, "_mail", _DeniedSource())
    with pytest.raises(ToolError, match="Automation access"):
        srv.mail("invoice")


def test_read_tool_empty_result_is_not_an_error(monkeypatch):
    # The whole point of the taxonomy: no-matches ([]) is distinct from failure. An
    # empty search must return [] cleanly, never raise.
    monkeypatch.setattr(srv, "_contacts", _EmptySource())
    assert srv.contacts("nonexistent") == []
    monkeypatch.setattr(srv, "_notes", _EmptySource())
    assert srv.notes("nonexistent") == {"results": []}


@_write_gate_on_only
def test_write_tool_converts_native_error_to_agent_directive(monkeypatch):
    class _DeadWriter:
        def create_reminder(self, data: ReminderData) -> Pointer:
            raise AppNotRunning("open the app, then try again")

    monkeypatch.setattr(srv, "_reminders", _DeadWriter())
    with pytest.raises(ToolError, match="open the app"):
        srv.create_reminder("Call dentist")


def test_now_tool_returns_local_context():
    info = srv.now()
    assert set(info) == {"datetime", "date", "timezone", "utc_offset", "weekday"}


def test_event_date_params_route_through_parser(monkeypatch):
    # #50: an aware ISO start must reach the adapter as naive-local with the instant
    # preserved — proves date params go through contracts.parse_datetime.
    fake = _FakeWriter()
    monkeypatch.setattr(srv, "_calendar", fake)
    srv.create_event(
        "Standup", start="2026-06-24T09:00:00+00:00", end="2026-06-24T10:00:00+00:00"
    )
    _, data = fake.calls[0]
    assert data.start.tzinfo is None  # canonicalized to naive-local
    assert (
        data.start.timestamp()
        == datetime.fromisoformat("2026-06-24T09:00:00+00:00").timestamp()
    )


def test_doctor_tool_dispatches(monkeypatch):
    # Thin dispatch: the tool just forwards `request` to doctor.diagnose and returns it.
    calls = []

    def fake_diagnose(request=False):
        calls.append(request)
        return {"summary": "ok", "surfaces": []}

    monkeypatch.setattr(srv, "diagnose", fake_diagnose)
    out = srv.doctor(request=True)
    assert calls == [True]
    assert out == {"summary": "ok", "surfaces": []}


def test_guard_converts_value_error_to_agent_directive(monkeypatch):
    # Boundary validation (unknown id, bad query) rides the SAME errors-as-results
    # channel as NativeError (#47): the ValueError message reaches the model verbatim
    # as a ToolError, never a raw exception through the protocol.
    class _BadInput:
        def get_pointers(self, query: str) -> list[Pointer]:
            raise ValueError("no reminder with id 'R-404'")

    monkeypatch.setattr(srv, "_contacts", _BadInput())
    with pytest.raises(ToolError, match="no reminder with id 'R-404'"):
        srv.contacts("jane")


@_write_gate_on_only
def test_optional_datetime_parse_error_names_the_field(monkeypatch):
    # An optional datetime param that fails to parse is labeled with the failing
    # field, exactly like the required ones.
    monkeypatch.setattr(srv, "_reminders", _FakeWriter())
    with pytest.raises(ToolError, match=r"due: expected an ISO-8601"):
        srv.create_reminder("Call dentist", due="not-a-date")
    with pytest.raises(ToolError, match=r"start: expected an ISO-8601"):
        srv.create_reminder("Call dentist", start="not-a-date")


# --- untrusted-data notice (#53) -----------------------------------------------------


def test_no_notice_exempts_exactly_the_meta_tools():
    # usage carries only tool-call counts — no user-store content — so it is exempt.
    # audit is deliberately NOT exempt: entries embed (truncated) user-store args.
    assert {"ping", "now", "doctor", "usage"} == registry.no_notice()


def test_hand_maintained_notice_sets_are_gone():
    # GATE-04: the notice exemption and the #163 backup advisory are decided from
    # registry.TOOLS per call now — notices.py no longer carries its own parallel
    # hand-maintained sets that could drift from the registration record.
    assert not hasattr(notices, "NO_NOTICE_TOOLS")
    assert not hasattr(notices, "_BACKUP_NOTICE_TOOLS")


def test_untrusted_notice_covers_every_registered_tool_except_meta():
    # Acceptance: iterate the REAL server's registered tools; the notice rides on every
    # one carrying user-store content, and only the meta tools (ping/now/doctor) are
    # exempt. Driven through the middleware directly (fake call_next) so no tool needs a
    # live native call — the decision is purely name-based, so this covers all of them.
    async def _run():
        async with Client(srv.mcp) as c:
            names = [t.name for t in await c.list_tools()]
        mw = notices.UntrustedDataNotice()
        out = {}
        for name in names:
            ctx = SimpleNamespace(message=SimpleNamespace(name=name))

            async def call_next(_ctx):
                return ToolResult(content=[TextContent(type="text", text="payload")])

            out[name] = (await mw.on_call_tool(ctx, call_next)).content
        return names, out

    names, out = asyncio.run(_run())
    assert names, "no tools registered"
    assert set(names) >= registry.no_notice()  # the exempt tools really exist
    for name in names:
        first = out[name][0].text
        if name in registry.no_notice():
            assert first == "payload", f"{name} must be exempt from the notice"
        else:
            assert first == notices.UNTRUSTED_NOTICE, f"{name} is missing the notice"


def test_unregistered_tool_name_gets_the_notice_fail_safe():
    # GATE-04 (T-1-34): a tool name absent from registry.TOOLS is not a meta tool by
    # construction — the notice rides on it too, so a lookup that can't find a record
    # never silently drops the prompt-injection mitigation.
    mw = notices.UntrustedDataNotice()

    async def call_next(_ctx):
        return ToolResult(content=[TextContent(type="text", text="payload")])

    async def _run():
        ctx = SimpleNamespace(message=SimpleNamespace(name="totally_unregistered_tool"))
        return (await mw.on_call_tool(ctx, call_next)).content

    content = asyncio.run(_run())
    assert content[0].text == notices.UNTRUSTED_NOTICE


def test_backup_advisory_rides_the_three_recoverable_writes(monkeypatch):
    # #163: move_mail/trash_mail/mail_undo carry backup_notice=True on their registry
    # record, so the middleware appends mail_recover.backup_advisory() right after the
    # untrusted-data notice when it returns text.
    from macos_apps_mcp.adapters import mail_recover

    monkeypatch.setattr(mail_recover, "backup_advisory", lambda: "ADVISORY-TEXT")
    mw = notices.UntrustedDataNotice()

    async def call_next(_ctx):
        return ToolResult(content=[TextContent(type="text", text="payload")])

    async def _run(name):
        ctx = SimpleNamespace(message=SimpleNamespace(name=name))
        return (await mw.on_call_tool(ctx, call_next)).content

    for name in ("move_mail", "trash_mail", "mail_undo"):
        content = asyncio.run(_run(name))
        assert content[0].text == notices.UNTRUSTED_NOTICE
        assert content[1].text == "ADVISORY-TEXT", f"{name} missing the advisory"


def test_untrusted_notice_end_to_end_and_leaves_data_intact(monkeypatch):
    # Wired on the real server: a read tool gets the notice as content[0] while its
    # structured data (what a consumer reads) is untouched; a meta tool does not.
    monkeypatch.setattr(srv, "_reminders", _FakeSource())

    async def _run():
        async with Client(srv.mcp) as c:
            return await c.call_tool("reminders", {"due": "today"}), await c.call_tool(
                "now", {}
            )

    reminders_res, now_res = asyncio.run(_run())
    assert reminders_res.content[0].text == notices.UNTRUSTED_NOTICE
    assert reminders_res.data == {
        "results": [{"id": "P-1", "summary": "s", "deeplink": "d"}]
    }
    assert now_res.content[0].text != notices.UNTRUSTED_NOTICE  # meta tool exempt


def test_untrusted_notice_is_one_block_not_per_item(monkeypatch):
    # Acceptance: exactly one line, never repeated per item.
    class _Multi:
        def read(self, query):
            return read_result(
                [Pointer(id=str(i), summary=f"s{i}", deeplink="d") for i in range(4)]
            )

    monkeypatch.setattr(srv, "_reminders", _Multi())

    async def _run():
        async with Client(srv.mcp) as c:
            return await c.call_tool("reminders", {"due": "today"})

    res = asyncio.run(_run())
    notice_blocks = [
        b for b in res.content if getattr(b, "text", None) == notices.UNTRUSTED_NOTICE
    ]
    assert len(notice_blocks) == 1 and res.content[0].text == notices.UNTRUSTED_NOTICE


def test_untrusted_notice_not_added_to_error_results(monkeypatch):
    # An error carries a remediation directive, not user data — it must not be prefixed
    # with the notice. (_guard raises ToolError → call_next raises → prepend skipped.)
    class _Boom:
        def read(self, query):
            raise AutomationDenied("automation off")

    monkeypatch.setattr(srv, "_reminders", _Boom())

    async def _run():
        async with Client(srv.mcp) as c:
            with pytest.raises(ToolError) as exc:
                await c.call_tool("reminders", {"due": "today"})
            return str(exc.value)

    assert notices.UNTRUSTED_NOTICE not in asyncio.run(_run())


def test_reminders_over_the_client_carries_tags_and_parents(monkeypatch, tmp_path):
    # Tracer (#91): sqlite store -> reminders_store -> join by EventKit id ->
    # read_result envelope -> the wire. A tool-level call alone would pass while the
    # FastMCP output schema rejects the list-valued `tags` (RESEARCH Pitfall 4).
    from macos_apps_mcp.adapters import reminders as rem
    from macos_apps_mcp.adapters import reminders_store
    from tests.test_reminders import _fake_reminder
    from tests.test_reminders_store import _make_reminders_store

    path = _make_reminders_store(tmp_path / "Data-live.sqlite")
    monkeypatch.setattr(reminders_store, "store_paths", lambda: [path])
    items = [_fake_reminder(t, i) for t, i in (("a", "R1"), ("b", "R2"), ("c", "R3"))]
    fake_store = SimpleNamespace(
        calendarsForEntityType_=lambda _t: [],
        predicateForIncompleteRemindersWithDueDateStarting_ending_calendars_=(
            lambda *_a: None
        ),
    )
    monkeypatch.setattr(rem, "store", lambda: fake_store)
    monkeypatch.setattr(rem, "run_native", lambda fn: fn())
    monkeypatch.setattr(rem, "_fetch_reminders", lambda _s, _p: items)

    async def _run():
        async with Client(srv.mcp) as c:
            return await c.call_tool("reminders", {"due": "today"})

    data = asyncio.run(_run()).data
    assert set(data) == {"results"}  # no coverage key: the store was readable
    r1, r2, r3 = data["results"]
    assert r1["tags"] == ["Work", "home"] and "parent" not in r1
    assert r2["parent"] == "R1" and "tags" not in r2
    assert "tags" not in r3 and "parent" not in r3


# --- dry_run dispatch (#54) ----------------------------------------------------------


def test_delete_event_dry_run_dispatches_and_passes_envelope_through(monkeypatch):
    # C5d: the adapter builds the deletion envelope (contracts.deletion_result);
    # the tool is a one-line delegation that must not reshape it.
    calls = []
    envelope = {
        "dry_run": True,
        "would_delete": {
            "id": "E-1",
            "summary": "Standup 09:00–09:15",
            "deeplink": "calshow:1",
        },
    }

    class _Cal:
        def delete_event(self, ident, span=None, dry_run=False):
            calls.append((ident, span, dry_run))
            return envelope

    monkeypatch.setattr(srv, "_calendar", _Cal())
    out = srv.delete_event("E-1", dry_run=True)
    assert calls == [("E-1", None, True)]  # dry_run flag reached the adapter
    assert out == envelope


def test_delete_event_explicit_dry_run_false_mutates_and_reports_deleted(monkeypatch):
    # GATE-05 (D-01): the bare call now previews (see test_delete_event_bare_call_
    # previews) — guard the EXPLICIT dry_run=False path, the only one that mutates.
    calls = []

    class _Cal:
        def delete_event(self, ident, span=None, dry_run=False):
            calls.append((ident, span, dry_run))
            return {"deleted": ident}

    monkeypatch.setattr(srv, "_calendar", _Cal())
    assert srv.delete_event("E-1", dry_run=False) == {"deleted": "E-1"}
    assert calls == [("E-1", None, False)]


def test_delete_note_dry_run_dispatches_and_passes_envelope_through(monkeypatch):
    calls = []
    envelope = {
        "dry_run": True,
        "would_delete": {"id": "N-1", "summary": "Groceries", "deeplink": ""},
    }

    class _Notes:
        def delete(self, ident, expect_title=None, dry_run=False):
            calls.append((ident, expect_title, dry_run))
            return envelope

    monkeypatch.setattr(srv, "_notes", _Notes())
    out = srv.delete_note("N-1", dry_run=True)
    assert calls == [("N-1", None, True)]
    assert out == envelope


def test_audit_tool_reads(monkeypatch):
    import macos_apps_mcp.server as srv2

    monkeypatch.setattr(
        srv2, "audit_read", lambda since=None: [{"tool": "create_event"}]
    )
    out = srv2.audit()
    assert out == [{"tool": "create_event"}]


def test_audit_tool_passes_since(monkeypatch):
    import macos_apps_mcp.server as srv2

    seen = {}
    monkeypatch.setattr(
        srv2, "audit_read", lambda since=None: seen.setdefault("since", since) or []
    )
    srv2.audit("2026-07-21T00:00:00")
    assert seen["since"] == "2026-07-21T00:00:00"


def test_ping_returns_the_server_identity():
    # #110: through the mac-mcp → macos-apps-mcp rename only a grep gate kept this
    # string consistent — pin the identity so a stray edit can't pass CI silently.
    assert srv.ping() == "macos-apps-mcp ok"


def test_the_tag_and_subtask_write_gap_is_named_where_the_model_reads_it():
    # D-16: no public API writes a tag or nests a reminder, so the three reminder
    # docstrings say so and the model does not try.
    for fn in (srv.reminders, srv.create_reminder, srv.update_reminder):
        assert "no public API" in fn.__doc__, fn.__name__
    assert "Full Disk Access" in srv.reminders.__doc__
