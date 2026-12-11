# Roadmap: macos-apps-mcp

## Overview

The server already ships nine adapters, three capability tiers, a signed daemon and a Mail plane
that is a complete mail-client API. This milestone makes the rest of it match. It opens by landing
the 2026-08-28 spiked architecture review — a fail-closed native seam, settled module boundaries
and one registration record — because those cuts reshape the exact files (`server.py`,
`runtime.py`, `doctor.py`) every later adapter PR touches, and because a suite that can dial a real
app cannot verify anything that follows. With the gate closed and the read-only suite green, Mail
fixes come next (Phase 02.1): on 2026-09-24 the owner put email work ahead of every new or
additional feature. Then the work becomes adapter depth, one native plane at a time: EventKit (Calendar alarms and real
recurrence, Reminders deletion, lists and subtasks). On 2026-10-11 the owner put bugs and errors ahead of every
feature: an open bug goes into an inserted phase before the next feature phase (Phase 03.1). Then the two adapters whose mechanism is still
open (Notes semantic search, Photos). Those last two open with a probe, and the probe's answer —
including "the premise was wrong, here is the documented gap" — is the deliverable. Contacts and
Messages depth were moved to v2 at the 2026-08-28 review (owner's call); their requirements stay
tracked in REQUIREMENTS.md but are out of this milestone. The milestone closes by letting other
people run it safely: per-adapter toggles and a loopback dashboard, then distribution via `uvx`,
`.mcpb`, a Homebrew cask and a companion plugin.

**Current order (owner, 2026-11-03):** migrate to MCP 2 and FastMCP 4 first.
The migration is complete (Phase 05.4, 2026-11-06), and four bug implementations are merged. Current architecture is [documented in this repository](architecture/macos-apps-mcp-architecture.md).
Remaining bugs use the migrated server. Installed-device acceptance and release remain separate from implementation.
Phase 05.2 device acceptance passed on 2026-11-19 (#348 closed; #516 and #589 closed on 2026-11-18).
Release 0.16.0 ships the migration after the Phase 05.2 reply acceptance (owner, 2026-11-06).

Every phase that adds a write carries the same three criteria the core value demands: `dry_run=True`
by default, its own audit verb, and verification by running it on device and inspecting the result.

## Releases

One line per minor release. The roadmap page reads this section. Bug-fix phases ship in the release in work or as its patch releases. A release stays 🚧 until its last phase is done, and a bug-fix phase that comes after that stands in the next release. A shipped date is the date of the X.Y.0 heading in CHANGELOG.md. For 0.10, which has no heading there, it is the date of tag v0.10.0.

- ✅ **0.1 Reads nine Mac apps and writes Calendar and Reminders** — The first release reads nine Mac apps and writes Calendar events and Reminders, with repeat rules. (shipped 2026-06-27)
- ✅ **0.2 New name: mac-mcp** — The project and its package take the name mac-mcp, with an MIT licence. (shipped 2026-06-29)
- ✅ **0.3 Errors that explain themselves** — A native failure is a typed error, doctor checks the permissions, and each create or update is read back. (shipped 2026-07-09)
- ✅ **0.4 Previews and limits before a delete** — Event and note deletes preview first, batches have caps, and text from the apps is marked as untrusted. (shipped 2026-07-10)
- ✅ **0.5 Reads from the apps' own databases** — Messages and Notes are read from their own databases, which is faster and more complete than AppleScript. (shipped 2026-07-12)
- ✅ **0.6 New name: macos-apps-mcp** — The package, the repository and the module take the name macos-apps-mcp. (shipped 2026-07-15)
- ✅ **0.7 Free time, Notes writes and a write log** — Free and busy times, Notes create and update, a log of every write, and a list of mail that needs a reply. (shipped 2026-07-22)
- ✅ **0.8 One signed app holds the permissions** — A signed background app asks for each Mac permission once, and every client connects through it. (shipped 2026-07-25)
- ✅ **0.9 Sending mail, behind a switch** — Mail can send, reply and forward, but only after the owner turns sending on outside the assistant's reach. (shipped 2026-07-27)
- ✅ **0.10 Mail complete, with undo** — Mail gets search, threads, folders, trash and attachments, and a backup before each move or delete makes undo possible. (shipped 2026-08-20)
- ✅ **0.11 Mail search and undo on macOS 15** — Mail reads its own database on macOS 15 too, so search and undo work there. (shipped 2026-09-25)
- ✅ **0.12 A rebuilt base, proven by tests** — One safe path to the apps, settled modules, and a test suite that cannot reach a real app. (shipped 2026-09-30)
- ✅ **0.13 Large Mail moves finish, and drafts use the right account** — A move of 25 messages finishes in time and leaves a receipt, and a draft starts from the account the caller names. (shipped 2026-10-03)
- ✅ **0.14 Calendar alarms, Reminders depth, Intel Macs** — Events get alarms and more repeat rules, Reminders can be deleted and show their tags, and the app runs on Intel Macs. (shipped 2026-10-07)
- ✅ **0.15 Photos and the owner's dashboard** — Photos can be searched and exported, and a local dashboard shows permissions, usage, the write log and backups. (shipped 2026-10-22)
- 🚧 **0.16 Runs on MCP 2, and replies keep Mail's quote** — The server moves to MCP 2 and the open bugs are fixed. 0.16.0 ships after reply drafts pass on a real Mac.
  - Phases: 05.4, 05.2, 05.6, 05.12
  - Next: the code plans for #500 and #521 (Phase 05.6), and plan 07 of Phase 05.12, planned again for #607, #609 and #632. The two probe plans ran unattended in reduced form on 2026-11-21. 0.16.0 and 0.16.1 (the fix for the reply paste check, PR 608) were cut on 2026-11-19; 0.16.1 is the published one.
  - Waits for: the remaining bugs of Phases 05.6 and 05.12, which ship as patch releases.
- 📋 **0.17 Final tool names and clear errors** — A breaking release before the testers: each tool name is a verb and a noun, and each error names its kind.
  - Phases: 05.10
- 📋 **0.18 Problem reports, then the testers** — A failing server leads the person to one redacted report, sent with their own click, and then the testers start.
  - Phases: 05.3
- 📋 **0.19 Long reads continue page by page** — A capped read continues with a cursor that belongs to its query, and a cursor from another query is refused.
  - Phases: 05.11
- 📋 **0.20 Tools from the command line** — Any tool runs from the shell through the signed background app.
  - Phases: 05.9
- 📋 **0.21 Notes in Markdown, with attachments** — Notes take Markdown and show their attachments.
  - Phases: 05.8
- 📋 **0.22 Guidance for assistants** — The server tells an assistant how to use it, with one short guide per app.
  - Phases: 05.7
- 📋 **1.0 Public launch, one-step install** — After the testers, it is listed for everyone and installs in one step.
  - Phases: 6, 05.5

### Eras

- **0.1–0.7 (June–July 2026): a server each client starts.** Calendar and Reminders first, then trust, safety rails and fast reads. Each client started its own copy and asked for its own permissions.
- **0.8–0.10 (July–August): one signed app.** A signed background app holds the permissions once. Mail grows to full depth, with undo, and sending waits behind a switch.
- **0.11–0.15 (September–October): the planned rebuild.** After the review of 2026-08-28, a written plan rebuilds the base, fixes Mail, deepens Calendar, Reminders, Notes and Photos, and adds the owner's dashboard.
- **0.16–1.0 (from November): road to launch.** A new MCP core, the open bugs, the final tool names, problem reports, then the testers and the public launch.
- **After 1.0:** deeper Contacts and Messages, Safari, Maps and a menu-bar app.

### Why this order

- Contacts and Messages depth waits for v2 (owner, 2026-08-28).
- Email work comes before every new feature (owner, 2026-09-24).
- Bugs come before features (owner, 2026-10-11).
- One release at every phase close that changes the app. 0.17 is the breaking release, and 1.0 follows the testers (owner, 2026-11-01).
- The MCP 2 migration comes first (owner, 2026-11-03).

## Phases

**Phase Numbering:**

- Integer phases (1, 2, 3): Planned milestone work
- Decimal phases (2.1, 2.2): Urgent insertions (marked with INSERTED)

Execution follows the dependency order below, rather than numeric phase identifiers.

- [x] **Phase 1: Gate — Land the Spiked Architecture Cuts** - Native seam fail-closed, module boundaries settled, one registration record, Mail's fixture and recoverable preflight fixed (completed 2026-09-26)
- [x] **Phase 2: Gate Close — Fail-Closed Suite and Device Sweep** - The read-only suite goes green, doctor stops touching the dev machine, the device integration sweep passes (completed 2026-10-01)
- [x] **Phase 02.1: Mail Fixes — Batch Moves Fit Their Timeout, Drafts Pick Their Account** (INSERTED) - A full 25-message move or trash finishes and always leaves a receipt; a draft starts from the account the caller names (completed 2026-10-05)
- [x] **Phase 3: EventKit Depth — Calendar Alarms & Recurrence, Reminders CRUD & Subtasks** - The shared EventKit plane reaches Mail-level completeness (completed 2026-10-11)
- [x] **Phase 03.1: Bug Fixes — Device-Report Findings Before Any Feature** (INSERTED) - Every open bug — the Intel iMac report's findings, the unproven #317 daemon path, the audit record's missing `dry_run` — is fixed or settled on device before Phase 4 (completed 2026-10-16)
- [x] **Phase 4: Notes & Photos — Settle the Mechanism, Then Ship the Read Plane** - Two open mechanisms are probed on device first; what survives ships bounded, what does not ships documented (completed 2026-10-20)
- [x] **Phase 04.1: Bug Fixes — Phase 4 Follow-ups Before Any Feature** (INSERTED) - The four low bugs the Phase 4 reviews left open (#373, #383, #384, #387) are fixed before Phase 5 (completed 2026-10-21)
- [x] **Phase 5: Operator Control Plane — Adapter Toggles and the Localhost Dashboard** - An operator picks which apps are exposed and can see grants, usage, audit and backups (completed 2026-10-22)
- [x] **Phase 05.1: Bug fixes — dashboard follow-ups (#427, #428, #430)** (INSERTED) - The three bugs the Phase 5 reviews left open (#427, #428, #430) are fixed before Phase 6 (completed 2026-10-25)
- [x] **Phase 05.4: Migration — mcp 2 and fastmcp 4 (#470)** (INSERTED) - The server runs on mcp 2 and fastmcp 4, and a dead stream still answers (completed 2026-11-06)
- [x] **Phase 05.2: Bug fixes — every open bug before Phase 6 (#455, #399, #348)** (INSERTED) - The open bugs (#455, #399, #348, #464, #516) are fixed before Phase 6 (completed 2026-11-19)
- [ ] **Phase 05.6: Bug fixes — Notes write safety and system folders in any language (#500, #501, #497, #471, #521, #540, #556)** (INSERTED) - A Notes write keeps the note's content or refuses first; system folders are found in any language; the Adapters page shows live grants on macOS 27; the `.app` carries every bundled licence notice; `delete_draft` acts on one mailbox by id; the state folder is private to its account
- [ ] **Phase 05.12: Bug fixes — the app after an upgrade (#568) and two private advisories, and the 2026-11-06 review defects (#572–#581)** (INSERTED) - Opening the app after an upgrade starts the new daemon; the private advisories GHSA-7772-4pjg-72m4 and GHSA-xjgg-xphw-h6fp are fixed; the ten defects of the 2026-11-06 codebase review are fixed
- [ ] **Phase 05.13: VM acceptance harness — the release checks run unattended in a macOS VM** (INSERTED) - One command runs the device acceptance of a release in a clone of a granted macOS VM, with no owner look and no owner hand step per run; plan 05.12-09 and the 0.16.2 release run through it
- [ ] **Phase 05.14: Bug fixes — overlapping index rebuilds crash the daemon (#685), doctor misses the Contacts data grant (#674), a stale EventKit store (#671)** (INSERTED) - Two overlapping index builds no longer crash the daemon; `doctor()` reports the Contacts data grant; the stale-store suspicion is settled in a VM clone
- [ ] **Phase 05.10: Tool surface — parameter descriptions, verb_noun names, merged duplicates and error codes (#514, #502)** (INSERTED) - Every tool explains its parameters and names its alternative; names follow `verb_noun`; duplicates merge inside one tier; every error starts with its kind; release 0.17.0
- [ ] **Phase 05.3: Feedback — problem reports and improvement suggestions (#465)** (INSERTED) - A failing server leads the person to one redacted report, sent with their own click
- [ ] **Phase 05.11: Paged reads — a cursor bound to the query (#508)** (INSERTED) - A capped read continues with a stateless cursor; a cursor from another query is refused
- [ ] **Phase 05.9: CLI — tools from the shell (#507)** (INSERTED) - Any tool runs from the shell through the daemon
- [ ] **Phase 05.8: Notes depth — Markdown input and note attachments (#505, #506)** (INSERTED) - Notes take Markdown and expose their attachments
- [ ] **Phase 05.7: Agent guidance — server instructions and per-app skills (#503, #504)** (INSERTED) - Agents get server instructions and per-app skills from the server, written once after the last tool lands
- [ ] **Phase 05.5: Dashboard at a domain — the loader page (#483)** (INSERTED) - The dashboard opens at a domain through a static loader page, local only; Safari gets a link to the local page — optional, nothing depends on it
- [ ] **Phase 6: Distribution — uvx, Bundles, Cask, and the Companion Plugin** - Someone who is not the author can install and use it in one step

## Phase Details

### Phase 1: Gate — Land the Spiked Architecture Cuts

**Goal**: The architecture the rest of the milestone builds on is landed — a native seam that fails closed, module boundaries no adapter PR has to fight, and one registration record that makes tier, audit verb and dry-run default correct by construction.
**Depends on**: Nothing (first phase)
**Requirements**: GATE-01, GATE-02, GATE-03, GATE-04, GATE-05, GATE-06, GATE-08, GATE-09, GATE-10, GATE-13
**Success Criteria** (what must be TRUE):

  1. A unit test that forgets to fake the native seam raises instead of dialing a real app — for every module under `adapters/*.py`, for `doctor.py`, and for `shortcuts`' `tracked_run` (`run_osascript`, `body_file`, `tracked_run` all locked once in conftest); the tripwire fails when a new adapter module is added without a lock.
  2. `runtime` exposes only the native door (~10 public names) with the EventKit cluster — store, NSDate/RRULE coercion, TCC request, `run_native_async` — in its own module that Calendar and Reminders import by one name; `doctor` imports no `server` symbol, tier policy and the untrusted-data notice middleware live in their own modules, the package has no import cycle, bodies are byte-identical, and `-m integration -k "request_access or create_event or create_reminder"` is green on device.
  3. Every tool's tier, adapter, permission, audit verb and notice policy come from one registration record built pre-gate (gated-off tools recorded, never derived from FastMCP `Tool` objects); annotations, gates, guard, snapshot registry, notice exemption and the tests' expectations all read from it; every destructive tool reports `dry_run=True` by default and a registry test fails when a new one omits it.
  4. `audit()` shows `trash_mail`, `move_mail`, `mail_undo`, `export_mail`, `save_mail_attachment`, `music_control`, `play_playlist`, `set_mode`, `set_volume` and `create_contact` under their own verbs — no bare `"write"`, nothing unlogged.
  5. Mail's plane holds under the new seam: `query_*` executors run through the shared `tests/envelope.py` fixture (schema carrying `m.size`, `message_references` and every other column read, `HEADER_FINGERPRINT` covering them; the fixture carries both the native shape and the Sequoia shape — `sequoiaify_envelope` plus the #201 sidecar), `recoverable(...)` runs its own preflight so `dedupe_batch(dry_run=True)` cannot report "planned" for unchecked targets and a dry run without a stated `present` is an error, the script-timeout tripwire passes with `_DEDUPE` fixed — verified on a scratch mailbox with the watchdog running, dry-run envelopes and osascript argv byte-identical to `develop` before the cut (not 0.10.1: #201 changed `mail.py` after the tag).
  6. The cuts land 1 → 7 → 5 → 2 by rebasing each onto the previous PR (Mail-scoped 3/4/9 in parallel); after cards 5 and 2 a rebuilt, restarted daemon answers `doctor().version` with the new version and one outbound dry run still reports gated correctly; `spike/arch-review-*` branches and `.claude/worktrees/` are deleted. The first card rebases onto current `develop`: the spikes are 16 commits behind, and the #199/#201 Sequoia plane changed `doctor.py`, `server.py`, `runtime.py`, `contracts.py`, `mail.py`, `mail_index.py` and `tests/conftest.py` — every card touches at least one of them.

**Plans**: 14/14 plans executed in 11 waves

Plans:
**Wave 1**

- [x] 01-01-PLAN.md — Pre-gate release v0.11.0: bump PR, owner-gated cut + tag, notarized build, daemon install, doctor proof (D-05)

**Wave 2** *(blocked on Wave 1 completion)*

- [x] 01-02-PLAN.md — Card 1a: conftest locks run_osascript/body_file/tracked_run at runtime; shortcuts qualified; doctor tests off live pgrep
- [x] 01-03-PLAN.md — Card 9: backstop ≥ host-cap tripwire over every osascript call site; `_DEDUPE` backstop 900 s; landed

**Wave 3** *(blocked on Wave 2 completion)*

- [x] 01-04-PLAN.md — Card 1b: every adapter + doctor reach the seam qualified; tripwire widened to adapters/*.py + doctor.py; card 1 landed
- [x] 01-05-PLAN.md — Card 4: `recoverable()` owns the dry-run read; v0.11.0 byte-identity baseline; check_batch text; PR open

**Wave 4** *(blocked on Wave 3 completion)*

- [x] 01-06-PLAN.md — Card 7: EventKit cluster to `eventkit.py`; runtime = 11-name native door; landed
- [x] 01-07-PLAN.md — Card 3: shared `tests/envelope.py` fixture in both shapes; HEADER_FINGERPRINT coverage test; landed

**Wave 5** *(blocked on Wave 4 completion)*

- [x] 01-08-PLAN.md — Device session: card 7 EventKit proof; card 4 scratch-mailbox verification with the watchdog; card 4 merged

**Wave 6** *(blocked on Wave 5 completion)*

- [x] 01-09-PLAN.md — Card 5: `tiers.py` + `notices.py`; doctor's server reach-in removed; layering test; landed

**Wave 7** *(blocked on Wave 6 completion)*

- [x] 01-10-PLAN.md — Dev-build daemon check after card 5 (D-06)

**Wave 8** *(blocked on Wave 7 completion)*

- [x] 01-11-PLAN.md — Card 2a: one `_tool` registration record; audit verbs from the record; `_audit_op` removed

**Wave 9** *(blocked on Wave 8 completion)*

- [x] 01-12-PLAN.md — Card 2b: adapter/permission/notice facts on the record; registry becomes the one outbound ledger

**Wave 10** *(blocked on Wave 9 completion)*

- [x] 01-13-PLAN.md — Card 2c: D-01/D-02 dry-run defaults, D-04 fail-closed registry test, CHANGELOG; card 2 landed

**Wave 11** *(blocked on Wave 10 completion)*

- [x] 01-14-PLAN.md — Dev-build daemon check after card 2; landing order recorded; spike branches and worktrees deleted (D-09)

### Phase 2: Gate Close — Fail-Closed Suite and Device Sweep

**Goal**: The suite tells the truth in every deployment shape — read-only, unit, and on-device — so the adapter phases can trust it.
**Depends on**: Phase 1
**Requirements**: GATE-07, GATE-11, GATE-12
**Success Criteria** (what must be TRUE):

  1. `MACOS_APPS_READ_ONLY=1 uv run pytest` is green (12 failures on `develop` today) — a read-only deployment's tests prove gated-off tools are absent, not registered-and-erroring.
  2. `uv run pytest` runs no live `pgrep`/`ps` against the dev machine: doctor's 17 process-probe tests go through the locked `tracked_run` seam.
  3. `uv run pytest -m integration` is green on the current macOS against a daemon rebuilt and reinstalled from the gate, and `uv run ruff check .` plus `uv run ruff format --check .` pass.

**Plans**: 6/6 plans executed in 4 waves

Plans:
**Wave 1**

- [x] 02-01-PLAN.md — GATE-07: fact tests read `registry.TOOLS`, call tests skip read-only by one marker, CI read-only step (D-01, D-02)
- [x] 02-02-PLAN.md — GATE-11: `doctor._process_name` through `tracked_run`, AST tripwire, Popen-spy proof at 0
- [x] 02-03-PLAN.md — D-04: integration Mail writes use 2 marker mails only; `inbox_messages` fails loud

**Wave 2** *(blocked on Wave 1 completion)*

- [x] 02-04-PLAN.md — Device prep: dev-build daemon from `develop`, watchdog check, seed the 2 marker mails (D-03, D-04)

**Wave 3** *(blocked on Wave 2 completion)*

- [x] 02-05-PLAN.md — GATE-12: full device sweep, findings (fix / issue + strict xfail / record), final green run (D-05..D-08)

**Wave 4** *(blocked on Wave 3 completion)*

- [x] 02-06-PLAN.md — v0.12.0 release, owner-approved one-way cut, `doctor()` proof (D-09)

### Phase 02.1: Mail Fixes — Batch Moves Fit Their Timeout, Drafts Pick Their Account (INSERTED)

**Goal**: Mail's existing write tools keep their documented promises on a large, real mailbox: a batch within the cap finishes and always leaves a receipt, and a draft carries the sender the caller chose. Email work comes before any feature phase (owner, 2026-09-24).
**Depends on**: Phase 2
**Requirements**: MAIL-01, MAIL-02, MAIL-03, MAIL-04
**Success Criteria** (what must be TRUE):

  1. On an IMAP mailbox with 9k+ messages, a 25-message `move_mail` and `trash_mail` finish inside their host timeout, and so do their dry runs. The host timeout of `_MOVE`, `_TRASH` and every `_PRESENT` call (the move and trash previews and the status read) scales with the batch size, and each script's `with timeout` backstop stays ≥ its host cap (the Phase 1 tripwire). `mail_undo` of a 25-message move receipt also finishes. Verified on device with the Mail watchdog running.
  2. A host timeout inside `recoverable()` still leaves a receipt: the audit gets a `done` record with the unfinished ids marked `unknown`, and the error names the receipt and the two safe next steps — re-run the same batch (moved ids report `not-in-source`) or `mail_undo(<receipt>)` — never the generic "dismiss any stuck prompt" text.
  3. `create_draft(..., from_address=<a non-default account's address>)` opens a draft with that From address, checked on device. The locator reports `from` (the requested address, or "(Mail default account)"). The docstring states that a new draft is unthreaded and sends replies to `mail_reply`.
  4. On a Mac with more than one account, `mail_reply` keeps the receiving account and the thread headers — checked on device and recorded in `docs/mail-applescript-facts.md`.
  5. A device probe runs first and settles what Mail does with a `from_address` that no account owns: reject it, fall back to the default, or keep a bare From header. The finding goes into `docs/mail-applescript-facts.md`. If Mail does not reject it, `send_mail` and `create_draft` refuse an unowned address before any native write, and `send_mail`'s dry run still makes no native call.

**Plans**: 8/8 plans complete in 7 waves

Plans:
**Wave 1**

- [x] 02.1-01-PLAN.md — MAIL-02: a timeout inside `recoverable()` leaves an all-`unknown` receipt; `undo_plan` replays `unknown` (D-06, D-07)
- [x] 02.1-02-PLAN.md — MAIL-03/04: fail-closed owned-address read, unowned `from_address` refused before any native write, `create_draft(from_address)`; #230 cap 120 s (D-08..D-13)

**Wave 2** *(blocked on Wave 1 completion)*

- [x] 02.1-03-PLAN.md — MAIL-01: by-ID `_MOVE` (bulk read + `«class mssg» id n`), scaled caps, GATE-10 resolves call-shaped caps, every-copy rule (D-01..D-03)

**Wave 3** *(blocked on Wave 2 completion)*

- [x] 02.1-04-PLAN.md — MAIL-01: `_PRESENT` one bulk read with a scaled cap, baseline re-pinned, by-ID `_TRASH` (D-01, D-04, D-05)

**Wave 4** *(blocked on Wave 3 completion)*

- [x] 02.1-05-PLAN.md — Device: 25-message move/trash/undo and dry runs on Fiction 9.5k/49.5k inside their caps; match and caps decision (D-15)

**Wave 5** *(blocked on Wave 4 completion)*

- [x] 02.1-06-PLAN.md — Device: owned sender, unowned refusal, reply identity; Mail integration sweep; #230 five runs (D-13, D-14, D-16)

**Wave 6** *(blocked on Wave 5 completion)*

- [x] 02.1-07-PLAN.md — Facts doc entries, CHANGELOG, #230 xfail by device result; close #206/#208 (D-18)

**Wave 7** *(blocked on Wave 6 completion)*

- [x] 02.1-08-PLAN.md — v0.13.0 release, owner-approved one-way cut, `doctor()` proof (D-17)

### Phase 3: EventKit Depth — Calendar Alarms & Recurrence, Reminders CRUD & Subtasks

**Goal**: The one native plane Calendar and Reminders share reaches Mail-level completeness — alarms and real recurrence on events, deletion, lists and subtasks on reminders. The two Mail sweep findings carried over from Phase 02.1 (#229, #230) are settled first — email before features.
**Depends on**: Phase 02.1
**Requirements**: CAL-01, CAL-02, CAL-03, CAL-04, REM-01, REM-02, REM-03, REM-04, REM-06, MAIL-05, MAIL-06
**Success Criteria** (what must be TRUE):

  1. Creating or updating an event with a minutes-before alarm list lands `EKAlarm`s that verify-after-write reads back; an all-day event and a recurring all-day event created in a non-UTC timezone fire on the correct day on device, probed before the code is written rather than fixed after.
  2. A recurring event created with `BYDAY` (including monthly ordinals), `BYMONTHDAY` or `BYMONTH` reads back six months of occurrences matching RFC 5545 expansion; a shape EventKit cannot express is rejected loudly with a typed error naming the shape, never silently saved.
  3. `delete_reminder(id)` defaults `dry_run=True`, logs its own audit verb, and its verify-after-write read confirms the reminder is gone on device — the same contract as `delete_event`.
  4. A reminder list can be created and the new list appears in the adapter's list read.
  5. Subtasks and tags ship read-only from the Reminders sqlite store, joined to EventKit by id and schema-fingerprinted: `reminders()` Pointers carry `tags` and `parent` when the store has them, an unreadable store degrades loudly with a `coverage` flag, and the write gap is named in the tool docstrings. Spike 002 (2026-09-28) settled it: `EKReminder.parentReminder` is not public API, so there is no subtask or tag write. No private-API write in any outcome.
  6. `events()` and `reminders()` Pointers carry the owning calendar or list id in `folder` — the same container token `free_busy(calendars=…)` and the write tools already take; a unit test on `_event_pointer` and `_reminder_pointer` with a fake `calendar()` passes, and a caller filters by calendar without the per-calendar `free_busy` workaround (#207).
  7. `rollback()`'s unverified delete of a windowless outgoing message has a decided handling (#229): a device probe settles whether a retry, a different mitigation or a documented caller contract fits; the chosen handling ships, an outbound call that leaves a message behind says so loudly, and the #229 xfail is removed or its reason names the decision. Verified on device with the Mail watchdog running.
  8. The reply quote's read of the original is decided by the five dedicated device runs (#230), with the newest inbox message in an account a probe may target: 5 of 5 passing removes the non-strict xfail; any failure ships a mitigation (a longer cap for this one read, or a caller note in the tool docstring) and a `docs/mail-applescript-facts.md` entry that separates a transient event-queue stall from the permanent wedge (§9b).

**Plans**: 10/10 plans complete in 10 waves

Plans:
**Wave 1**
- [x] 03-01-PLAN.md — Device probes first: list save on the default source, reminder BY* round trip, spike 008 alarm harness on Google (D-23)

**Wave 2** *(blocked on Wave 1 completion)*
- [x] 03-02-PLAN.md — Container ids in `Pointer.folder` for events and reminders (#207) and `create_reminder_list` (#92)

**Wave 3** *(blocked on Wave 2 completion)*
- [x] 03-03-PLAN.md — BY* recurrence: parse, validate, 9-argument build, part-by-part verify, reminder BY* (#90)

**Wave 4** *(blocked on Wave 3 completion)*
- [x] 03-04-PLAN.md — DTSTART membership note and six-month RFC 5545 expansion test; python-dateutil dev-only after owner verify (#90)

**Wave 5** *(blocked on Wave 4 completion)*
- [x] 03-05-PLAN.md — Event alarms: minutes before the start, all-day counted from local midnight, at most 5, tri-state on update (#89)

**Wave 6** *(blocked on Wave 5 completion)*
- [x] 03-06-PLAN.md — Tags and parent links read-only from the Reminders sqlite store; `coverage` when the store is unreadable (#91)

**Wave 7** *(blocked on Wave 6 completion)*
- [x] 03-07-PLAN.md — `delete_reminder` with dry-run default, gone-check and the subtask guard (#92)

**Wave 8** *(blocked on Wave 7 completion)*
- [x] 03-08-PLAN.md — Parent-aware `complete_reminder`; gone-check added to `delete_event`

**Wave 9** *(blocked on Wave 8 completion)*
- [x] 03-09-PLAN.md — Device sweep on iCloud and Google; owner builds the cascade fixture in Reminders.app

**Wave 10** *(blocked on Wave 9 completion)*
- [x] 03-10-PLAN.md — Cascade proof on the fixture; MAIL-05/06 confirmed from the record; issues #89/#90/#91/#92/#207 closed

### Phase 03.1: Bug Fixes — Device-Report Findings Before Any Feature (INSERTED)

**Goal**: Every open bug is fixed or settled on device before the next feature phase: the findings of the Intel iMac device report (PR #332), the #317 fix that is not yet proven through the daemon, and the audit record that cannot tell a preview from a write (#222). Bugs and errors come before any feature (owner, 2026-10-11).
**Depends on**: Phase 3
**Requirements**: FIX-01, FIX-02, FIX-03, FIX-04, FIX-05, FIX-06
**Success Criteria** (what must be TRUE):

  1. Every audit record carries `dry_run: true|false`, resolved from the tool's signature default when the caller omits it, and a `caller` field. A test calls a write tool without `dry_run` and its record states `dry_run: true` (#222).
  2. On the Intel iMac, `contacts("an")` answers, or fails with an error that names the real cause. The cause is found first: narrow-query timing, the same `whose` scan in Script Editor, and the state of Contacts. The fix follows the measured cause: a bulk read that runs the `whose` scan once, a contacts-specific host timeout whose script backstop stays at or above the host cap, or an error text that names the cause. The SQLite plane of #95 stays v2 (#334).
  3. On the Intel iMac, `notes_all` returns the count Notes.app shows outside Recently Deleted. A count with the tool's own SQLite filter settles it; if the filter drops a live note, the filter is fixed (#335).
  4. On the Intel iMac, every account in `mail_overview` has a name, or a label that says why it has none. The cause of the raw UUID is recorded (#336).
  5. A `.app` built from `develop` at the end of the phase runs as the daemon on the Intel iMac (`doctor().build` names that commit). Through it, `doctor(request=True)` with Photos quit reports the photos surface ok (#317, #337), and criteria 2–4 hold.
  6. The Intel iMac device report carries its three corrections, landed by a records PR, and the iMac's firmware and security detail is gone from every tracked file (#333).

**Plans**: 7/7 plans complete

Plans:
**Wave 1**
- [x] 03.1-01-PLAN.md — iMac probe first: Contacts, Notes and Mail measured through the 0.14.3 daemon and outside it; every issue gets a mechanical route (D-07..D-11)
- [x] 03.1-02-PLAN.md — Every audit record carries `dry_run` and `caller`; the shim forwards the real client identity (D-01..D-06, #222)
- [x] 03.1-03-PLAN.md — Device-report corrections and the firmware-detail scrub: one records PR, one docs PR (D-15, D-16, #333)

**Wave 2** *(blocked on Wave 1 completion)*
- [x] 03.1-04-PLAN.md — Contacts fix by the measured route: bulk read, contacts host cap, or an error that names the cause (D-09, #334)
- [x] 03.1-05-PLAN.md — Notes count settled on device; the filter changes only if it drops a live note (D-10, #335)
- [x] 03.1-06-PLAN.md — `mail_overview` labels an account Mail does not list; one bounded map re-read for a stale map (D-11, #336)

**Wave 3** *(blocked on Wave 2 completion)*
- [x] 03.1-07-PLAN.md — Build from `develop`, draft-release courier, iMac install, device proofs; closes #317, #337, #334, #335, #336 (D-12..D-14)

### Phase 4: Notes & Photos — Settle the Mechanism, Then Ship the Read Plane

**Goal**: The two adapters whose mechanism is still open are settled on device before any feature code; what survives the probe ships as a bounded read plane, what does not ships as a documented gap.
**Depends on**: Phase 03.1
**Requirements**: NOTE-01, NOTE-02, PHO-01, PHO-02, PHO-03, PHO-04
**Success Criteria** (what must be TRUE):

  1. `uv add osxphotos` is run on the deployment target as the phase's first task and the resolver's actual output decides the plane — osxphotos adopted and the stale pyproject "deferred: pyobjc conflict" note corrected, or PhotoKit via PyObjC taken as the fallback with the conflict quoted in the decision.
  2. Albums list as Pointers and a photo's metadata reads back bounded by id (dates, location, persons, EXIF subset) — no thumbnails, no inline image bytes, no full library dumps.
  3. Exporting a photo by id writes the file to an allowlisted destination directory under the write-to-disk discipline, and the exported file opens as the expected image.
  4. A written decision on Notes semantic search lands before any indexing code exists — embedding model, chunking, index build and refresh policy, size cap, and the optional-extra boundary — and "not adopted, here is why" closes the requirement legitimately.
  5. If adopted, `notes_semantic(query)` returns Pointers from a lazily built, size-capped sidecar in the server's state dir (same shape as the Mail FTS sidecar), available only when the `[semantic]` extra is installed, and a plain `uv sync` pulls no ML dependency.

**Plans**: 6/6 plans complete

Plans:
**Wave 1**
- [x] 04-01-PLAN.md — Photos mechanism gate on device: `uv add osxphotos`, the thin-dylib build fix, a signed build; inside the bundle `PhotosDB()` opens and a throwaway photo reads back by id and exports (D-01..D-03, D-15, PHO-01, #96)
- [x] 04-02-PLAN.md — `adapters/mail_files.py` becomes the shared `macos_apps_mcp/files.py`: per-caller size cap, Mail keeps its wording and 25 MiB cap, one device save and export with the watchdog (D-11)
- [x] 04-03-PLAN.md — NOTE-01 closes as "not adopted" in a decision doc committed first; `notes()` gains in-memory FTS5 body search and the `read_result` envelope; NOTE-02 guard test; closes #93 (D-12..D-14)

**Wave 2** *(blocked on Wave 1 completion)*
- [x] 04-04-PLAN.md — Photos read plane on osxphotos: `runtime.photos_db()` fail-closed seam, `photo_info` whitelist, `photos()` rewired to the uuid id with the old id form as alias, `photo_albums`; Photos leaves the Automation probe (D-04..D-07, PHO-02, PHO-03)

**Wave 3** *(blocked on Wave 2 completion)*
- [x] 04-05-PLAN.md — `export_photo`: the edited still into an allowlisted directory, `absent` for iCloud-only files, video refused, Live Photo motion skipped, download options pinned off by test (D-08..D-11, PHO-04)

**Wave 4** *(blocked on Wave 3 completion)*
- [x] 04-06-PLAN.md — Device proof through the installed daemon after an owner install decision: search, albums, info and export verified; one owner sitting removes the throwaway photos; closes #96 (PHO-01..PHO-04)

### Phase 04.1: Bug Fixes — Phase 4 Follow-ups Before Any Feature (INSERTED)

**Goal**: Every bug the Phase 4 reviews left open is fixed before the next feature phase: the build installs the project with an unpinned, unhashed hatchling (#373); `_guard` lets `FileExistsError` and `mkdir` `OSError` from the files module through untyped (#383); ruff still targets py311 after the D-16 floor (#384); a killed `export_photo` leaves a hidden photo copy, and a cleanup error after publish replaces the written result (#387). Bugs and errors come before any feature (owner, 2026-10-11).
**Requirements**: FIX-07, FIX-08, FIX-09, FIX-10
**Depends on:** Phase 4
**Success Criteria** (what must be TRUE):

  1. `scripts/build_app.sh` installs the bundled `macos_apps_mcp` package from a wheel built in a hash-pinned build environment; hatchling and its build dependencies never come fresh and unhashed from PyPI, and the `--no-deps` install and the D-16 export guard stay (#373).
  2. A `FileExistsError` from `files.target_path` and an `OSError` from the `mkdir` in `files.resolve_dest` reach the client as a typed tool error with an error kind and the agent-directed text, for `save_mail_attachment`, `export_mail` and `export_photo` (#383).
  3. `[tool.ruff] target-version` is `py312` and the UP047 rewrites land with the suite and ruff green (#384).
  4. A killed `export_photo` (SIGTERM, orphan `_exit`, SIGKILL) leaves no hidden staging copy that a later call does not remove, only dead-pid staging directories are ever removed, and a cleanup error after a successful publish does not replace the written result (#387).

**Plans:** 5/5 plans complete

Plans:
**Wave 1**
- [x] 04.1-01-PLAN.md — ruff targets py312 (D-16): the five generics move to PEP 695 form, a drift-guard test ties the ruff target to `requires-python` (FIX-09, #384)

**Wave 2** *(blocked on Wave 1 completion)*
- [x] 04.1-02-PLAN.md — `exists_refusal` and the `resolve_dest` mkdir failure raise `WriteRefused`, `_guard` unchanged; client-level and tool-level tests for `export_photo`, `save_mail_attachment` and `export_mail` (FIX-08, #383)

**Wave 3** *(blocked on Wave 2 completion)*
- [x] 04.1-03-PLAN.md — the staging name carries the pid, a dead-pid sweep runs on entry, a cleanup error is logged and never raised (FIX-10, #387)

**Wave 4** *(blocked on Wave 3 completion)*
- [x] 04.1-04-PLAN.md — a hash-locked `build` group in `uv.lock`; `build_app.sh` builds the wheel with `uv build --require-hashes` and installs it with `--no-deps`; two negative probes and one unsigned build prove it (FIX-07, #373)

**Gap closure** *(UAT gap G-04.1-3)*
- [x] 04.1-05-PLAN.md — the Photos device-test fixture builds its `POSIX file` list outside the Photos tell block, so the import path runs and the FIX-08 `WriteRefused` assertion is proven on device; the owner removes the test photo (FIX-08, #383)

**Cross-cutting constraints:**
- The change is on origin/develop: the PR merged with the required `check` job green

### Phase 5: Operator Control Plane — Adapter Toggles and the Localhost Dashboard

**Goal**: An operator who wants Mail but not Photos gets exactly that, and can see the server's grants, usage, audit trail and recoverable backups without reading JSONL by hand.
**Depends on**: Phase 4
**Requirements**: PLAT-01, PLAT-02
**Success Criteria** (what must be TRUE):

  1. A config setting read at daemon start enables and disables adapters per app; a disabled adapter's tools are absent from the tool list — never registered-and-erroring — and `doctor` reports the active adapter set.
  2. A dashboard served by the daemon shows grants and `doctor` output, `usage`, the audit trail, and browsable recoverable-plane backups (recovery/history), rendered without an SPA framework.
  3. The dashboard exposes the adapter toggles, and a toggle changed there is reflected by `doctor` and by tool presence after the daemon restarts.
  4. The dashboard answers on loopback only — a non-loopback bind is refused — so nothing is exposed beyond the machine.

**Plans**: 9/9 plans complete

Plans:
**Wave 1**
- [x] 05-01-PLAN.md — Adapter deny-list gate read at daemon start, doctor adapter keys, no probe or prompt for an OFF adapter (PLAT-01)
- [x] 05-02-PLAN.md — Loopback dashboard transport, request Guard and the Usage page; merges after 05-08 (PLAT-02)
- [x] 05-08-PLAN.md — Declare starlette and bump to 0.15.0, in wave 1 beside 05-02 (PLAT-02)

**Wave 2** *(blocked on Wave 1 completion)*
- [x] 05-03-PLAN.md — Adapter switches, restart and Discard on the dashboard (PLAT-01, PLAT-02)

**Wave 3** *(blocked on Wave 2 completion)*
- [x] 05-09-PLAN.md — Page key: every dashboard request needs the key; `macos-apps-mcp dashboard` opens the link (PLAT-02, D-19)

**Wave 4** *(blocked on Wave 3 completion)*
- [x] 05-04-PLAN.md — Write list, write detail and read-only recovery with the undo prompt (PLAT-02)

**Wave 5** *(blocked on Wave 4 completion)*
- [x] 05-05-PLAN.md — Health, Backups and the dashboard docs (PLAT-02)

**Wave 6** *(blocked on Wave 5 completion)*
- [x] 05-06-PLAN.md — Release 0.15.0: owner-approved one-way cut, notarized build, install, doctor proof (D-18)

**Wave 7** *(blocked on Wave 6 completion)*
- [x] 05-07-PLAN.md — Device proof on the installed release: Photos off and back on from the dashboard (D-18)

**Cross-cutting constraints:**
- The change is on origin/develop: the PR rebase-merged with the required `check` job green, and its body says `Part of #126` with no closing keyword

**UI hint**: yes

### Phase 05.1: Bug fixes — dashboard follow-ups (#427, #428, #430) (INSERTED)

**Goal**: Every bug the Phase 5 reviews left open is fixed before the next feature phase: the write-detail and recovery pages show raw `imap://` account UUIDs instead of the account name (#427); the UI review's accessibility and state findings — focus ring, contrast, bare refusals — are open (#428); the close review's deferred findings — test TCC isolation, dashboard-record rendering, `serve()` resilience to a dashboard build failure, duplicated adapter-name sets — are open (#430). Bugs and errors come before any feature (owner, 2026-10-11).
**Requirements**: FIX-11, FIX-12, FIX-13
**Depends on:** Phase 5
**Success Criteria** (what must be TRUE):

  1. On the write detail and recovery pages a Mail mailbox shows as the account's name or address plus the decoded folder name (`Personal › INBOX`), in the batch title, the `from` sources, the destination, the target rows and the undone banner; the `imap://` URL stays internal, the name comes from the Mail adapter's process-local account cache with no native call per page load (after a daemon restart the raw URL shows until the first Mail tool call fills the cache — researcher default O1, no persisted map; the owner confirms at verify-work), every value is escaped and an unknown account falls back to the raw URL (#427).
  2. The dashboard passes the Phase 5 UI review's actionable findings: a visible `--color-primary` focus ring; measured contrast of at least 4.5:1 for text and 3:1 for UI glyphs on the faint, success, outbound and orange tokens in light mode; refused toggles rendered in the page frame with a banner and a way back, the Restart form locked with the switches; `aria-hidden` banner glyphs, a switch label that names adapter and state, a `<nav>` landmark with a skip link, token font sizes, 44px targets and reachable System pages on phone — inside the CSP, the sketch copy and escaping (#428).
  3. The Phase 5 close review's deferred findings are closed: no unit test opens the developer's TCC databases; a dashboard toggle or restart record renders as an operator action without a `dry_run` row or model chip; a dashboard build failure leaves MCP serving with `dashboard_state` saying why; a failed audit write of a dashboard action is visible to the operator on the next page; the adapter-name set and `_version` have one home, no cross-module underscore imports in `dashboard/`, `doctor` names the dashboard URL only when a page can answer, and the deny-list is read once (#430).

**Plans:** 7/7 plans complete

Plans:
**Wave 1**
- [x] 05.1-01-PLAN.md — `serve()` keeps MCP up when the dashboard cannot be built and `doctor` names no URL a page cannot answer; the suite never opens the real TCC databases; the deny-list is read once (FIX-13: WR-05, IN-04, WR-01, IN-05, #430)
- [x] 05.1-02-PLAN.md — one home each for `doctor.version` and `registry.adapter_names()` (FIX-13: IN-02, #430)
- [x] 05.1-03-PLAN.md — measured contrast tokens, a solid primary focus ring, type tokens, a preview that dims without opacity, reduced motion (FIX-12 part 1, #428)

**Wave 2** *(blocked on Wave 1 completion)*
- [x] 05.1-04-PLAN.md — `dashboard/` modules use only public names of other modules, held by an AST test (FIX-13: IN-03, #430)

**Wave 3** *(blocked on Wave 2 completion)*
- [x] 05.1-05-PLAN.md — Mail mailboxes render as `Account › folder` from the process-local account cache, escaped, with the raw URL as fallback (FIX-11, closes #427)

**Wave 4** *(blocked on Wave 3 completion)*
- [x] 05.1-06-PLAN.md — refusals inside the page frame, Restart locked with the switches, a switch label with state, hidden banner glyphs, skip link and nav landmark, 44px targets and System pages first on a phone (FIX-12 part 2, closes #428)

**Wave 5** *(blocked on Wave 4 completion)*
- [x] 05.1-07-PLAN.md — a lost audit record shows on the next page; dashboard records render as operator actions (FIX-13: WR-06, WR-03, closes #430)

**Cross-cutting constraints:**
- The change is on origin/develop: the PR rebase-merged with the required `check` job green, and its body says `Part of #430` with no closing keyword

### Phase 05.4: Migration — mcp 2 and fastmcp 4 (#470) (INSERTED)

**Goal**: The server runs on MCP 2 and FastMCP 4 (#470). MCP reports a dead stream; application middleware warns that an interrupted tool may have completed. The UDS transport has no read deadline and uses httpx2. Caller identity, protocol eras, audit and notices retain their behavior.

Both bundle slices pass the stream smoke. MCP 2 requires bundled cryptography; the Intel compatibility exception and open advisories remain documented. Migration precedes remaining bug work, by the owner's 2026-11-03 instruction.
**Requirements**: MIG-01
**Depends on:** Phase 05.1; the existing 05.2 implementation is merged. Migration precedes remaining bug work (owner, 2026-11-03).
**Context:** [05.4-CONTEXT.md](phases/05.4-mcp-2-fastmcp-4-migration/05.4-CONTEXT.md)
**Plans:** 2 implementation plans merged in [PR #550](https://github.com/elfensky/macos-apps-mcp/pull/550) and [PR #561](https://github.com/elfensky/macos-apps-mcp/pull/561). Signed arm64 installation, Mail recovery, and bounded reads passed at 7bc8607. [Notarization and physical Intel installation](overnight/2026-11-04-notarization-intel-acceptance.md) also passed with both protocol eras and bounded native reads. On build `3dd93b2`, the read-only device suite passed, and a real frontend survived a daemon restart and an outage ([UAT](phases/05.4-mcp-2-fastmcp-4-migration/05.4-UAT.md)). [Verification](phases/05.4-mcp-2-fastmcp-4-migration/05.4-VERIFICATION.md): passed, 2026-11-06.
The public release is not a criterion of this phase. Release 0.16.0 follows the Phase 05.2 reply acceptance (owner, 2026-11-06).

Plans:
- [x] [05.4-01-PLAN.md](phases/05.4-mcp-2-fastmcp-4-migration/05.4-01-PLAN.md) — supported SDK migration, transport regression coverage and architecture updates; merged 2026-11-03
- [x] [05.4-02-PLAN.md](phases/05.4-mcp-2-fastmcp-4-migration/05.4-02-PLAN.md) — public proxy policy preserves discovery errors and explicit recovery; merged 2026-11-04

Failed discovery returns connection errors instead of false missing-tool answers or successful empty lists.
Synthetic tests cover both protocol eras and exactly one execution after an explicit new call.
A real frontend gets a connection error during a daemon outage, and the next call after the restart answers normally. The November 1 incident did not occur on MCP 2. The clipboard observation of #543 is #589 in Phase 05.2.

### Phase 05.2: Bug fixes — every open bug before Phase 6 (#455, #399, #348) (INSERTED)

**Goal**: Every open bug is fixed before the next feature phase: on macOS 27 no readable TCC database holds the AppleEvents grants, so the Health page shows every Automation adapter as "Could not be read" and `doctor(request=False)` reports Automation as unprobed, while System Settings shows the grants ON (#455); `export_mail` refuses a later id whose file already exists, and the result hides the files already written for the earlier ids, so a retry writes duplicates (#399); `mail_reply` and `reply_all` drafts overwrite Mail's native quote with a plain-text one — `> ` prefixes, a long attribution date, lost formatting and inline images, a truncated original (#348); the doctor size test fails when the test process has 5-digit PIDs, because it does not pin `responsible_process` (#464); `reply_all`'s dry-run preview lists the original's header, not the reply's recipients (#516, found at the 05.2-07 device sitting). Bugs and errors come before any feature (owner, 2026-10-11).
**Requirements**: FIX-14, FIX-15, FIX-16, FIX-17, FIX-18, FIX-26
**Depends on:** Phase 05.1
**Success Criteria** (what must be TRUE):

  1. On macOS 27, where no readable TCC database holds AppleEvents rows, the Health page and `doctor(request=False)` give each Automation adapter's grant from a live, non-prompting check — granted, denied, or not asked yet — and both give the same answer; a target app that is not running shows that its state cannot be told until the app runs; the check sends no Apple Event, shows no prompt (D-14) and runs through `runtime.run_native()`; unit tests pin `0`, `-1743`, `-1744`, `-600` and an unexpected return at the native seam; a device check from the installed daemon shows the bundle's own grants on the Health page (#455).
  2. `export_mail` never hides a written file: a collision on a later id either refuses the whole batch before the first write, or every id reports its own status (`written` / `exists` / `absent`) and the call returns the files it wrote, so a retry writes no duplicate; a unit test covers the later-id collision (#399).
  3. A `mail_reply` or `reply_all` reply keeps Mail's native quote (quote bar, Mail's attribution line, formatting, inline images, the whole original) with the reply text ahead of it, on a route settled by a device probe recorded in `docs/mail-applescript-facts.md` — (a) the reply text pasted on top of Mail's untouched native reply through the Accessibility API, tested first; (b) a self-built styled HTML quote only if (a) fails. The plain-text `> ` quote is removed (owner verdict, 2026-10-27). When the route cannot run, the tool refuses, leaves no draft and sends nothing, and names the setting; `doctor()` and the Health page report the route's permission. The resulting draft and one delivered `reply_all` are inspected on device (#348).
  4. `test_report_stays_under_token_budget` pins `responsible_process` to two 5-digit PIDs and the worst-case report stays under the budget (shortened report, or a restated budget with its reason), so the test passes whatever PIDs the test process has (#464).
  5. `reply_all(dry_run=True)` previews the reply's own recipients — `to` the original's sender (Reply-To when present), `cc` the original's to + cc minus every address of the sending account (read as the account that holds the original: the dry run builds no reply, so Mail's own pick of the sending account cannot be read; an original in one account addressed to another account's alias can preview that alias in cc — 2026-11-01, 05.2-15) — so a wrong recipient is visible before anything leaves; the dry run builds no outgoing message; a unit test pins an original addressed to the account itself (#516).
  6. When the paste check of `mail_reply` or `reply_all` fails because the clipboard changed during the call, the refusal says so and asks the user not to copy while a reply runs; nothing is sent and no draft stays (#589, moved from #543 by the owner, 2026-11-06).

Release 0.16.0 follows this phase's reply acceptance. It also ships the MCP 2 migration of Phase 05.4 (owner, 2026-11-06).

**Plans:** 20/20 plans complete; the 05.2-20 device acceptance passed on build `13417ee` (2026-11-19); #348, #516 and #589 are closed; the window-check refusal seen at the sitting is #607

Plans:
**Wave 1**
- [x] 05.2-01-PLAN.md — `test_report_stays_under_token_budget` pins `responsible_process` to two 5-digit PIDs and restates the budget to `< 7500` with its reason (FIX-17, closes #464)

**Wave 2** *(blocked on Wave 1 completion)*
- [x] 05.2-02-PLAN.md — `export_mail` checks every target path before the first write, refuses the batch on any collision with nothing written, creates files exclusively and names the files already written on a late failure (FIX-15, closes #399)
- [x] 05.2-03-PLAN.md — `runtime.automation_permission` wraps `AEDeterminePermissionToAutomateTarget` through `run_native`; `doctor(request=False)` reports each Automation adapter as granted, denied, not asked, not running or probe error; the seam is locked in conftest with a shared fake (FIX-14 part 1, #455)
- [x] 05.2-05-PLAN.md — owner sitting: the draft-only reply-quote probe decides the FIX-16 route and the facts entry; the FIX-14 revoke pre-check settles the `-1743`/`-1744` wording (FIX-16, FIX-14; #348, #455)

**Wave 3** *(blocked on Wave 2 completion)*
- [x] 05.2-04-PLAN.md — the Health page shows the live Automation grants first, a grey "cannot be told until the app runs" row with no Settings button, the docs in `DAEMON.md`, and the O12 follow-up issue (FIX-14 part 2, #455)
- [x] 05.2-06-PLAN.md — reply drafts stop overwriting Mail's native quote on the proven route, or the hand-built quote takes Mail's attribution line with the whole original and honest docstrings (FIX-16, #348)

**Wave 4** *(blocked on Wave 3 completion)*
- [x] 05.2-07-PLAN.md — device acceptance on the rebuilt, reinstalled `.app`: Health and `doctor()` agree from the daemon's identity, the revoke test, the FIX-16 tools on real drafts; closes #455 and #348 with evidence or records the gaps (FIX-14, FIX-16)

**Gap closure** (from the 05.2-07 device sitting: the owner rejected the plain-text quote; #516)

**Gap Wave 1**
- [x] 05.2-08-PLAN.md — `reply_all(dry_run=True)` lists the reply's own `to`/`cc` (Reply-To or sender; the original's to + cc minus the account's addresses) and labels it as the computed reply set; the denied-Automation text stops asking for a restart (FIX-18, FIX-14; #516)
- [x] 05.2-09-PLAN.md — owner sitting, run as the installed bundle: route (a) first — an AX write at the caret (M1), then Cmd-V to Mail's process only from a borrowed, restored clipboard (M2), then System Events (M3) only with the owner's OK; route (b) only if all fail; the finding lands as facts §4e and four handoff lines (FIX-16, #348)

**Gap Wave 2** *(blocked on Gap Wave 1 completion)*
- [x] 05.2-10-PLAN.md — `runtime.accessibility_trusted()` and `runtime.compose_insert()` seams; `mail_reply` keeps Mail's native quote on the proven route, or refuses and discards the reply, leaving nothing (FIX-16, #348)

**Gap Wave 3** *(blocked on Gap Wave 2 completion)*
- [x] 05.2-11-PLAN.md — `reply_all` sends Mail's native reply-all only after the inserted text is confirmed, or refuses and sends nothing; the plain-text quote code and its tests are deleted (FIX-16, #348)
- [x] 05.2-12-PLAN.md — `doctor()` reports the Accessibility grant without a prompt; the Health page shows it in one row; DAEMON.md and the README say how to grant it (FIX-16, #348)

**Gap Wave 4** *(blocked on Gap Wave 3 completion)*
- [x] 05.2-13-PLAN.md — device acceptance on the rebuilt `.app`: an inspected `mail_reply` draft, one delivered `reply_all`, the refusals, the preview and the wording; closes #348 and #516 with evidence or records the gaps (FIX-16, FIX-18, FIX-14)

**Gap closure, round 2** (from the 05.2-13 device sitting, 2026-11-01: gaps G1-G4 and doctor's restart note; the two other observations are #543)

**Round 2 · Gap Wave 1**
- [x] 05.2-14-PLAN.md — the Accessibility grant is read live in a fresh child process on every call, Mail's pid comes from the kernel process table (libproc), and doctor's note says which permissions may need a restart (FIX-16, FIX-14; #348)
- [x] 05.2-15-PLAN.md — the reply-all preview reads the account's own addresses into a variable first, and the Drafts sweep accepts the reply's own signature between the text and the quote (FIX-18, FIX-16; #516, #348)

**Round 2 · Gap Wave 2** *(blocked on Round 2 · Gap Wave 1 completion)*
- [x] 05.2-16-PLAN.md — owner re-sitting on the rebuilt `.app`: the preview, the live Accessibility switch with one daemon pid, the false "Mail is not running" count, a signature account, the activation checks; closes #348 and #516 on evidence only (FIX-16, FIX-18, FIX-14)

**Gap closure, round 3** (from the failed 05.2-16 device acceptance, 2026-11-03: gaps G-05.2-2 to G-05.2-6, diagnosed 2026-11-14; and FIX-26, #589)

**Round 3 · Gap Wave 1**
- [x] 05.2-17-PLAN.md — the after-send sweep sets aside the delivered copy of the sent reply and names every `unproven` branch with a reason code; the clipboard-changed refusal text (FIX-26); the device probe compares the signature by its text and the clipboard by its `changeCount` change; the facts `Layout` row is corrected (FIX-16, FIX-26; #348, #589)

**Round 3 · Gap Wave 2** *(blocked on Round 3 · Gap Wave 1 completion)*
- [x] 05.2-18-PLAN.md — owner sitting on the rebuilt `.app`: one delivered `reply_all` with the corrected timing, the signature check by text, the clipboard checks, the two-display state, a FIX-26 refusal, and refusal-after-autosave when it occurs; the gaps close on device evidence or the owner's explicit answer (FIX-16, FIX-18, FIX-26; #348, #516, #589)

**Gap closure, round 4** (from the failed 05.2-18 device acceptance, 2026-11-18: G-05.2-2 with its cause located, G-05.2-5, G-05.2-6)

**Round 4 · Gap Wave 1**
- [x] 05.2-19-PLAN.md — the reply sweep ignores Mail's own inline-image marker in the quote (two forms, each a `span` with an id that starts with `cid:`), and an INBOX row counts as the delivered copy only with a `Received` header; the facts and the CHANGELOG state both rules (FIX-16; #348)

**Round 4 · Gap Wave 2** *(blocked on Round 4 · Gap Wave 1 completion)*
- [x] 05.2-20-PLAN.md — short owner sitting on the rebuilt `.app`: one delivered `reply_all` on the original that ends with an inline image, one refused `mail_reply`, the two-display state or the owner's answer; #348 closes on device evidence or the owner's explicit answer (FIX-16; #348)

### Phase 05.6: Bug fixes — Notes write safety and system folders in any language (#500, #501, #497, #471, #521, #540, #556) (INSERTED)

**Goal**: Notes writes preserve content or refuse before changing it. System-folder reads recognize supported languages, and the dashboard uses observed grants. Storage and bundled licence material satisfy the recorded acceptance checks.

- Notes updates and deletes refuse locked or shared notes. Updates refuse non-text content unless a device probe proves a complete backup route. The full HTML body is backed up before replacement. Backup failure stops the update; the result and audit name the backup path (#500).
- Notes reads exclude Recently Deleted through `ZFOLDERTYPE`, with translated names as the AppleScript fallback. Mail recognizes reviewed Trash, Junk, Sent and Archive names while preserving mailbox URLs (#501).
- Adapters shows the last completed Health report's grants and time. Before a report exists, TCC-only chips and a Health link remain. Explicit Full Disk Access and EventKit refusals override stale TCC rows. Rendering makes no native call and adds no wait state (#497, D-15).
- Both architecture site-packages trees and the final site-packages tree contain licence material or verified fallbacks. Missing material stops the build; signed-bundle inspection remains required (#471).
- After device proof, `delete_draft` uses a scoped path only for exactly one live index row or one Drafts row. Otherwise, the unified walk remains. Preview and audit share the lookup and exactly-one-match checks (#521).
- State and backup directories use owner-only POSIX permissions. New Mail backups use `0600`; existing files remain under their private parent without a mode sweep. Doctor reports unsafe storage and repairs (#540, D-22). New Notes backups remain part of the pending Notes implementation.
- Ambiguous Trash candidates need a distinct outcome before callers rely on a guessed destination (#556).

Bugs precede features (owner, 2026-10-11). The phase follows Phase 05.2 acceptance; independent implementation can proceed after migration.
**Requirements**: FIX-19, FIX-20, FIX-21, FIX-22, FIX-23, FIX-24, FIX-25
**Depends on:** Phase 05.2 acceptance before phase close. Probe-independent implementations proceed after the MCP migration.
**Plans:** 5 implementation plans executed; the probe plan (05.6-06) ran in reduced form on 2026-11-21 (owner decision: probes 1 and 6 unattended, probes 2, 3 and 4 dropped, probe 5 had no account); the code plans for #500 and #521 follow its verdicts; device acceptance stays open.

Plans:
- [x] [05.6-01-PLAN.md](phases/05.6-bug-fixes-notes-write-safety-and-system-folders-in-any-langu/05.6-01-PLAN.md) — private state and Mail backups (#540), merged in #552; installed state/socket and fresh Mail backup modes passed on arm64.
- [x] [05.6-02-PLAN.md](phases/05.6-bug-fixes-notes-write-safety-and-system-folders-in-any-langu/05.6-02-PLAN.md) — localized system-folder reads (#501), merged in #554; non-English device checks and real-index timing remain open.
- [x] [05.6-03-PLAN.md](phases/05.6-bug-fixes-notes-write-safety-and-system-folders-in-any-langu/05.6-03-PLAN.md) — verified bundled licence notices (#471), merged in #553; signed installed notice inspection passed on arm64 (133 distributions, 15 fallback users).

- [x] [05.6-04-PLAN.md](phases/05.6-bug-fixes-notes-write-safety-and-system-folders-in-any-langu/05.6-04-PLAN.md) — dated permission chips (#497), merged in #557; dated Health/Adapters snapshot checks passed on macOS 27; forced-refusal and in-flight device cases remain open.
- [x] [05.6-06-PLAN.md](phases/05.6-bug-fixes-notes-write-safety-and-system-folders-in-any-langu/05.6-06-PLAN.md) — owner probe sitting (D-23): Notes write safety on scratch notes, system folders in another language, the scoped Drafts query; the code plans for #500 and #521 follow its verdicts (D-24).

[Installed build evidence](overnight/2026-11-04-installed-acceptance.md) records the signed deployment and each acceptance limit.
[Mail recovery evidence](overnight/2026-11-04-mail-recovery-acceptance.md) records one successful self-addressed send, Trash move, and undo, including fresh backup modes and a 6.087-second call.
The English Trash route passed. Localized behavior and Gmail Trash persistence remain untested.

Remaining bug work precedes Phase 05.10: Notes write safety (#500), scoped draft deletion (#521), and ambiguous Trash candidates (#556).
#556 is implemented in draft [PR #559](https://github.com/elfensky/macos-apps-mcp/pull/559), branch fix/556-ambiguous-trash-selection. Independent review found no blocking code defect; parent corrections passed 3607 tests and CI at 872577e. The read-only arm64 inventory found no ambiguous candidate paths; all remote account roots had one candidate. The physical Intel inventory found three remote roots with one candidate each, one remote root without a candidate, and no ambiguity. Localized scratch trash/undo acceptance and applicable Gmail timing checks remain open. The plan is not counted as merged.
Device-dependent Notes and draft changes retain their recorded probe prerequisites. These implementation checkboxes do not complete the phase.

### Phase 05.12: Bug fixes — the app after an upgrade (#568) and two private advisories, and the 2026-11-06 review defects (#572–#581) (INSERTED)

**Goal**: Opening the app after an upgrade starts the new daemon, and the private security advisories GHSA-7772-4pjg-72m4 and GHSA-xjgg-xphw-h6fp are fixed. The ten defects that the 2026-11-06 codebase review confirmed are fixed (#572, #573, #574, #575, #576, #577, #578, #579, #580, #581).

- When the running daemon's version or build differs from the app's own, opening the app restarts the agent and waits for the socket. A restart never drops a tool call silently: connected clients get the existing uncertain-outcome answer (#568).
- The private advisories GHSA-7772-4pjg-72m4 and GHSA-xjgg-xphw-h6fp are fixed. Their details stay in the advisories until each fix is released.
- `doctor()` reports the version and the build that the daemon captured at its start, so the #568 comparison and the release proof read the running process (#574).
- An `update_event` or `update_reminder` call that omits `calendar` or `list_name` keeps the item where it is. The rule for the other omitted fields moves to Phase 05.10, and #572 stays open until then (owner, 2026-11-06). `update_event(recurrence='none')` on a repeating event is refused and names `delete_event(span='future-events')`; on a single event it stays a no-op (#572, #579; owner, 2026-11-06).
- A send that times out says that Mail may have sent the message, on every dispatch whose script holds a `send` (#573).
- `mail_undo` finds a receipt after the audit log rotates, a failed plan write stops the move, and a target that moved in part is replayed (#575, #578).
- `dedupe-mail --execute` runs its keeper check after a batch timeout (#577).
- `messages_search` finds a message whose text is only in `attributedBody` (#576).
- `doctor()` reads the process state in a comma-decimal locale (#580).
- The script guards cover every script in the package, the real send needs its opt-in, the default suite creates no real `EKEventStore`, and the tool layer has a dispatch test over `registry.TOOLS` (#581).
- Each AppleScript Mail tool works while Mail.app is closed, or refuses with a directive that names Mail. The scripts address Mail by its bundle id, so the name cannot resolve to Mail's Quick Look extension (#585).
- A reply is not refused only because another app took the focus during the window check, or the refusal names the check that failed and tells the person what to do (#607).
- The quote check of a reply does not take the account signature for Mail's quote (#609). After a paste that did not settle, a key that Mail runs late can paste only the call's own text, never the owner's clipboard: the reply insert never restores the clipboard (#610). The reply sweep strips HTML in linear time (#611).
- Owner decision 2026-12-01: #610 is built in this phase with the no-restore design (plan 12); no device measurement of the settle bound is needed. It supersedes the decision of 2026-11-21 that #610 leaves this phase until a bug report. Activation timing still counts as fine until a bug report, and the timing measurements of plan 01 were not run.
- The other parse steps of the reply sweep (text normalization, header parse, MIME parse) are bounded on crafted mail (#626, plan 11; found by the probe review of the #611 change on 2026-11-20).
- The reply flow does not normalize a crafted original without a bound before the paste (#632). No plan yet: it changes the same compose code as #607, #609 and #610 and is planned with plan 07, after the measurement sitting.

Bugs precede features (owner, 2026-10-11). The adversarial review of PR #566 found the first three; the owner put them in one phase before Phase 05.10 (2026-11-05). The codebase review of 2026-11-06 found #572 to #581; the owner added them to this phase (2026-11-06). The device run of the same day found #585, which joins the phase under the same rule. The 05.2-20 device sitting of 2026-11-19 found #607, which joins the phase under the same rule. The phase-close code review of Phase 05.2 (2026-11-19) found #609, #610 and #611, which join the phase under the same rule.
**Requirements**: FIX-27, FIX-28, FIX-29, FIX-30, FIX-31, FIX-32, FIX-33, FIX-34, FIX-35, FIX-36 (#626; #568, GHSA-7772-4pjg-72m4, GHSA-xjgg-xphw-h6fp, #585, #607, #609, #610, #611, #581, #632 without a requirement id yet; the bugs #572 to #580 were implemented in PR #584)
**Depends on:** Phase 05.6
**Plans:** 10/12 plans executed (02 to 07, 11 and 12 are merged, 07 and 12 through PR #660; 08 is done in the two temporary private forks, one draft pull request each, 2026-12-08; their requirements complete at the acceptance sitting and the release). Plan 01 ran in reduced form on 2026-11-21 (M6 and M9; PR #642). Plan 07 built #607 and #609; its FIX-33 design for #610 stopped. Plan 12 (gap) builds the owner decision of 2026-12-01 on #610. Before these plans: The ten review issues (#572 to #581) are implemented in [PR #584](https://github.com/elfensky/macos-apps-mcp/pull/584), merged 2026-11-06, without a GSD plan: one delegate for each package, integrated in one PR. #572 and #581 stay open for their remaining parts. #568 and the two advisories remain to plan. That PR lists the device checks for the Mail and EventKit changes.

Plans:
**Wave 1** *(parallel: no shared source file)*
- [x] 05.12-01-PLAN.md — Measurement run on the installed 0.16.1, reduced by the owner on 2026-11-21: the signature reading for #609 and the strip compare for #611 ran; the timing measurements for #607 and #610 and the readings for #585 were dropped
- [x] 05.12-02-PLAN.md — FIX-34: the reply sweep strips HTML in linear time, with a size cap (#611)
- [x] 05.12-03-PLAN.md — FIX-27: opening the app after an update restarts the daemon (#568)
- [x] 05.12-04-PLAN.md — FIX-30 part 1: Mail scripts and the doctor probe address the app by bundle id (#585)

**Wave 2** *(blocked on Wave 1)*
- [x] 05.12-05-PLAN.md — FIX-30 part 2: the other five apps by bundle id, held by a guard test (#585)
- [x] 05.12-06-PLAN.md — FIX-35: the store lock for unit tests, and the closed guard gaps confirmed (#581)
- [x] 05.12-07-PLAN.md — FIX-31, FIX-32: the reply window check and the quote check (#607, #609), with #632; FIX-33 (#610) stopped and moved to plan 12
- [x] 05.12-11-PLAN.md — FIX-36: the read path of the reply sweep is bounded on crafted mail (#626)

**Wave 3** *(blocked on Wave 2)*
- [x] 05.12-12-PLAN.md — gap, FIX-33: the reply insert never restores the clipboard (#610, owner decision 2026-12-01)
- [x] 05.12-08-PLAN.md — FIX-28, FIX-29: the two private advisories, fixed in their temporary private forks

**Wave 4** *(blocked on Wave 3)*
- [ ] 05.12-09-PLAN.md — Signed builds and acceptance sitting 2 (M10 to M19, the open-app checks; owner, 75 to 90 min); issues close on evidence

**Wave 5** *(blocked on Wave 4)*
- [ ] 05.12-10-PLAN.md — Advisory merges, the patch release, the installed and proven app, the advisories published

### Phase 05.13: VM acceptance harness — the release checks run unattended in a macOS VM (INSERTED)

**Goal**: The device acceptance of a release runs unattended in a clone of a granted macOS VM, with no owner look and no owner hand step per run (owner, 2026-12-09: "CI/CD/testing should be automatable"). One command on mini2023 (`scripts/vm_acceptance.py`) clones the golden VM `mcp-golden`, puts the builds in place, runs the checks of plan 05.12-09 (M10 to M17, M19 and the five open-app checks) as machine reads (`pytest -m vm`), writes that plan's 14 result lines plus JUnit XML and screenshots, and deletes the clone. A missing grant, a dead VM or a broken fixture fails the run as a harness error, never as a passed check. No mail leaves the VM, and the VM holds no real account. The owner sets the golden image up once (about 20 minutes); after that the image is frozen, backed up and moved forward by script. The checks are durable regression tests, so each later release runs them unchanged, and `docs/RELEASING.md` gets the run as a step. Design: `.planning/design/2026-12-09-vm-acceptance-harness.md` (approved 2026-12-09); council: PR 664; spike 012: PR 666.
**Requirements**: ACC-01, ACC-02, ACC-03, ACC-04, ACC-05, ACC-06, ACC-07
**Depends on:** Phase 05.12 plans 01 to 08 (the builds under test) and spike 012. Plan 05.12-09 resumes through this phase, then plan 05.12-10; Phase 05.12 stays open until then (design 2026-12-09).
**Success Criteria** (what must be TRUE):

  1. `mcp-golden` holds everything a run needs (the test mail server with no relay host, Mail with the seeded originals, the first-run state of Photos, Music and Contacts, Gatekeeper on, the previous release, the driver's grants) after one owner sitting, reads 12 of 12 grants, and has a backup export (ACC-01).
  2. One command on mini2023 runs the acceptance of two builds in a clone of `mcp-golden` with no owner look or hand step, and writes the 14 result lines of plan 05.12-09, a `harness:` line, JUnit XML and screenshots; the clone is deleted (ACC-02).
  3. A missing grant, a dead VM or a broken fixture ends the run with `harness: error: <reason>`, never with a `passed` line; each refusal check has a positive control (ACC-02, ACC-04).
  4. Every look and hand step of the plan 05.12-09 sheet is a machine read or a scripted action in the VM: the probe is a kept helper, and `deploy.py` logs the opened page path without its query (ACC-03, ACC-04).
  5. The private checks run from the private folder against the same clone and leave one word in the record (ACC-05).
  6. No mail leaves the VM, no record or screenshot holds the page key, an address, a home path or a private advisory detail (ACC-06).
  7. `docs/RELEASING.md` names the harness run as a release step, and the owner's Mac gets only the read-only smoke (ACC-07).
**Plans:** 1/8 plans executed

Plans:
**Wave 1** *(parallel: no shared source file)*
- [x] 05.13-01-PLAN.md — The golden image `mcp-golden`: the AX and key proof, a rehearsal in a clone, the one owner sitting (about 20 min), then the image check, the backup and the script upkeep
- [x] 05.13-03-PLAN.md — `deploy.py` logs the opened page path without its query, for the open checks

**Wave 2** *(blocked on Wave 1)*
- [x] 05.13-02-PLAN.md — The runner `scripts/vm_acceptance.py`: preflight, clone, startup asserts, `pytest -m vm`, the 14-line record, clean-up
- [x] 05.13-04-PLAN.md — The scaffold: the `vm` marker, the Guard `vm` profile, the driver, the probe kept as a helper, a smoke test

**Wave 3** *(blocked on Wave 2)*
- [x] 05.13-05-PLAN.md — The open checks as `vm` tests: M10, M11, M12, Dock and Spotlight, first open, open again
- [x] 05.13-06-PLAN.md — The Mail checks as `vm` tests: M13 to M17, with the Drafts reads at +2 and +15 min

**Wave 4** *(blocked on Wave 3)*
- [x] 05.13-07-PLAN.md — The private checks hook (one word in the record, `--require-private`) and the harness as a step in `docs/RELEASING.md`

**Wave 5** *(blocked on Wave 4)*
- [x] 05.13-08-PLAN.md — The first full run on public builds: it proves the harness, it is not the release gate

### Phase 05.14: Bug fixes — overlapping index rebuilds crash the daemon (#685), doctor misses the Contacts data grant (#674), a stale EventKit store (#671) (INSERTED)

**Goal**: The three product bugs that the Phase 05.13 harness found are fixed or settled before the 05.13 gap round. Two overlapping `mail_index_bodies` calls no longer crash the daemon, and a rebuild never deletes a sidecar file that another connection holds open (#685). `doctor()` reports the Contacts data grant for the Contacts surface, so "all OK" means a `contacts` read can answer (#674). The suspected stale `EKEventStore` is confirmed or refuted in a clone of `mcp-golden`, and only a confirmed cause gets a fix (#671).

Bugs precede features (owner, 2026-10-11). Owner decision (Andrei, 2026-12-11): G1 is not accepted as `m11: not exercised`, and `docs/RELEASING.md` keeps that value blocking. Issue #685 is fixed first, in Phase 05.14; after it merges, `/gsd-plan-phase 05.13 --gaps` makes M11 hold two calls and reach the uncertain outcome.
**Requirements**: FIX-37, FIX-38, FIX-39 (#685, #674, #671)
**Depends on:** Phase 05.13 plans 01 to 08 (the harness that found the bugs). The 05.13 gap round depends on the #685 fix of this phase.
**Success Criteria** (what must be TRUE):

  1. Two threads that call the body-index build in every rebuild combination, and a body search during a rebuild, end with no crash and an intact sidecar, in a hermetic test; the Message-ID sidecar rebuild holds the same rule (FIX-37).
  2. `doctor()` reads the Contacts surface as not OK when the Contacts data grant is missing and as OK when it is present, and it never waits on a prompt for it (FIX-38).
  3. Issue #671 has a recorded verdict from a VM clone, with the run's evidence; if the cause is confirmed, a read after an outside change sees the change without a daemon restart (FIX-39).
  4. The verification gate of AGENTS.md passes on develop after each merge.
**Plans:** 4/4 plans executed

Plans:
**Wave 1**
- [x] 05.14-01-PLAN.md — FIX-37: one index build at a time, a rebuild that clears in place, the used-bytes cap; the Message-ID sidecar the same (#685)
- [x] 05.14-02-PLAN.md — FIX-38: `doctor()` reads the Contacts data grant on the `contacts` surface, and `doctor(request=True)` asks for it, through `run_native` (#674)
- [x] 05.14-03-PLAN.md — FIX-39: `eventkit.store()` resets the one store at each later job start (#671, confirmed in a VM clone)

**Wave 2** *(blocked on Wave 1 completion)*
- [x] 05.14-04-PLAN.md — VM acceptance of the three fixes on one signed build of develop, machine only

### Phase 05.10: Tool surface — parameter descriptions, verb_noun names, merged duplicates and error codes (#514, #502) (INSERTED)

**Goal**: The tool surface meets Glama's rubric (TDQS 1.3) without giving up a safety gate (#514). Every parameter carries a schema description; every tool that borders a sibling says when to use the sibling; no description names a tool the current gates leave unregistered; the two index builders stay in the read tier (#161a) and stop reading as an annotation contradiction. Tool names follow one `verb_noun` pattern in one breaking release with a CHANGELOG rename table and no aliases; duplicates merge inside one tier (`mail` into `mail_search`, `mail_body` with `mail_bodies`, `notes` with `notes_all`, the two index builders, `messages_with` with `messages_search`, the four Music setters); the reply tools say whether they draft or send. Contacts `update_contact` and `delete_contact` stay in v2 (#94; owner, 2026-08-28 review). In the same breaking release every tool error starts with its `kind` (`access_denied:`, `write_refused:`, `invalid_argument:` …), documented and pinned by a test (#502). The paged reads (#508) are additive and are Phase 05.11. One tool per action stays: Glama's tool-count score is accepted. Glama's build spec sets `MACOS_APPS_ALLOW_SEND=mail`. CI gets an in-repo test (descriptions, names, unregistered references, read-only claims) and a pinned `tdqs lint` in `linux-tools-list`. Target after the next Glama build: overall ≥ 4.3, coherence ≥ 3.5. The breaking release is 0.17.0; 1.0.0 is the launch release after the testers (owner, 2026-11-01). Placed after the migration (05.4) and before every phase that adds tools or writes the skills (05.3, 05.11, 05.9, 05.8, 05.7): one breaking release, before the testers (owner, 2026-10-26; slot 2026-10-31). The same release sets the rule for an omitted field in `update_event` and `update_reminder`: an omitted field keeps its value (#572; owner, 2026-11-06). Its open design points are the `all_day` default, an empty `due`, the after-write verification of kept fields, the refusal for an omitted `recurrence` on a repeating reminder, and a read that returns the fields a caller must send back.
**Requirements**: TBD (planned from #514, #502, #572)
**Depends on:** Phase 05.12, after the completed MCP migration
**Plans:** 0 plans

Plans:
- [ ] TBD (run /gsd-plan-phase 05.10 to break down)

### Phase 05.3: Feedback — problem reports and improvement suggestions (#465) (INSERTED)

**Goal**: A person whose server fails sends the maintainer one redacted report without writing it, and agents feed improvement ideas into the same tracker (#465). Failures are recorded on the Mac without agent help (middleware, shim, daemon and stdio start-up); `macos-apps-mcp report` works with the daemon down, builds the redacted report and opens `gh issue create --web` or `mailto:feedback@lav.ren`; the person clicks the final Submit or Send. Agents add lines through `report_problem` and `suggest_improvement`, and a best-effort nudge in error results points them to the command. Design: `docs/superpowers/specs/2026-10-25-feedback-reports-design.md`. Cut 1 (recording, the lazy package import, the `report` command) ships as release 0.18.0 and the testers get the brief then; cut 2 (the two tools, the nudge) follows in the same phase. Cut 2 adds the registry-driven `instructions` builder with its three lines — when to call the two tools, the general-terms rule, the report command — and Phase 05.7 adds the house rules to the same builder, so no text is written twice (owner, 2026-11-01). Placed right after Phase 05.10, so `report_problem` and `suggest_improvement` follow the `verb_noun` names and the error codes, and the first outside users can report problems (owner, 2026-10-25; slot 2026-11-01).
**Requirements**: TBD (planned from #465)
**Depends on:** Phase 05.10
**Plans:** 0 plans

Plans:
- [ ] TBD (run /gsd-plan-phase 05.3 to break down)

### Phase 05.11: Paged reads — a cursor bound to the query (#508) (INSERTED)

**Goal**: A capped read can continue. A truncated bounded read returns a stateless `next_cursor` — base64 JSON of a keyset position (the sort key of the last result, for example date plus id) and a signature of the query arguments — emitted only with `truncated`; a cursor whose signature does not match the arguments answers `invalid_argument`; the first users are the reads that hit their cap in practice (`mail_search`, `messages_search`, `notes`, and the merged `mail` read); others follow only when needed (#508). Additive, not breaking: split out of Phase 05.10 at the 2026-11-01 grill session so the breaking release reaches the testers sooner. Placed after Phase 05.3 and before Phase 05.9, so the CLI prints the cursor (owner, 2026-11-01).
**Requirements**: TBD (planned from #508)
**Depends on:** Phase 05.3
**Plans:** 0 plans

Plans:
- [ ] TBD (run /gsd-plan-phase 05.11 to break down)

### Phase 05.9: CLI — tools from the shell (#507) (INSERTED)

**Goal**: Any tool can be called from the shell. `macos-apps-mcp call <tool>` reaches the daemon through the shim's unix-socket transport, so tiers, permissions and audit stay the daemon's (#507). The paged reads (#508) are Phase 05.11. Placed after Phase 05.11, so the command speaks the renamed surface and prints the cursor, and before Phase 05.8 (owner, 2026-10-26; slot 2026-11-01).
**Requirements**: TBD (planned from #507)
**Depends on:** Phase 05.11
**Plans:** 0 plans

Plans:
- [ ] TBD (run /gsd-plan-phase 05.9 to break down)

### Phase 05.8: Notes depth — Markdown input and note attachments (#505, #506) (INSERTED)

**Goal**: Notes take Markdown and expose their attachments. `create_note` and `update_note` accept `format: "markdown"`, rendered by `markdown-it-py` with raw HTML off and a link-scheme allowlist (#505). `note_attachments`, `save_note_attachment` and `add_note_attachment` list, save and add files through `files.py`, and refuse locked and shared notes (#506). Builds on the Phase 05.6 Notes guards. Placed after Phase 05.9 and before the feedback and guidance phases, so its tools exist before the skills are written (owner, 2026-10-26; slot 2026-10-31).
**Requirements**: TBD (planned from #505, #506)
**Depends on:** Phase 05.9
**Plans:** 0 plans

Plans:
- [ ] TBD (run /gsd-plan-phase 05.8 to break down)

### Phase 05.7: Agent guidance — server instructions and per-app skills (#503, #504) (INSERTED)

**Goal**: Agents get the house rules from the server itself. The error codes (#502) moved to Phase 05.10 with the other surface changes. The server's `instructions` text — its registry-driven builder and first three lines come from Phase 05.3 cut 2 — gains the house rules and a tested size budget (#503; one builder, two contributors: owner, 2026-11-01). Each app family has a skill with decision rules and failure modes, held to `registry.TOOLS` by a parity test; Phase 6 packages them (#504, #106). Placed last among the feature phases, after every tool exists, so the parity test and the instructions text are written once; Phase 6 packages the skills (owner, 2026-10-26; slot 2026-10-31).
**Requirements**: TBD (planned from #503, #504)
**Depends on:** Phase 05.8
**Plans:** 0 plans

Plans:
- [ ] TBD (run /gsd-plan-phase 05.7 to break down)

### Phase 05.5: Dashboard at a domain — the loader page (#483) (INSERTED)

**Goal**: The operator dashboard opens at a domain: a static loader page on a public https origin fetches the daemon's pages from `127.0.0.1:47632` and shows them, local only, with the adapter switches and the restart (#483). The daemon answers CORS only for a paired origin and accepts the page key in `Authorization: Bearer`; Chrome and Firefox ask once for `loopback-network`, and Safari gets a "Safari is not supported" note with a link to the local page (spikes 009-011, design `docs/superpowers/specs/2026-10-25-dashboard-loader-design.md`). Optional: nothing depends on it; it may be skipped or moved to v2 (owner, 2026-10-31).
**Requirements**: TBD (planned from #483)
**Depends on:** Phase 05.7
**Plans:** 0 plans

Plans:
- [ ] TBD (run /gsd-plan-phase 05.5 to break down)

### Phase 6: Distribution — uvx, Bundles, Cask, and the Companion Plugin

**Goal**: Someone who is not the author installs the server, the daemon and the companion skill without cloning the repo.
**Depends on**: Phase 05.7 (Phase 05.5 is optional)
**Requirements**: DIST-01, DIST-02, DIST-03, DIST-04, DIST-05, DIST-06
**Success Criteria** (what must be TRUE):

  1. A machine that has never seen the repo runs the server by following the README's first code block (`uvx macos-apps-mcp`); clone-and-venv is documented as the contributor path, not the user path. — Landed: quick task 261009-l1d, PR #315; #113 closed (2026-10-09).
  2. The PyPI project page links to repo, issues and changelog from `[project.urls]`. — Landed: quick task 261009-l1b, PR #314; #111 closed (2026-10-09).
  3. A release publishes a `.mcpb` bundle that installs into Claude Desktop in one click, and the notarized `.app` installs via `brew install --cask …` with the staple-then-zip order preserved.
  4. `claude plugin install` wires the companion skill and the MCP server config in one step from the in-repo `.claude-plugin/plugin.json`, `skills/<name>/SKILL.md` and `.mcp.json`; the same `skills/` layout installs into another agent via `npx skills add elfensky/macos-apps-mcp`. — Partly landed: the in-repo plugin and marketplace (quick task 261025-h09); the skill content comes from Phase 05.7.
  5. The companion skill teaches the cockpit workflows — triage reads, pointer citation, draft-review — and a session using it cites a Mail pointer by id + folder + account instead of pasting a body.
  6. `scripts/build_app.sh` builds the bundle on an x86_64 Mac — `cryptography<49` (48.0.1, the last universal2 wheel) constrains the install on x86_64 only, arm64 keeps current cryptography — and the Intel bundle passes its env-free import smoke (#205). DIST-06 has no dependency on Phases 1–5 and may land early as a `/gsd-quick` task. — Landed: quick tasks 261007-tu3 (PR #308), 261011-4iv (PR #323), 261011-p90 (PR #330); #205 closed (2026-10-11).

**Plans**: TBD

## Progress

**Execution Order:**
Phases execute in roadmap order — a decimal insertion sits where its dependencies put it, not in numeric order (owner, 2026-11-03): 1 → 2 → 02.1 → 3 → 03.1 → 4 → 04.1 → 5 → 05.1 → 05.4 → 05.2 → 05.6 → 05.12 → 05.13 → 05.14 → 05.10 → 05.3 → 05.11 → 05.9 → 05.8 → 05.7 → 05.5 → 6

The nine completed phases below are historical closures. Their verification fingerprints are stale against current source.
Plan summaries record implemented work; they do not prove current-build acceptance. No percentage is inferred from these counts.

| Phase | Plans Complete | Status | Completed |
|-------|----------------|--------|-----------|
| 1. Gate — Land the Spiked Architecture Cuts | 14/14 | Complete    | 2026-09-26 |
| 2. Gate Close — Fail-Closed Suite and Device Sweep | 6/6 | Complete    | 2026-10-01 |
| 02.1. Mail Fixes (INSERTED) | 8/8 | Complete    | 2026-10-05 |
| 3. EventKit Depth — Calendar & Reminders | 10/10 | Complete    | 2026-10-11 |
| 03.1. Bug Fixes (INSERTED) | 7/7 | Complete    | 2026-10-16 |
| 4. Notes & Photos | 6/6 | Complete    | 2026-10-20 |
| 04.1. Bug Fixes (INSERTED) | 5/5 | Complete    | 2026-10-21 |
| 5. Operator Control Plane | 9/9 | Complete    | 2026-10-22 |
| 05.1. Dashboard Follow-ups (INSERTED) | 7/7 | Complete    | 2026-10-25 |
| 05.4. Migration — mcp 2 and fastmcp 4 (INSERTED) | 2/2 | Complete    | 2026-11-06 |
| 05.2. Bug Fixes — every open bug before Phase 6 (INSERTED) | 20/20 | Complete    | 2026-11-19 |
| 05.6. Bug Fixes — Notes write safety, system folders, #497, #471, #521, #540, #556 (INSERTED) | 4/4 planned implementations | In progress; remaining bugs and acceptance open | - |
| 05.12. Bug Fixes — the app after an upgrade, advisories, review defects (INSERTED) | 10/12; PR #584 merged without a plan | In progress; #568, the two advisories and #585 open; #572 and #581 open for their remaining parts | - |
| 05.13. VM acceptance harness (INSERTED) | 8/8 | Gaps found (G1: m11; #685 is fixed in Phase 05.14, so the gap round is next) | - |
| 05.14. Bug Fixes — index rebuilds, Contacts grant, EventKit store (INSERTED) | 4/4 | Gaps found (G1: #703, the Contacts grant read in a running daemon; the gap round follows the 05.13 gap round) | - |
| 05.10. Tool surface — rubric, verb_noun, error codes (INSERTED) | 0/TBD | Not started | - |
| 05.3. Feedback — problem reports (INSERTED) | 0/TBD | Not started | - |
| 05.11. Paged reads — cursor (INSERTED) | 0/TBD | Not started | - |
| 05.9. CLI — tools from the shell (INSERTED) | 0/TBD | Not started | - |
| 05.8. Notes depth — Markdown, attachments (INSERTED) | 0/TBD | Not started | - |
| 05.7. Agent guidance — instructions, skills (INSERTED) | 0/TBD | Not started | - |
| 05.5. Dashboard at a domain — optional (INSERTED) | 0/TBD | Not started | - |
| 6. Distribution | 0/TBD | Not started | - |
