"""Unit tests for the notes adapter — pure parsing (no osascript)."""

from __future__ import annotations

import pytest

from macos_apps_mcp import runtime
from macos_apps_mcp.adapters.notes import (
    MAX_BODIES,
    MAX_NOTES,
    NotesAdapter,
    _compose_html,
    _parse_all,
    _parse_bodies,
)
from macos_apps_mcp.text import RS, US


def test_parse_all_id_folder_title():
    raw = (
        f"x-coredata://S/ICNote/p1{US}iCloud / Groceries{US}Milk{RS}"
        f"x-coredata://S/ICNote/p2{US}On My Mac / Ideas{US}Rocket{RS}"
    )
    ptrs = _parse_all(raw)
    assert len(ptrs) == 2
    assert ptrs[0].id == "x-coredata://S/ICNote/p1"
    assert ptrs[0].folder == "iCloud / Groceries"
    assert ptrs[0].summary == "Milk"
    assert ptrs[0].deeplink == ""
    assert ptrs[1].folder == "On My Mac / Ideas"


def test_parse_all_untitled():
    ptrs = _parse_all(f"x-coredata://S/ICNote/p3{US}iCloud / Notes{US}{RS}")
    assert ptrs[0].summary == "(untitled note)"
    assert ptrs[0].folder == "iCloud / Notes"


def test_parse_all_survives_newline_in_title():
    # US/RS framing (C4-B): a newline in a note title no longer splits the record.
    ptrs = _parse_all(f"x-coredata://S/ICNote/p1{US}iCloud / Notes{US}A\nB{RS}")
    assert len(ptrs) == 1 and ptrs[0].summary == "A B"


def test_parse_all_skips_blank():
    assert _parse_all("\n   \n") == []


def test_parse_bodies_basic():
    raw = "id1\x1fHello\x1eid2\x1fWorld\x1e"
    assert _parse_bodies(raw) == [
        {"id": "id1", "body": "Hello"},
        {"id": "id2", "body": "World"},
    ]


def test_parse_bodies_preserves_newlines_and_tabs():
    raw = "id1\x1fline one\nline two\tindented\x1e"
    out = _parse_bodies(raw)
    assert out == [{"id": "id1", "body": "line one\nline two\tindented"}]


def test_parse_bodies_keeps_empty_body():
    assert _parse_bodies("id1\x1f\x1e") == [{"id": "id1", "body": ""}]


def test_parse_bodies_skips_trailing_and_malformed():
    # trailing "" after final RS, and a record with no US separator, are skipped
    assert _parse_bodies("id1\x1fHi\x1emalformed\x1e") == [{"id": "id1", "body": "Hi"}]


def test_get_bodies_rejects_empty():
    with pytest.raises(ValueError, match="at least one note id"):
        NotesAdapter().get_bodies([])


def test_get_bodies_rejects_oversize():
    with pytest.raises(ValueError, match="at most 50"):
        NotesAdapter().get_bodies([f"id{i}" for i in range(MAX_BODIES + 1)])


def test_delete_rejects_empty():
    with pytest.raises(ValueError, match="needs a note id"):
        NotesAdapter().delete("")


def test_delete_rejects_whitespace():
    with pytest.raises(ValueError, match="needs a note id"):
        NotesAdapter().delete("   ")


def test_delete_passes_id_and_title(monkeypatch):
    calls = []
    monkeypatch.setattr(
        runtime,
        "run_osascript",
        lambda script, *args: calls.append(args) or "",
    )
    NotesAdapter().delete("N-1", expect_title="Milk")
    assert calls == [("N-1", "Milk")]


def test_delete_without_title_passes_only_id(monkeypatch):
    calls = []
    monkeypatch.setattr(
        runtime,
        "run_osascript",
        lambda script, *args: calls.append(args) or "",
    )
    out = NotesAdapter().delete("N-1")
    assert calls == [("N-1",)]
    assert out == {"deleted": "N-1"}  # C5d: the ONE deletion envelope


def test_get_bodies_sanitizes_and_preserves_structure(notestore, monkeypatch):
    # #52: a hydrated body is control-stripped but keeps its line/tab structure (it is
    # legitimately multi-line — unlike a one-line summary, it must not be flattened).
    # ``notestore``: the fixture store does not know the id, so AppleScript fills it.
    raw = "N-1\x1fLine1\nLine2\x00\tend\x1e"
    monkeypatch.setattr(runtime, "run_osascript", lambda *a: raw)
    out = NotesAdapter().get_bodies(["N-1"])
    assert out == [{"id": "N-1", "body": "Line1\nLine2\tend"}]


def test_get_bodies_huge_body_downgrades_without_failing_batch(notestore, monkeypatch):
    # a single pathological body (a pasted dump) must not fail the whole batch: it
    # downgrades to a per-item notice while the sibling note hydrates normally.
    # ``notestore``: the fixture store knows neither id, so AppleScript fills both.
    from macos_apps_mcp.text import BODY_HARD_MAX

    huge = "z" * (BODY_HARD_MAX + 1)
    raw = f"N-1\x1f{huge}\x1eN-2\x1fok body\x1e"
    monkeypatch.setattr(runtime, "run_osascript", lambda *a: raw)
    out = NotesAdapter().get_bodies(["N-1", "N-2"])
    assert out[0]["id"] == "N-1" and out[0]["body"].startswith("[not hydrated:")
    assert out[1] == {"id": "N-2", "body": "ok body"}


# --- dry_run delete (#54) ------------------------------------------------------------


def test_delete_dry_run_reads_title_and_deletes_nothing(monkeypatch):
    from macos_apps_mcp.adapters.notes import _DELETE, _PREVIEW_DELETE

    calls = []

    def fake(script, *args):
        calls.append((script, args))
        return "Groceries"  # the preview script returns the live title

    monkeypatch.setattr(runtime, "run_osascript", fake)
    out = NotesAdapter().delete("N-1", dry_run=True)
    # C5d: the adapter owns the deletion envelope — tools pass it through
    assert out["dry_run"] is True
    assert out["would_delete"] == {"id": "N-1", "summary": "Groceries", "deeplink": ""}
    assert calls == [(_PREVIEW_DELETE, ("N-1",))]  # only id passed, no expect_title
    assert all(s != _DELETE for s, _ in calls)  # ACCEPTANCE: nothing was deleted


def test_delete_dry_run_delegates_expect_title_guard_to_applescript(monkeypatch):
    # #54 review: the expect_title guard MUST run in AppleScript (same `is not` compare
    # as _DELETE — case-insensitive, whitespace-significant), NOT a Python `!=`, or the
    # preview can report the OPPOSITE of the real delete. Assert expect_title is
    # forwarded to the preview script as argv so the guard is delegated, not re-done.
    from macos_apps_mcp.adapters.notes import _DELETE, _PREVIEW_DELETE

    calls = []
    monkeypatch.setattr(
        runtime,
        "run_osascript",
        lambda script, *a: calls.append((script, a)) or "Groceries",
    )
    NotesAdapter().delete("N-1", expect_title="groceries", dry_run=True)
    assert calls == [
        (_PREVIEW_DELETE, ("N-1", "groceries"))
    ]  # guard delegated verbatim
    assert all(s != _DELETE for s, _ in calls)  # nothing deleted


def test_delete_dry_run_title_mismatch_surfaces_native_error(monkeypatch):
    # the AppleScript guard raises on mismatch (via run_osascript → NativeError), just
    # as the real delete does — the preview must not swallow it into a "would delete".
    from macos_apps_mcp.adapters.notes import _DELETE
    from macos_apps_mcp.errors import NativeError

    scripts = []

    def fake(script, *args):
        scripts.append(script)
        raise NativeError("osascript failed: note title does not match expect_title")

    monkeypatch.setattr(runtime, "run_osascript", fake)
    with pytest.raises(NativeError, match="does not match expect_title"):
        NotesAdapter().delete("N-1", expect_title="Wrong", dry_run=True)
    assert _DELETE not in scripts  # a mismatch previews nothing and deletes nothing


# --- sqlite read plane (#60) — synthetic NoteStore fixtures --------------------------

import gzip  # noqa: E402
import os  # noqa: E402
import sqlite3  # noqa: E402
import unicodedata  # noqa: E402

from macos_apps_mcp.adapters import notes as notes_mod  # noqa: E402
from macos_apps_mcp.adapters.notes import (  # noqa: E402
    _decode_note_data,
    _note_pointer,
    _pk_from_id,
)

_NS_COLS = (
    "Z_PK INTEGER PRIMARY KEY, ZTITLE1 TEXT, ZSNIPPET TEXT, ZFOLDER INTEGER, "
    "ZNOTEDATA INTEGER, ZMARKEDFORDELETION INTEGER, ZISPINNED INTEGER, "
    "ZISPASSWORDPROTECTED INTEGER, ZTITLE2 TEXT, ZOWNER INTEGER, ZNAME TEXT, "
    "ZFOLDERTYPE INTEGER"
)


# --- protobuf wire-format builders (craft the real ZDATA byte layout, not our output)
def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | 0x80 if n else b)
        if not n:
            return bytes(out)


def _len_field(field: int, payload: bytes) -> bytes:
    return bytes([(field << 3) | 2]) + _varint(len(payload)) + payload


def _varint_field(field: int, value: int) -> bytes:
    return bytes([(field << 3) | 0]) + _varint(value)


def _note_proto(text: bytes) -> bytes:
    """gzip(NoteStoreProto): document(2){ version(2 varint), note(3){ note_text(2 str),
    attribute_run(5) } } — with non-target fields the decoder must skip to reach it."""
    note = _varint_field(1, 0) + _len_field(2, text) + _len_field(5, b"\x08\x01")
    document = _varint_field(2, 1) + _len_field(3, note)  # version before note
    return gzip.compress(_len_field(2, document))


def _make_notestore(path, *, uuid="STORE-UUID", bodies=None, extra_notes=()):
    """A synthetic NoteStore: one account, folders (incl. trash), a few notes, and their
    ZICNOTEDATA body blobs. `bodies` maps a note's ZNOTEDATA fk → plain text (gzipped
    protobuf); default gives p3/p4 bodies. `extra_notes` is [(pk, title, snippet)] live
    notes in the Groceries folder (for fold/search cases). Only the columns the reader
    queries."""
    if bodies is None:
        bodies = {99: "Milk, eggs, bread — the full note body", 98: "Secret full body"}
    conn = sqlite3.connect(path)
    conn.execute(f"CREATE TABLE ZICCLOUDSYNCINGOBJECT ({_NS_COLS})")
    conn.execute("CREATE TABLE Z_METADATA (Z_UUID TEXT)")
    conn.execute("CREATE TABLE ZICNOTEDATA (Z_PK INTEGER PRIMARY KEY, ZDATA BLOB)")
    conn.execute("INSERT INTO Z_METADATA (Z_UUID) VALUES (?)", (uuid,))
    conn.executemany(
        "INSERT INTO ZICNOTEDATA (Z_PK, ZDATA) VALUES (?, ?)",
        [(pk, _note_proto(text.encode())) for pk, text in bodies.items()],
    )
    # cols: Z_PK, ZTITLE1, ZSNIPPET, ZFOLDER, ZNOTEDATA, ZMARKEDFORDELETION, ZISPINNED,
    #       ZISPASSWORDPROTECTED, ZTITLE2, ZOWNER, ZNAME
    rows = [
        (1, None, None, None, None, None, None, None, None, None, "iCloud"),  # account
        (2, None, None, None, None, None, None, None, "Groceries", 1, None),  # folder
        (
            6,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            "Recently Deleted",
            1,
            None,
        ),  # trash
        (
            3,
            "Milk",
            "Milk, eggs, bread",
            2,
            99,
            0,
            1,
            0,
            None,
            None,
            None,
        ),  # pinned note
        (4, "Secret", "", 2, 98, 0, 0, 1, None, None, None),  # locked, empty snippet
        (5, "Gone", "deleted", 2, 97, 1, 0, 0, None, None, None),  # tombstoned (purged)
        # a note MOVED to Recently Deleted stays live (ZMARKEDFORDELETION=0) — excluded
        # by folder, exactly as the AppleScript reader excludes it (#60 review).
        (7, "Trashed", "in the bin", 6, 96, 0, 0, 0, None, None, None),
        # orphaned/deleted remnant: has body data (ZNOTEDATA) but NO folder (ZFOLDER
        # NULL) and is not tombstoned — AppleScript never shows it; the sqlite path must
        # exclude it too (the real store leaked 25 of these once FDA was on).
        (8, None, None, None, 95, 0, 0, 0, None, None, None),
    ]
    # live notes in the Groceries folder (pk 2). ZNOTEDATA must be non-null (the
    # note-row discriminator the query filters on) — reuse pk; no body needed here.
    rows += [
        (pk, title, snippet, 2, pk, 0, 0, 0, None, None, None)
        for pk, title, snippet in extra_notes
    ]
    conn.executemany(
        f"INSERT INTO ZICCLOUDSYNCINGOBJECT VALUES ({','.join('?' * 12)})",
        [(*row, 1 if row[0] == 6 else None) for row in rows],
    )
    conn.commit()
    conn.close()
    return path


@pytest.fixture
def notestore(tmp_path, monkeypatch):
    path = _make_notestore(tmp_path / "NoteStore.sqlite")
    monkeypatch.setattr(notes_mod, "NOTESTORE", path)
    return path


def test_sqlite_all_excludes_folderless_orphan(notestore):
    # #60 retest: a folder-less remnant (ZFOLDER NULL, not tombstoned) must NOT appear —
    # AppleScript never enumerates it, so the sqlite path must exclude it too.
    assert all("/p8" not in p.id for p in NotesAdapter().get_all())


def test_sqlite_all_maps_snippet_id_folder_and_flags(notestore):
    ptrs = NotesAdapter().get_all()
    assert [
        p.id for p in ptrs
    ] == [  # newest (Z_PK DESC) first; folder/account/tombstone/orphan out
        "x-coredata://STORE-UUID/ICNote/p4",
        "x-coredata://STORE-UUID/ICNote/p3",
    ]
    by_id = {p.id: p for p in ptrs}
    milk = by_id["x-coredata://STORE-UUID/ICNote/p3"]
    assert milk.summary == "📌 Milk, eggs, bread"  # pinned prefix + ZSNIPPET
    assert milk.folder == "iCloud / Groceries"
    secret = by_id["x-coredata://STORE-UUID/ICNote/p4"]
    assert secret.summary == "🔒 Secret"  # locked; empty snippet falls back to title


def test_sqlite_all_excludes_tombstoned(notestore):
    assert all("/p5" not in p.id for p in NotesAdapter().get_all())


def test_sqlite_all_excludes_recently_deleted(notestore):
    # a note moved to Recently Deleted stays live (ZMARKEDFORDELETION=0) but sits in the
    # trash folder — it must NOT appear, matching the AppleScript reader (#60 review).
    # The tombstone filter alone would leak it (ZMARKEDFORDELETION is the purge flag).
    ids = {p.id for p in NotesAdapter().get_all()}
    assert "x-coredata://STORE-UUID/ICNote/p7" not in ids
    assert ids == {  # only the two live, non-trashed notes
        "x-coredata://STORE-UUID/ICNote/p3",
        "x-coredata://STORE-UUID/ICNote/p4",
    }


@pytest.mark.parametrize(
    "name",
    [
        "Recent verwijderd",
        "Zuletzt gelöscht",
        "Suppressions récentes",
        "Недавно удаленные",
        "Unknown translation",
    ],
)
def test_sqlite_trash_type_excludes_notes_in_any_language(notestore, name):
    with sqlite3.connect(notestore) as conn:
        conn.execute(
            "UPDATE ZICCLOUDSYNCINGOBJECT SET ZTITLE2 = ? WHERE Z_PK = 6", (name,)
        )
        conn.execute(
            "INSERT INTO ZICNOTEDATA VALUES(96, ?)",
            (_note_proto(b"trashedbodyneedle"),),
        )
    assert {p.id.rsplit("/", 1)[-1] for p in NotesAdapter().get_all()} == {"p3", "p4"}
    # Search shares the same filter, including body-only search.
    assert NotesAdapter().get_pointers("Trashed") == []
    assert NotesAdapter().get_pointers("trashedbodyneedle") == []


@pytest.mark.parametrize("folder_type", [None, 0, 2])
def test_sqlite_keeps_nontrash_types_even_with_a_trash_name(notestore, folder_type):
    with sqlite3.connect(notestore) as conn:
        conn.execute(
            "UPDATE ZICCLOUDSYNCINGOBJECT SET ZFOLDERTYPE = ? WHERE Z_PK = 6",
            (folder_type,),
        )
    assert "x-coredata://STORE-UUID/ICNote/p7" in {
        p.id for p in NotesAdapter().get_all()
    }
    assert NotesAdapter().get_pointers("Trashed")[0].id.endswith("/p7")


@pytest.mark.parametrize("search", [False, True])
def test_missing_folder_type_falls_back_with_translated_names(
    notestore, monkeypatch, search
):
    with sqlite3.connect(notestore) as conn:
        conn.execute("ALTER TABLE ZICCLOUDSYNCINGOBJECT DROP COLUMN ZFOLDERTYPE")
    calls = []

    def fallback(script, *names):
        calls.append(script)
        assert names == notes_mod.RECENTLY_DELETED_NAMES
        # Synthetic native boundary: a missing translated argument leaks the
        # corresponding folder. This tests argv wiring, not Apple's execution.
        folders = (
            "Notes",
            "Recent verwijderd",
            "Zuletzt gelöscht",
            "Suppressions récentes",
            "Недавно удаленные",
            "المحذوفة مؤخرًا",
        )
        return RS.join(
            f"id-{i}{US}iCloud / {folder}{US}Fixture"
            for i, folder in enumerate(folders)
            if folder not in names
        )

    monkeypatch.setattr(runtime, "run_osascript", fallback)
    result = (
        NotesAdapter().get_pointers("Fixture") if search else NotesAdapter().get_all()
    )
    assert [p.id for p in result] == ["id-0"]
    assert calls == [notes_mod._LIST_ALL]
    assert "set trashNames to argv" in calls[0]
    assert "if name of f is not in trashNames then" in calls[0]


def test_get_all_caps_at_max_notes(tmp_path, monkeypatch):
    # notes_all is a listing tool, not an export — without a cap the whole note
    # library lands in the model's context (get_pointers already caps; this must too).
    extra = [(pk, f"N{pk}", f"note {pk}") for pk in range(100, 100 + MAX_NOTES + 10)]
    path = _make_notestore(tmp_path / "NoteStore.sqlite", extra_notes=extra)
    monkeypatch.setattr(notes_mod, "NOTESTORE", path)
    assert len(NotesAdapter().get_all()) == MAX_NOTES


def test_get_all_fallback_caps_at_max_notes(tmp_path, monkeypatch):
    # same cap on the AppleScript fallback — degrading must not also unbound the read.
    bad = tmp_path / "NoteStore.sqlite"
    conn = sqlite3.connect(bad)
    conn.execute("CREATE TABLE ZICCLOUDSYNCINGOBJECT (Z_PK INTEGER)")  # drift
    conn.execute("CREATE TABLE Z_METADATA (Z_UUID TEXT)")
    conn.commit()
    conn.close()
    monkeypatch.setattr(notes_mod, "NOTESTORE", bad)
    canned = "".join(
        f"x-coredata://S/ICNote/p{i}{US}iCloud / Notes{US}N{i}{RS}"
        for i in range(MAX_NOTES + 10)
    )
    monkeypatch.setattr(runtime, "run_osascript", lambda *a: canned)
    assert len(NotesAdapter().get_all()) == MAX_NOTES


def test_note_pointer_folder_null_branches():
    # folder label degrades gracefully: no account → folder name only; no folder → None.
    row = (9, "T", "snip", 0, 0, "Work", None)  # folder present, account NULL
    assert _note_pointer(row, "U").folder == "Work"
    row = (9, "T", "snip", 0, 0, None, None)  # neither folder nor account
    assert _note_pointer(row, "U").folder is None
    row = (9, "T", "snip", 0, 0, "Work", "iCloud")  # both
    assert _note_pointer(row, "U").folder == "iCloud / Work"


def test_sqlite_search_matches_title_or_snippet(notestore):
    ids = {p.id for p in NotesAdapter().get_pointers("eggs")}  # only in p3's snippet
    assert ids == {"x-coredata://STORE-UUID/ICNote/p3"}
    ids = {p.id for p in NotesAdapter().get_pointers("secret")}  # p4's title
    assert ids == {"x-coredata://STORE-UUID/ICNote/p4"}


@pytest.fixture
def fold_notestore(tmp_path, monkeypatch):
    # titles Apple would store typographically; queries a model would type in ASCII.
    path = _make_notestore(
        tmp_path / "NoteStore.sqlite",
        extra_notes=[
            (20, "Café résumé", "morning notes"),  # diacritics
            (21, "Andrei’s list", "todo"),  # U+2019 curly apostrophe
            (22, "Quote “hello”", "…and more…"),  # curly quotes/ellipsis
            (23, "well-known facts", "hyphen stays"),  # hyphen must NOT be folded away
        ],
    )
    monkeypatch.setattr(notes_mod, "NOTESTORE", path)
    return path


def test_search_is_diacritic_insensitive(fold_notestore):
    # ASCII query finds the accented title (#64 café == cafe).
    ids = {p.id for p in NotesAdapter().get_pointers("cafe resume")}
    assert "x-coredata://STORE-UUID/ICNote/p20" in ids


def test_search_folds_smart_apostrophe(fold_notestore):
    # ASCII apostrophe finds the U+2019 title and vice-versa.
    assert {p.id for p in NotesAdapter().get_pointers("andrei's list")} == {
        "x-coredata://STORE-UUID/ICNote/p21"
    }
    assert {p.id for p in NotesAdapter().get_pointers("Andrei’s")} == {
        "x-coredata://STORE-UUID/ICNote/p21"
    }


def test_search_folds_curly_quotes_and_ellipsis(fold_notestore):
    assert {p.id for p in NotesAdapter().get_pointers('quote "hello"')} == {
        "x-coredata://STORE-UUID/ICNote/p22"
    }
    assert {p.id for p in NotesAdapter().get_pointers("and more...")} == {
        "x-coredata://STORE-UUID/ICNote/p22"
    }


def test_search_leaves_hyphens_intact(fold_notestore):
    # a hyphenated title is found by its hyphenated form (acceptance: unaffected)...
    assert {p.id for p in NotesAdapter().get_pointers("well-known")} == {
        "x-coredata://STORE-UUID/ICNote/p23"
    }
    # ...and the fold does NOT collapse "well-known" into "wellknown".
    assert NotesAdapter().get_pointers("wellknown") == []


def test_sqlite_search_empty_query_raises(notestore):
    with pytest.raises(ValueError, match="title substring"):
        NotesAdapter().get_pointers("  ")


def test_sqlite_search_query_that_folds_to_empty_raises(fold_notestore):
    # #64 review: a non-empty query made only of fold-away chars must NOT slip past the
    # guard and match nearly every note. "¨" folds to a space, a lone combining accent
    # folds to "" — both must raise, not return the whole store.
    for degenerate in ("¨", "́"):  # spacing diaeresis → " "; combining accent → ""
        with pytest.raises(ValueError, match="title substring"):
            NotesAdapter().get_pointers(degenerate)


def test_search_fallback_enumerates_and_folds(tmp_path, monkeypatch):
    # on drift, get_pointers falls back to the AppleScript enumeration and folds there
    # too: an ASCII query still finds a typographically-titled note (no FDA regression).
    bad = tmp_path / "NoteStore.sqlite"
    conn = sqlite3.connect(bad)
    conn.execute("CREATE TABLE ZICCLOUDSYNCINGOBJECT (Z_PK INTEGER)")  # drift
    conn.execute("CREATE TABLE Z_METADATA (Z_UUID TEXT)")
    conn.commit()
    conn.close()
    monkeypatch.setattr(notes_mod, "NOTESTORE", bad)
    canned = (
        f"x-coredata://S/ICNote/p1{US}iCloud / Notes{US}Café résumé{RS}"
        f"x-coredata://S/ICNote/p2{US}iCloud / Notes{US}Other{RS}"
    )
    monkeypatch.setattr(runtime, "run_osascript", lambda *a: canned)
    ptrs = NotesAdapter().get_pointers("cafe resume")
    assert [p.id for p in ptrs] == ["x-coredata://S/ICNote/p1"]


def test_search_fallback_ignores_untitled_placeholder(tmp_path, monkeypatch):
    # #64 review: an untitled note must NOT match "note"/"untitled" via the
    # "(untitled note)" display placeholder — the fallback matches the RAW title, so an
    # empty title folds to "" and matches nothing (as the sqlite path and old
    # `whose name contains` did).
    bad = tmp_path / "NoteStore.sqlite"
    conn = sqlite3.connect(bad)
    conn.execute("CREATE TABLE ZICCLOUDSYNCINGOBJECT (Z_PK INTEGER)")  # drift
    conn.execute("CREATE TABLE Z_METADATA (Z_UUID TEXT)")
    conn.commit()
    conn.close()
    monkeypatch.setattr(notes_mod, "NOTESTORE", bad)
    canned = (
        f"x-coredata://S/ICNote/p1{US}iCloud / Notes{US}{RS}"  # untitled (empty title)
        f"x-coredata://S/ICNote/p2{US}iCloud / Notes{US}Shopping{RS}"
    )
    monkeypatch.setattr(runtime, "run_osascript", lambda *a: canned)
    assert NotesAdapter().get_pointers("note") == []  # placeholder must not match
    assert NotesAdapter().get_pointers("untitled") == []


def test_schema_drift_falls_back_to_applescript(tmp_path, monkeypatch):
    # a NoteStore missing an expected column → fingerprint mismatch → transparent
    # fallback to the AppleScript enumeration (no FDA needed, no regression).
    bad = tmp_path / "NoteStore.sqlite"
    conn = sqlite3.connect(bad)
    conn.execute("CREATE TABLE ZICCLOUDSYNCINGOBJECT (Z_PK INTEGER)")  # missing columns
    conn.execute("CREATE TABLE Z_METADATA (Z_UUID TEXT)")
    conn.commit()
    conn.close()
    monkeypatch.setattr(notes_mod, "NOTESTORE", bad)
    canned = f"x-coredata://S/ICNote/p1{US}iCloud / Notes{US}From AppleScript{RS}"
    monkeypatch.setattr(runtime, "run_osascript", lambda *a: canned)
    ptrs = NotesAdapter().get_all()
    assert [p.summary for p in ptrs] == ["From AppleScript"]  # the fallback ran
    assert ptrs[0].folder == "iCloud / Notes"


@pytest.mark.skipif(os.getuid() == 0, reason="root bypasses file permissions")
def test_missing_fda_falls_back_to_applescript(notestore, monkeypatch):
    # missing Full Disk Access (a permission-denied read) → fall back, not hard-error
    # (the whole reason Notes keeps its AppleScript reader).
    os.chmod(notestore, 0o000)
    try:
        canned = f"x-coredata://S/ICNote/p1{US}iCloud / Notes{US}Fallback{RS}"
        monkeypatch.setattr(runtime, "run_osascript", lambda *a: canned)
        ptrs = NotesAdapter().get_all()
        assert [p.summary for p in ptrs] == ["Fallback"]
    finally:
        os.chmod(notestore, 0o644)


def test_x_coredata_id_built_from_store_uuid(notestore):
    # the x-coredata id must match what AppleScript returns for the same note (one id
    # across both backends) — built from Z_METADATA.Z_UUID + the note's Z_PK.
    ptrs = NotesAdapter().get_all()
    assert all(p.id.startswith("x-coredata://STORE-UUID/ICNote/p") for p in ptrs)


# --- ZDATA gzip+protobuf body decode (#60 commit 2) ----------------------------------


def test_decode_note_data_roundtrip():
    assert _decode_note_data(_note_proto(b"Hello body")) == "Hello body"


def test_decode_note_data_multibyte():
    text = "café 🎉 note".encode()
    assert _decode_note_data(_note_proto(text)) == "café 🎉 note"


def test_decode_note_data_empty_text():
    assert _decode_note_data(_note_proto(b"")) == ""


def test_decode_note_data_non_gzip_declines():
    assert _decode_note_data(b"not gzip at all") is None


def test_decode_note_data_none_and_nonbytes_decline():
    assert _decode_note_data(None) is None
    assert _decode_note_data("a string") is None  # type: ignore[arg-type]


def test_decode_note_data_truncated_gzip_declines():
    full = _note_proto(b"Hello body")
    assert _decode_note_data(full[: len(full) // 2]) is None  # cut mid-stream


def test_decode_note_data_gzip_of_garbage_declines():
    # valid gzip, but the payload isn't the expected protobuf → decline, not garbage.
    assert _decode_note_data(gzip.compress(b"\xff\xff\xff not protobuf")) is None


def test_decode_note_data_missing_text_field_declines():
    # a well-formed proto whose Note has no note_text(2) field → None (no fabrication).
    note = _len_field(5, b"\x08\x01")  # only an attribute_run, no note_text
    document = _len_field(3, note)
    assert _decode_note_data(gzip.compress(_len_field(2, document))) is None


def test_pk_from_id():
    assert _pk_from_id("x-coredata://STORE-UUID/ICNote/p42") == 42
    assert _pk_from_id("garbage") is None
    assert _pk_from_id("x-coredata://S/ICNote/pABC") is None


def test_get_bodies_decodes_via_sqlite(notestore):
    out = NotesAdapter().get_bodies(["x-coredata://STORE-UUID/ICNote/p3"])
    assert out == [
        {
            "id": "x-coredata://STORE-UUID/ICNote/p3",
            "body": "Milk, eggs, bread — the full note body",
        }
    ]


def test_get_bodies_gap_fills_undecodable_via_applescript(tmp_path, monkeypatch):
    # p20's ZNOTEDATA fk has no ZICNOTEDATA row → sqlite can't decode it → the id is
    # gap-filled via AppleScript, so it is NOT silently dropped.
    path = _make_notestore(tmp_path / "NoteStore.sqlite", extra_notes=[(20, "T", "s")])
    monkeypatch.setattr(notes_mod, "NOTESTORE", path)
    pid = "x-coredata://STORE-UUID/ICNote/p20"
    monkeypatch.setattr(
        runtime, "run_osascript", lambda *a: f"{pid}\x1ffrom applescript\x1e"
    )
    out = NotesAdapter().get_bodies([pid])
    assert out == [{"id": pid, "body": "from applescript"}]


def test_get_bodies_gives_no_body_for_a_note_the_list_hides(tmp_path, monkeypatch):
    # A purged note (p5), one in Recently Deleted (p7) and a folderless remnant (p8) are
    # not listed, so their ids get no body: not from sqlite, not from the gap-fill.
    path = _make_notestore(
        tmp_path / "NoteStore.sqlite",
        bodies={99: "live body", 97: "purged body", 96: "trashed body", 95: "orphan"},
    )
    monkeypatch.setattr(notes_mod, "NOTESTORE", path)

    def no_gap_fill(*a):
        raise AssertionError("a hidden note must not reach the AppleScript gap-fill")

    monkeypatch.setattr(runtime, "run_osascript", no_gap_fill)
    ids = [f"x-coredata://STORE-UUID/ICNote/p{n}" for n in (3, 5, 7, 8)]
    assert NotesAdapter().get_bodies(ids) == [{"id": ids[0], "body": "live body"}]


def test_get_bodies_store_unavailable_falls_back_whole_batch(tmp_path, monkeypatch):
    # a drifted store (no ZICNOTEDATA table) → SchemaDrift → the whole batch degrades to
    # the AppleScript body reader.
    bad = tmp_path / "NoteStore.sqlite"
    conn = sqlite3.connect(bad)
    conn.execute("CREATE TABLE ZICCLOUDSYNCINGOBJECT (Z_PK INTEGER)")
    conn.execute("CREATE TABLE Z_METADATA (Z_UUID TEXT)")
    conn.commit()
    conn.close()
    monkeypatch.setattr(notes_mod, "NOTESTORE", bad)
    monkeypatch.setattr(runtime, "run_osascript", lambda *a: "N-1\x1ffallback body\x1e")
    out = NotesAdapter().get_bodies(["N-1"])
    assert out == [{"id": "N-1", "body": "fallback body"}]


def test_get_bodies_foreign_uuid_id_not_mis_attributed(notestore, monkeypatch):
    # a stale/foreign id whose pN collides with a local note must NOT get that local
    # note's body — the store UUID must match. Here AppleScript resolves nothing → the
    # foreign id is simply absent (never the local p3 body).
    monkeypatch.setattr(runtime, "run_osascript", lambda *a: "")
    out = NotesAdapter().get_bodies(["x-coredata://OTHER-UUID/ICNote/p3"])
    assert out == []  # not [{'…OTHER…/p3', 'Milk, eggs, bread — …'}]


def test_get_bodies_gap_fill_failure_keeps_sqlite_bodies(notestore, monkeypatch):
    # a gap-fill (AppleScript) failure must NOT discard bodies sqlite already decoded.
    from macos_apps_mcp.errors import AutomationDenied

    def boom(*a):
        raise AutomationDenied("Automation not granted")

    monkeypatch.setattr(runtime, "run_osascript", boom)
    # p3 decodes via sqlite (ZICNOTEDATA 99); p5 has no body row → gap-fill → raises →
    # suppressed, so p3 still comes back.
    out = NotesAdapter().get_bodies(
        [
            "x-coredata://STORE-UUID/ICNote/p3",
            "x-coredata://STORE-UUID/ICNote/p5",
        ]
    )
    assert out == [
        {
            "id": "x-coredata://STORE-UUID/ICNote/p3",
            "body": "Milk, eggs, bread — the full note body",
        }
    ]


def test_body_table_drift_keeps_enumeration_working(tmp_path, monkeypatch):
    # the body-table fingerprint is decoupled from the enumeration fingerprint (#60
    # review): dropping ZICNOTEDATA drifts get_bodies (→ AppleScript) but get_all keeps
    # working on sqlite.
    path = _make_notestore(tmp_path / "NoteStore.sqlite")
    conn = sqlite3.connect(path)
    conn.execute("DROP TABLE ZICNOTEDATA")
    conn.commit()
    conn.close()
    monkeypatch.setattr(notes_mod, "NOTESTORE", path)
    monkeypatch.setattr(runtime, "run_osascript", lambda *a: "")  # inert for get_all
    ids = {p.id for p in NotesAdapter().get_all()}  # sqlite still serves enumeration
    assert "x-coredata://STORE-UUID/ICNote/p3" in ids
    # get_bodies drifts (needs ZICNOTEDATA) → AppleScript fallback
    monkeypatch.setattr(
        runtime,
        "run_osascript",
        lambda *a: "x-coredata://STORE-UUID/ICNote/p3\x1ffallback body\x1e",
    )
    out = NotesAdapter().get_bodies(["x-coredata://STORE-UUID/ICNote/p3"])
    assert out == [{"id": "x-coredata://STORE-UUID/ICNote/p3", "body": "fallback body"}]


# --- _compose_html pure helper -------------------------------------------------------


def test_compose_html_title_and_body():
    assert _compose_html("Shopping", "Milk") == "<div>Shopping</div><div>Milk</div>"


def test_compose_html_multiline_body_uses_br():
    assert _compose_html("T", "a\nb\nc") == "<div>T</div><div>a<br>b<br>c</div>"


def test_compose_html_escapes_markup_injection():
    # user text with markup must render as literal text, never as HTML/script
    out = _compose_html("A & B", "<script>alert(1)</script>")
    assert "&amp;" in out
    assert "&lt;script&gt;" in out
    assert "<script>" not in out


def test_compose_html_empty_body():
    assert _compose_html("Just a title", "") == "<div>Just a title</div><div></div>"


# --- verify read-back (#66): _verify_note + _read_title_by_id ------------------------

from macos_apps_mcp.adapters.notes import _verify_note  # noqa: E402
from macos_apps_mcp.contracts import NoteData  # noqa: E402
from macos_apps_mcp.errors import VerificationFailed  # noqa: E402


def test_verify_note_passes_on_match():
    _verify_note("Hello", "x-coredata://S/ICNote/p1", NoteData(title="Hello"))


def test_verify_note_none_means_not_persisted():
    with pytest.raises(VerificationFailed, match="did not persist"):
        _verify_note(None, "x-coredata://S/ICNote/p1", NoteData(title="Hello"))


def test_verify_note_title_mismatch():
    with pytest.raises(VerificationFailed, match="title"):
        _verify_note("Wrong", "x-coredata://S/ICNote/p1", NoteData(title="Hello"))


def test_verify_note_update_id_must_survive():
    # expected_id != the id we re-read → the write re-homed/replaced the note
    with pytest.raises(VerificationFailed, match="id"):
        _verify_note(
            "Hello",
            "x-coredata://S/ICNote/p2",
            NoteData(title="Hello"),
            expected_id="x-coredata://S/ICNote/p1",
        )


def _make_title_notestore(path, uuid="STORE-UUID", rows=((1, "Hello"),)):
    """Synthetic NoteStore with just the columns _read_title_by_id reads."""
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE ZICCLOUDSYNCINGOBJECT (Z_PK INTEGER PRIMARY KEY, ZTITLE1 TEXT)"
    )
    conn.execute("CREATE TABLE Z_METADATA (Z_UUID TEXT)")
    conn.execute("INSERT INTO Z_METADATA (Z_UUID) VALUES (?)", (uuid,))
    conn.executemany(
        "INSERT INTO ZICCLOUDSYNCINGOBJECT (Z_PK, ZTITLE1) VALUES (?, ?)", rows
    )
    conn.commit()
    conn.close()
    return path


def test_read_title_by_id_sqlite(tmp_path, monkeypatch):
    db = _make_title_notestore(tmp_path / "NoteStore.sqlite")
    monkeypatch.setattr(notes_mod, "NOTESTORE", db)
    got = NotesAdapter()._read_title_by_id("x-coredata://STORE-UUID/ICNote/p1")
    assert got == "Hello"


def test_read_title_by_id_foreign_store_returns_none(tmp_path, monkeypatch):
    db = _make_title_notestore(tmp_path / "NoteStore.sqlite", uuid="STORE-UUID")
    monkeypatch.setattr(notes_mod, "NOTESTORE", db)
    # a pN from a DIFFERENT store must not resolve to a local note's title
    got = NotesAdapter()._read_title_by_id("x-coredata://OTHER-UUID/ICNote/p1")
    assert got is None


def test_read_title_by_id_unknown_pk_returns_none(tmp_path, monkeypatch):
    db = _make_title_notestore(tmp_path / "NoteStore.sqlite")
    monkeypatch.setattr(notes_mod, "NOTESTORE", db)
    got = NotesAdapter()._read_title_by_id("x-coredata://STORE-UUID/ICNote/p999")
    assert got is None


def test_verify_note_title_whitespace_normalized():
    # Apple Notes collapses HTML whitespace deriving ZTITLE1; verify must not false-fail
    # a correct write whose title had trailing/internal/tab whitespace.
    _verify_note("Report", "x-coredata://S/ICNote/p1", NoteData(title="Report "))
    _verify_note("A B", "x-coredata://S/ICNote/p1", NoteData(title="A    B"))
    _verify_note("A B", "x-coredata://S/ICNote/p1", NoteData(title="A\tB"))


def test_notes_snapshot_found(tmp_path, monkeypatch):
    import macos_apps_mcp.adapters.notes as notes_mod

    db = _make_title_notestore(tmp_path / "NoteStore.sqlite", rows=((1, "My note"),))
    monkeypatch.setattr(notes_mod, "NOTESTORE", db)
    p = notes_mod.NotesAdapter().snapshot("x-coredata://STORE-UUID/ICNote/p1")
    assert p is not None and p.id.endswith("/p1") and p.summary == "My note"


def test_notes_snapshot_missing_returns_none(tmp_path, monkeypatch):
    import macos_apps_mcp.adapters.notes as notes_mod

    db = _make_title_notestore(tmp_path / "NoteStore.sqlite")
    monkeypatch.setattr(notes_mod, "NOTESTORE", db)
    ident = "x-coredata://STORE-UUID/ICNote/p999"
    assert notes_mod.NotesAdapter().snapshot(ident) is None


def test_applescript_title_unknown_id_returns_none(monkeypatch):
    # the AppleScript fallback honors _read_title_by_id's None-if-not-found contract:
    # _TITLE_BY_ID returns "" for an unknown/stale id → None here (like the sqlite
    # path), never a raise — so snapshot() stays Pointer|None on the no-FDA path too.
    monkeypatch.setattr(runtime, "run_osascript", lambda *a: "")
    assert NotesAdapter()._applescript_title("x-coredata://S/ICNote/p999") is None


def test_applescript_title_found(monkeypatch):
    monkeypatch.setattr(runtime, "run_osascript", lambda *a: "Hello")
    assert NotesAdapter()._applescript_title("x-coredata://S/ICNote/p1") == "Hello"


def test_update_refuses_folder(monkeypatch):
    # folder was silently ignored on update — now it's refused loudly, before any
    # native call fires (a caller must not believe the note moved).
    def boom(*a, **kw):
        raise AssertionError("no osascript call may fire when folder is refused")

    monkeypatch.setattr(runtime, "run_osascript", boom)
    with pytest.raises(ValueError, match="cannot move a note"):
        NotesAdapter().update(
            "x-coredata://S/ICNote/p1", NoteData(title="T", folder="Work")
        )


def test_create_without_fakes_is_refused():
    # GATE-01 end-to-end proof: notes' write path reaches the qualified seam
    # (runtime.body_file / runtime.run_osascript), so an unfaked unit test hits the
    # conftest lock instead of writing a real tempfile / spawning a real osascript.
    with pytest.raises(AssertionError, match="body_file|run_osascript"):
        NotesAdapter().create(NoteData(title="t"))


def test_parse_all_absent_title_and_folder_fall_back():
    # AppleScript's absent-property marker reaches the wire as the literal
    # "missing value". Untitled must show the placeholder, and an absent folder must
    # be omitted (None) — not reported as a folder literally named "missing value".
    # It also must not leak into the #64 raw-title fold, where searching "missing"
    # would otherwise match every untitled note.
    ptrs = _parse_all(f"x-coredata://S/ICNote/p3{US}missing value{US}missing value{RS}")
    assert ptrs[0].summary == "(untitled note)"
    assert "missing value" not in ptrs[0].as_dict().get("folder", "")


# --- D-02: update()'s read-only dry-run preview ---------------------------------------


def _refuse_write_calls(monkeypatch):
    """Guard both native write seams: dry_run must reach neither. A read fallback
    (run_osascript for a title/body gap-fill) is allowed through as a harmless empty
    result — only the WRITE template (_UPDATE_NOTE) is forbidden."""

    def _no_write_template(template, *a, **kw):
        if template == notes_mod._UPDATE_NOTE:
            raise AssertionError(
                "update's dry run must not call the _UPDATE_NOTE template"
            )
        return ""

    def _no_body_file(*a, **kw):
        raise AssertionError("update's dry run must not call runtime.body_file")

    monkeypatch.setattr(runtime, "run_osascript", _no_write_template)
    monkeypatch.setattr(runtime, "body_file", _no_body_file)


def test_update_dry_run_returns_would_update_preview_and_writes_nothing(
    notestore, monkeypatch
):
    _refuse_write_calls(monkeypatch)
    out = NotesAdapter().update(
        "x-coredata://STORE-UUID/ICNote/p3",
        NoteData(title="New Title", body="New body text"),
        dry_run=True,
    )
    assert out == {
        "dry_run": True,
        "would_update": {
            "id": "x-coredata://STORE-UUID/ICNote/p3",
            "current": {
                "title": "Milk",
                "body_chars": len("Milk, eggs, bread — the full note body"),
            },
            "new": {"title": "New Title", "body_chars": len("New body text")},
        },
    }


def test_update_dry_run_flags_a_truncated_current_body(tmp_path, monkeypatch):
    big_body = "A" * 5000  # over text.BODY_MAX (4000) — clean_body truncates + marks
    path = _make_notestore(
        tmp_path / "NoteStore.sqlite", bodies={99: big_body, 98: "Secret full body"}
    )
    monkeypatch.setattr(notes_mod, "NOTESTORE", path)
    _refuse_write_calls(monkeypatch)
    out = NotesAdapter().update(
        "x-coredata://STORE-UUID/ICNote/p3",
        NoteData(title="New", body="short"),
        dry_run=True,
    )
    assert out["would_update"]["current"]["body_truncated"] is True


def test_update_dry_run_no_truncation_notice_when_body_fits(notestore, monkeypatch):
    _refuse_write_calls(monkeypatch)
    out = NotesAdapter().update(
        "x-coredata://STORE-UUID/ICNote/p3",
        NoteData(title="New", body="short"),
        dry_run=True,
    )
    assert "body_truncated" not in out["would_update"]["current"]


def test_update_dry_run_unknown_id_raises_naming_the_id(notestore, monkeypatch):
    _refuse_write_calls(monkeypatch)
    ident = "x-coredata://STORE-UUID/ICNote/p999"
    with pytest.raises(ValueError, match=ident):
        NotesAdapter().update(ident, NoteData(title="New"), dry_run=True)


def test_update_dry_run_refuses_folder_before_any_native_call(monkeypatch):
    def boom(*a, **kw):
        raise AssertionError("no native call may fire when folder is refused")

    monkeypatch.setattr(runtime, "run_osascript", boom)
    with pytest.raises(ValueError, match="cannot move a note"):
        NotesAdapter().update(
            "x-coredata://S/ICNote/p1",
            NoteData(title="T", folder="Work"),
            dry_run=True,
        )


def test_update_dry_run_rejects_empty_id():
    with pytest.raises(ValueError, match="needs a note id"):
        NotesAdapter().update("   ", NoteData(title="T"), dry_run=True)


# --- body search (#93, D-13/D-14): in-memory FTS5 over the decoded bodies -------------

_P = "x-coredata://STORE-UUID/ICNote/p"
_DEFAULT_BODIES = {99: "Milk, eggs, bread — the full note body", 98: "Secret full body"}


@pytest.fixture
def body_notestore(tmp_path, monkeypatch):
    path = _make_notestore(
        tmp_path / "NoteStore.sqlite",
        bodies={**_DEFAULT_BODIES, 30: "quarterly tax return due"},
        extra_notes=[(30, "Errands", "list")],
    )
    monkeypatch.setattr(notes_mod, "NOTESTORE", path)
    return path


def test_notes_tool_finds_a_word_only_in_a_body(body_notestore):
    # tracer: tool -> NotesAdapter.read -> store -> in-memory FTS5 hit, in the envelope
    from macos_apps_mcp import server as srv

    out = srv.notes("quarterly")
    assert out == {
        "results": [
            {
                "id": f"{_P}30",
                "summary": "list",
                "deeplink": "",
                "folder": "iCloud / Groceries",
            }
        ]
    }


def test_notes_tool_keeps_the_snippet_hit(body_notestore):
    from macos_apps_mcp import server as srv

    assert [r["id"] for r in srv.notes("eggs")["results"]] == [f"{_P}3"]


def test_get_pointers_includes_body_hits(body_notestore):
    ptrs = NotesAdapter().get_pointers("quarterly")
    assert [p.id for p in ptrs] == [f"{_P}30"]


def _body_store(tmp_path, monkeypatch, rows):
    """A synthetic NoteStore plus ``rows`` of (pk, title, snippet, body) live notes."""
    path = _make_notestore(
        tmp_path / "NoteStore.sqlite",
        bodies={**_DEFAULT_BODIES, **{pk: body for pk, _t, _s, body in rows}},
        extra_notes=[(pk, title, snip) for pk, title, snip, _b in rows],
    )
    monkeypatch.setattr(notes_mod, "NOTESTORE", path)
    return path


def _ids(out):
    return [r["id"].rpartition("/p")[2] for r in out["results"]]


def test_body_merge_puts_title_snippet_hits_first_without_duplicates(
    tmp_path, monkeypatch
):
    _body_store(
        tmp_path,
        monkeypatch,
        [
            (40, "Plan", "budget plan", "budget plan details"),  # snippet hit
            (41, "Misc", "x", "annual budget review"),  # body-only hit
            (42, "Budget", "b", "budget budget"),  # hits both ways
        ],
    )
    out = NotesAdapter().read("budget")
    assert _ids(out) == ["42", "40", "41"]  # substring hits newest first, then body
    assert "plane" not in out and "coverage" not in out


def test_locked_note_body_is_never_indexed(tmp_path, monkeypatch):
    path = _body_store(
        tmp_path, monkeypatch, [(31, "Vault", "x", "launch codes zebra")]
    )
    assert _ids(NotesAdapter().read("zebra")) == ["31"]  # control: found while unlocked
    conn = sqlite3.connect(path)
    conn.execute(
        "UPDATE ZICCLOUDSYNCINGOBJECT SET ZISPASSWORDPROTECTED = 1 WHERE Z_PK = 31"
    )
    conn.commit()
    conn.close()
    assert NotesAdapter().read("zebra")["results"] == []
    # the seeded locked note (p4) keeps its decodable body out, yet its title matches
    assert "4" not in _ids(NotesAdapter().read("full"))
    assert _ids(NotesAdapter().read("secret")) == ["4"]


def test_short_word_query_reaches_bodies(tmp_path, monkeypatch):
    _body_store(tmp_path, monkeypatch, [(30, "Errands", "list", "quarterly tax due")])
    assert _ids(NotesAdapter().read("tax")) == ["30"]


def test_short_words_are_dropped_when_a_long_word_exists(tmp_path, monkeypatch):
    _body_store(
        tmp_path,
        monkeypatch,
        [
            (50, "One", "a", "tax only here"),
            (51, "Two", "b", "refund issued"),
        ],
    )
    # "tax" (3 chars) is left out of the body expression; "refund" alone decides
    assert _ids(NotesAdapter().read("tax refund")) == ["51"]


@pytest.mark.parametrize(
    ("query", "expr"),
    [
        ("don't", '"don"'),  # a "t" would match every isn't, can't and it's
        ("C++", None),  # a "C" would match every lone c: titles and snippets only
        ("tax 2024", '"2024"'),  # the D-13 4-character rule still drops "tax"
        ("tax", '"tax"'),  # no 4+ word: the short words reach the bodies
    ],
)
def test_body_expression_never_holds_a_one_character_word(query, expr):
    # WR-01
    assert notes_mod._fts_expr(query) == expr


def test_a_contraction_query_does_not_match_every_contraction(tmp_path, monkeypatch):
    _body_store(
        tmp_path,
        monkeypatch,
        [(70, "One", "a", "it isn't here"), (71, "Two", "b", "don't forget")],
    )
    assert _ids(NotesAdapter().read("don't")) == ["71"]


def test_body_search_folds_diacritics(tmp_path, monkeypatch):
    _body_store(
        tmp_path,
        monkeypatch,
        [
            (60, "One", "a", "morning Café"),
            (61, "Two", "b", "my résumé"),
            (62, "Three", "c", "a naive plan"),
        ],
    )
    assert _ids(NotesAdapter().read("cafe")) == ["60"]
    assert _ids(NotesAdapter().read("resume")) == ["61"]
    assert _ids(NotesAdapter().read("naïve")) == ["62"]  # accent in the query only


# Escaped on purpose: an editor may re-normalise a literal glyph and hollow the test.
_SCRIPT_WORDS = [
    "\u0451\u043b\u043a\u0430",  # Cyrillic with yo
    "\u0447\u0430\u0439\u043d\u0438\u043a",  # Cyrillic with short i
    "Stra\u00dfe",  # sharp s
    "\ud68c\uc758",  # Hangul syllables
    "\u30ac\u30b9\u6599\u91d1",  # katakana with dakuten, then kanji
    "\uff21\uff22\uff23\uff24",  # full-width Latin
    "caf\u00e9",  # Latin with a diacritic
]


@pytest.mark.parametrize("query_form", ["NFC", "NFD"])
@pytest.mark.parametrize("body_form", ["NFC", "NFD"])
@pytest.mark.parametrize("word", _SCRIPT_WORDS)
def test_body_search_finds_a_word_in_any_script(
    tmp_path, monkeypatch, word, body_form, query_form
):
    # #367: the query and the index must normalise alike, or a body-only hit is lost
    # while the envelope still reads as a complete search
    body = f"buy {unicodedata.normalize(body_form, word)} today"
    _body_store(tmp_path, monkeypatch, [(80, "Misc", "x", body)])
    out = NotesAdapter().read(unicodedata.normalize(query_form, word))
    assert _ids(out) == ["80"]
    assert "coverage" not in out


def test_body_query_is_never_fts_syntax(tmp_path, monkeypatch):
    # A query that reached MATCH as syntax fails into `coverage` or matches nothing, so
    # each case asserts both: no coverage, and the ids the quoted words find (#367).
    body = "quarterly tax due near the end"
    _body_store(tmp_path, monkeypatch, [(30, "Errands", "list", body)])
    expected = {
        'tax" OR "x': ["30"],
        "NEAR(a b)": ["30"],
        "tax AND NOT": ["30"],
        "OR": [],
        '"': [],
        "*": [],
    }
    for hostile, ids in expected.items():
        out = NotesAdapter().read(hostile)
        assert "coverage" not in out, hostile
        assert _ids(out) == ids, hostile


@pytest.mark.parametrize("n", [24, 25, 26])
def test_body_cap_boundary(tmp_path, monkeypatch, n):
    _body_store(
        tmp_path,
        monkeypatch,
        [(100 + i, f"Note {i}", "s", "zebra stripes") for i in range(n)],
    )
    out = NotesAdapter().read("zebra")
    assert len(out["results"]) == min(n, MAX_NOTES)
    assert ("truncated" in out) == (n >= MAX_NOTES)


def test_body_tie_goes_to_the_higher_pk(tmp_path, monkeypatch):
    _body_store(
        tmp_path,
        monkeypatch,
        [(70, "Same", "s", "ocelot"), (71, "Same", "s", "ocelot")],
    )
    assert _ids(NotesAdapter().read("ocelot")) == ["71", "70"]


def test_coverage_says_body_search_unavailable_on_body_drift(tmp_path, monkeypatch):
    path = _body_store(tmp_path, monkeypatch, [(30, "Errands", "list", "tax due")])
    conn = sqlite3.connect(path)
    conn.execute("ALTER TABLE ZICNOTEDATA DROP COLUMN ZDATA")
    conn.commit()
    conn.close()
    out = NotesAdapter().read("eggs")  # a snippet hit on p3 still returns
    assert _ids(out) == ["3"]
    assert "plane" not in out
    assert out["coverage"].startswith("body search unavailable")


def test_coverage_says_body_search_unavailable_without_fts5(tmp_path, monkeypatch):
    _body_store(tmp_path, monkeypatch, [(30, "Errands", "list", "tax due")])
    real = sqlite3.connect

    class _NoFts:
        def execute(self, *a, **kw):
            raise sqlite3.OperationalError("no such module: fts5")

        def close(self):
            pass

    monkeypatch.setattr(
        notes_mod.sqlite3,
        "connect",
        lambda db, *a, **kw: _NoFts() if db == ":memory:" else real(db, *a, **kw),
    )
    out = NotesAdapter().read("eggs")
    assert _ids(out) == ["3"]
    assert out["coverage"].startswith("body search unavailable")


def test_fallback_searches_titles_only_and_says_so(tmp_path, monkeypatch):
    bad = tmp_path / "NoteStore.sqlite"
    conn = sqlite3.connect(bad)
    conn.execute("CREATE TABLE ZICCLOUDSYNCINGOBJECT (Z_PK INTEGER)")  # drift
    conn.execute("CREATE TABLE Z_METADATA (Z_UUID TEXT)")
    conn.commit()
    conn.close()
    monkeypatch.setattr(notes_mod, "NOTESTORE", bad)
    canned = f"x-coredata://S/ICNote/p1{US}iCloud / Notes{US}Shopping{RS}"
    monkeypatch.setattr(runtime, "run_osascript", lambda *a: canned)
    out = NotesAdapter().read("shopping")
    assert _ids(out) == ["1"]
    assert out["plane"] == "applescript"
    assert "titles only" in out["coverage"]


def test_body_search_touches_no_disk_but_the_store(tmp_path, monkeypatch):
    _body_store(tmp_path, monkeypatch, [(30, "Errands", "list", "quarterly tax due")])
    real = sqlite3.connect
    targets = []

    def spy(db, *a, **kw):
        targets.append(db)
        return real(db, *a, **kw)

    monkeypatch.setattr(notes_mod.sqlite3, "connect", spy)
    assert _ids(NotesAdapter().read("quarterly")) == ["30"]
    assert len(targets) == 2
    assert targets[0].startswith("file:") and "mode=ro" in targets[0]
    assert targets[1] == ":memory:"


def test_no_semantic_extra_and_no_ml_dependency():
    # NOTE-02 does not apply (D-12): semantic search is not adopted, so the install
    # stays free of any `[semantic]` extra, `notes_semantic` tool or ML package.
    import tomllib
    from pathlib import Path

    from macos_apps_mcp import registry
    from macos_apps_mcp import server as _srv  # noqa: F401  (registers the tools)

    root = Path(__file__).resolve().parent.parent
    project = tomllib.loads((root / "pyproject.toml").read_text())["project"]
    assert "semantic" not in project.get("optional-dependencies", {})
    assert "notes_semantic" not in registry.TOOLS
    locked = tomllib.loads((root / "uv.lock").read_text())["package"]
    banned = {
        "fastembed",
        "onnxruntime",
        "sentence-transformers",
        "torch",
        "transformers",
        "tokenizers",
    }
    assert banned.isdisjoint(p["name"] for p in locked)


def test_the_note01_decision_record_is_kept():
    # W-01: NOTE-01 closes on this record (D-12); a deleted or emptied doc fails here
    from pathlib import Path

    doc = Path(__file__).resolve().parent.parent / "docs" / "notes-semantic-search.md"
    text = doc.read_text()
    for term in (
        "is not adopted",
        "all-MiniLM-L6-v2",  # the model
        "1,000-character chunks",  # chunking
        "ZMODIFICATIONDATE1",  # refresh
        "10,000 notes",  # size cap
        "`[semantic]` extra",  # the optional-extra boundary
    ):
        assert term in text, term
