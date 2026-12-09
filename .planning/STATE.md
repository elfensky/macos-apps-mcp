---
gsd_state_version: "1.0"
milestone: v0.11.0
current_phase: "05.12"
current_phase_name: "Bug fixes — the app after an upgrade (#568) and two private advisories, and the 2026-11-06 review defects (#572–#581)"
status: executing
stopped_at: "Phase 05.12: 10 of 12 plans are executed (01 in reduced form; 02 to 07, 11 and 12 merged; 08 done on 2026-12-08). Plan 09 is PAUSED (owner, 2026-12-09): Task 1 is done (build 1 d76e2d6 and build 2, both signed and smoke-tested; the gate on the merged tree and the store audit of develop's tip are green); the owner sitting stopped after the scripted steps of M10, M13 and the two first-open checks, because the owner wants no looks and no hand steps. A council (Opus, Mistral Large 4, Gemini 4 Neon) chose option D and the owner adopted it: one machine-read harness, run unattended in an Apple Silicon macOS VM for each release, and only a read-only smoke on the owner's Mac (05.12-09-COUNCIL-2026-12-09.md). The spike ran on mini2023, not Bragi, and validated it (spike 012, PR 666: grants survive a VM clone and a new build). The harness design is approved (.planning/design/2026-12-09-vm-acceptance-harness.md, PR 667). Phase 05.13 (the VM acceptance harness) is inserted after 05.12 and planned: 8 plans in 5 waves, none executed. Next: /gsd-execute-phase 05.13, starting with plan 05.13-01 (the AX and key proof and a rehearsal in a clone, then the one-time image sitting, owner, about 20 minutes, the only owner step); plan 09 resumes through that harness, then plan 10 (advisory merges, release). Issue 632 is not planned yet; the code plans for issues 500 and 521 from the 05.6-06 verdicts. Issues 611, 568, 585, 581, 626, 607, 609 and 610 stay open. Open for the owner: the CodeQL default setup (PR 617 is closed; the default setup is still configured), the three UI-review items of the Health page, the page-key rotation (T-05.2-22), the Dependabot PRs 644 and 661. The installed app is build 1 (d76e2d6, signed, not notarized); release 0.16.1 is kept for rollback."
last_updated: "2026-12-09T14:04:18.672Z"
state_head: c807c32d144c025557c33ed623dc62abd6057e53
progress:
  total_phases: 22
  completed_phases: 11
  total_plans: 120
  completed_plans: 110
last_activity: 2026-12-09
last_activity_desc: "Phase 05.13 (the VM acceptance harness) is inserted after Phase 05.12 and planned: 8 plans."
---

# Project State

## Project Reference

See: [PROJECT.md](PROJECT.md) (updated 2026-11-04)

**Core value:** Safe writes are the goal. Current audit persistence is best effort; recovery applies to selected Mail operations.
**Current focus:** Phase 05.12 — Bug fixes — the app after an upgrade and two private advisories

## Current Position

Phase: 05.12 (Bug fixes — the app after an upgrade (#568) and two private advisories, and the 2026-11-06 review defects (#572–#581)) — EXECUTING
Plans: 05.6-01/02/03/04 are merged after review and green CI. Plan 05 is implemented and awaits device acceptance; plan 06 (the owner probe sitting) ran unattended in reduced form on 2026-11-21. Phase 05.4 is complete (2026-11-06).
Status: Executing Phase 05.12
Phase 05.2 is complete (2026-11-19, verification passed). 20 of 20 plans executed. The 05.2-20 sitting (build 13417ee, 2026-11-19) passed: `drafts_copy` `none` on the original that ends with an inline image, Drafts clean at +2 and +15 min; #348, #516 and #589 are closed. G-05.2-5 and G-05.2-6 are closed by the owner's answers, without device evidence (05.2-20-SUMMARY.md). The window-check refusal seen at the sitting is #607.
Migration verification: 3097 tests passed on Python 3.14; 105 integration tests deselected; lint and formatting passed.
Both signed bundle slices passed import, stream, entitlement, and runtime checks. Signed arm64 installation, bounded reads, one Mail recovery route, and a 6.087-second tool call passed at 7bc8607. [Notarization and physical Intel installation](overnight/2026-11-04-notarization-intel-acceptance.md) passed at the same runtime source. On build 3dd93b2, the read-only device suite passed (19 passed, 0 failed), and a real frontend survived a daemon restart and an outage ([05.4 UAT](phases/05.4-mcp-2-fastmcp-4-migration/05.4-UAT.md)).
Discovery follow-up: 3475 default tests passed; independent review repeated 64 focused tests and the normal stream smoke.
The November 1 incident did not occur on MCP 2. The clipboard observation of #543 is #589 (FIX-26) in Phase 05.2.
[Installed evidence](overnight/2026-11-04-installed-acceptance.md) separates each completed check from remaining acceptance.

Progress: 110 of 120 plan files have completion summaries (Phase 05.13: 8 plans, none executed). The roadmap records eleven phase closures.
Their verification fingerprints are stale against current source. These counts do not establish current-build acceptance.

## Performance Metrics

**Velocity:**

- Total plans completed: 107 (the per-phase table below stops at Phase 05.1)
- Average duration: —
- Total execution time: 0 hours

**By Phase:**

| Phase | Plans | Total | Avg/Plan |
|-------|-------|-------|----------|
| 01 | 14 | - | - |
| 02 | 6 | - | - |
| 02.1 | 8 | - | - |
| 03 | 10 | - | - |
| 03.1 | 7 | - | - |
| 04 | 6 | - | - |
| 04.1 | 5 | - | - |
| 05 | 9 | - | - |
| 05.1 | 7 | - | - |

**Recent Trend:**

- Last 5 plans: —
- Trend: —

*Updated after each plan completion*
**Per-Plan Metrics:**

| Plan | Duration | Tasks | Files |
|------|----------|-------|-------|
| Phase 01 P01 | 11min | 3 tasks | 0 files |
| Phase 03 P01 | 20min | 3 tasks | 0 files |
| Phase 03 P02 | 9min | 3 tasks | 11 files |
| Phase 03 P03 | 14min | 3 tasks | 13 files |
| Phase 03 P04 | 11min | 3 tasks | 10 files |
| Phase 03 P05 | 9min | 3 tasks | 9 files |
| Phase 03 P06 | 11min | 3 tasks | 11 files |
| Phase 03 P07 | 23min | 3 tasks | 13 files |
| Phase 03 P08 | 8min | 2 tasks | 11 files |
| Phase 03 P09 | 15min | 3 tasks | 0 files |
| Phase 03 P10 | 25min | 2 tasks | 0 files |

## Accumulated Context

### Decisions

- [Roadmap]: Owner decision 2026-11-03: migrate to the new MCP server first. Reassess bugs and architecture after migration, because the new SDK may provide different fixes and supported interfaces.
- [Phase 05.2]: Owner decision 2026-11-01 (05.2-13 sitting): the device acceptance verdict is failed (C2 dry run FIX-18, C3 live Accessibility read); #348 and #516 stay open; gaps G1-G4 (05.2-13-SUMMARY.md) go to /gsd-plan-phase 05.2 --gaps; build 873b553 stays installed, 0.15.1 kept in ~/p052-gaps-rollback/.
- [Phase 05.2]: Owner decision 2026-11-01: the reply sweep's residual is accepted as documented (facts §4e `Refusal cleanup` (3)): the owner's own hand draft with the same text and the full quote, in the sending account, saved inside the claim window (at most 120 s), can be taken for the call's copy.
- [Phase 05.2]: Owner decision 2026-11-01: real Mail account ids are replaced by placeholders in the current files (PR #538); git history is not rewritten.
- [Phase 05.2]: Owner decision 2026-10-31 (05.2-09 sitting): reply text goes above Mail's native quote through Accessibility — route a, mechanism M2 (Cmd-V to Mail's pid from a borrowed, restored clipboard), no-quote gui-replace, cleanup rollback-sweep. Facts §4e (PRs #523, #525) is the contract for 05.2-10..13.
- [Phase 05.2]: Owner decision 2026-11-01: a reply tool that must clean up Mail's autosave copy waits until 45 s after the reply window opened, then sweeps its own copy — on a refusal (mail_reply, reply_all) and after every reply_all send.
- [Phase 05.2]: Owner decisions 2026-11-01 (gap round 2 planning): plan without CONTEXT.md; targeted research on G2/G3 first (05.2-RESEARCH.md D5); scope G1-G4 plus doctor's restart note; the two other 05.2-13 observations go to #543.
- [Phase 05.2]: Owner decision 2026-11-01 (G4): the Drafts sweep may take the reply's own signature between the call's text and the quote as its own copy — it deletes a draft only when the draft holds nothing the owner wrote (the call's own text, this reply's signature, Mail's attribution, the quote); an empty call text matches nothing (05.2-15, facts §4e).
- [Phase 05.2]: Orchestrator decision 2026-11-01 (unattended, owner may veto): the reply-all preview keeps subtracting the account that HOLDS the original as the proxy for the sending account — the dry run builds no reply, so Mail's own pick cannot be read; known limit: an original addressed to another account's alias can preview that alias in cc (FIX-18 text clarified).
- [Roadmap]: Grill session 2026-11-01 (owner, nine answers; decision page `.planning/reports/2026-11-01-phase-plan-grill.html`): plans are written one phase at a time, right before each runs; 05.6 runs in its own lane while 05.2-13 waits for the acceptance sitting; the testers get the brief after 05.10 and 05.3 cut 1 (release 0.18.0), so 05.3 sits right after 05.10; the paged reads (#508) are additive and become Phase 05.11 after 05.3; a release is cut at every phase close that changes the daemon; the rename is 0.17.0 and 1.0.0 is the launch release; one `instructions` builder, started by 05.3 cut 2 and extended by 05.7; the lazy package import stays in 05.3 cut 1; the Homebrew cask stays in Phase 6 (DIST-04); #521 joins 05.6.
- [Phase 05.6]: Owner decisions 2026-11-01 (discuss, assumptions mode): Mail's Trash, Sent, Junk and Archive are found by translated names in `mailbox_url.py`, not by the private `.mboxCache.plist` role bits; `update_note` backups are kept like Mail backups (until deleted by hand, `0600`/`0700`), which bounds Phase 4 D-13 to the search index; the state folder permissions bug is #540, folded into 05.6. The 05.6 release waits until 05.2 has closed and shipped its own release (05.6-CONTEXT.md D-27).
- [Phase 05.2]: Owner decisions 2026-11-18 (gap round 3): the security Dependabot PR (#594) merges before the acceptance build and the 12-update PR (#597) waits until after 0.16.0; release 0.16.0 may run without a further question up to TestPyPI and the installed, notarized app, and PyPI and the MCP Registry wait for the owner's word; at the 05.2-18 sitting the TextEdit clipboard compare was not repeated on the owner's word (tested before and fine).
- [Phase 05.2]: Owner decisions 2026-11-18 (gap round 4, after the page `.planning/reports/2026-11-18-reply-sweep-rules.html`): the reply sweep ignores only Mail's own inline-image marker in the quote (the element Mail writes with an id that starts with `cid:`), never any typed `<name.ext>` text; an INBOX row counts as the delivered copy only with a `Received` header (PM-172); plan 05.2-19 may run unattended up to a signed build, and the install and the sitting wait for the owner.
- [Phase 05.2]: Orchestrator decision 2026-11-18 (unattended, owner may veto): Mail writes that marker in two forms, `<span id="cid:…">` in sent copies and `<span class="AppleTemporaryEditingElement" id="cid:…">` in compose-time copies (42 spans in the evidence folder: 12 and 30, no third form); the rule accepts exactly these two, so a Drafts copy can be proven too.
- [Phase 05.2]: Orchestrator decisions 2026-11-19 (unattended, owner may veto; 05.2-19-SUMMARY.md): the placeholder rule ends at the last `</blockquote>` (the plan ran it to the end of the HTML; PM-187); a dropped element leaves a space; an empty `Received` field is no postmark. Open for the owner: PM-182 (marks without letters after the quote's tail are not text for `_has_quote`), PM-189 (`include_quote=False` with a quote of placeholders only), PM-193 (two older quadratic patterns).
- [Phase 05.2]: Orchestrator finding 2026-11-18 (owner may veto): the INBOX rule of PR #601 does not explain the earlier `unproven` results; the cause is the quote-tail check on an original that ends with an inline image. PM-172 (an INBOX is assumed never to hold a draft) is open for the owner.
- [Phase 05.4]: Owner decisions 2026-11-06: Phase 05.4 closes on the signed and notarized builds; MIG-01 needs no public release. Release 0.16.0 ships after a Phase 05.2 reply re-test with the owner (the 45-second Drafts check and the clipboard check), because the 05.2-16 gaps stand. The #543 clipboard item becomes #589 in Phase 05.2. The daemon outage test ran on a real frontend before #543 item 1 closed.
- [Phase 05.2]: Owner decisions 2026-11-19 (05.2-20 sitting, question tool): "F: close" and "H: close" — #348 closes without device evidence for the two-display window order (G-05.2-5) and for a refusal after an autosave (G-05.2-6); the window-check refusal of the first `reply_all` is filed as a bug (#607) and does not block #348 or release 0.16.0.
- [Phase 05.2]: Owner decision 2026-11-19 (question tool, after the page on the phase-close review): release 0.16.0 ships now from the code tested at the 05.2-20 sitting; the fix for review finding CR-01 (PR #608: a quoted reply is confirmed only when the old reply follows the text) ships in 0.16.1 and merges after the 0.16.0 cut. The device check of PR #608 ran on a signed build of its branch (two `mail_reply` calls, nothing sent) and passed. Review findings WR-01, WR-02 and WR-04 are #609, #610 and #611 in Phase 05.12.
- [Roadmap]: Owner decisions 2026-11-19 (question tool, after the 0.16.0 cut): 0.16.0 is not published; 0.16.1 is cut the same day and goes to PyPI, the MCP Registry and a GitHub release; CodeQL leaves `.planning/` out of the scan (draft PR 617; the owner switches off the default setup first, a session may not change that setting).
- [Phase 05.12]: Owner decisions 2026-11-20 (question tool, after the research page): opening the app restarts an older daemon at once, also while a call runs (the client gets the uncertain-outcome answer); a tool that needs Mail starts Mail when Mail is closed (scripts address the app by id); every app's scripts move to the id form in this phase, not only Mail's; the two private advisories are the last lane of the phase, written in GitHub's temporary private forks that the owner creates, and merged directly before the release. Research defaults that stand until the owner vetoes them (05.12-RESEARCH.md): one self-closing alert during the wait, a 300 s wait bound, a bounded activation poll with two refusal texts and no second activation, the unreadable-signature residual, a 2,000,000-character cap for the sweep's body read.
- [Phase 05.12, Phase 05.6]: Owner decisions 2026-11-21 (question tool): test the mechanical parts by unit test; clipboard and activation timing count as fine until a bug report; the two owner sittings are reduced to unattended probes (05.12-01: M6 and M9; 05.6-06: probes 1 and 6); device runs go unattended without a question before each run, on scratch mail and scratch notes only, never on a family account, and may quit and start Mail and Notes; a real send goes only between the owner's own addresses after a dry-run preview; #610 stays open and leaves Phase 05.12.
- [Phase 05.12]: Owner decision 2026-11-20 (question tool): the two AGENTS.md clauses are added (bundle ids in `runtime.BUNDLE_IDS`; the store lock in the hermetic-tests rule), PR 631. Orchestrator decisions 2026-11-20 (the owner may veto; 05.12-11-PLAN.md): plan 11 bounds the sweep's read path only, and the compose-path part is issue 632 for the plan 07 round; the bounds are 30 combining marks, a 131,072-byte header read with a 998-character field value and a 200,000-character parse budget, 50,000,000 bytes, 1,000,000 lines, 1,000 part-delimiter lines and 8 parsed candidate rows. Known effect of the budget: a message with more than about 43 attachments that all have the longest non-ASCII file names reads `header_too_large` (nothing is deleted for it).

Decisions are logged in PROJECT.md Key Decisions table.
Recent decisions affecting current work:

- Gate first: land the 2026-08-28 spiked review before any adapter work — cards 1/7/5 reshape `server.py`/`runtime.py`/`doctor.py`, the files every adapter PR touches.
- Gate build order is load-bearing: 1 → 7 → 5 → 2 sequentially, Mail-scoped 3/4/9 in parallel; after cards 5 and 2 rebuild the daemon and prove `doctor().version`.
- Spike branches (`spike/arch-review-*`) are primary sources, never landing branches — each cut re-lands by rebasing onto the previous PR.
- `dry_run=True` on every destructive tool, enforced from the registration record — done in Phase 1 (GATE-05), live-verified 2026-09-26.
- Contacts and Messages depth are v2, not v1 (owner, 2026-08-28 roadmap review) — the requirements stay tracked under `## v2 Requirements`, out of this milestone's phases.
- Email work comes before any new or additional feature (owner, 2026-09-24). Mail fixes are Phase 02.1, right after the gate; the gate stays first because card 4 rewrites `recoverable()`, the function #206 fixes.
- #205 (Intel build) is DIST-06 in Phase 6 but depends on nothing before it — it may land early as a `/gsd-quick` task.
- The Sequoia plane (#199/#201) landed outside the phases as bug-driven work; it is recorded as Validated in PROJECT.md, not back-filled as a phase.
- A probe that overturns an issue's premise is a valid deliverable — ten consecutive 0.9.x cuts were revised on device before code was written.
- [Phase 01]: Release cut: PR develop→main merged with --merge (never rebase, never --delete-branch since head=develop); tag the merge commit; build only in a detached tag worktree; re-zip after stapling.
- [Phase 01]: One-off daemon proofs live at .worktrees/.daemon_probe.py (git-ignored), reused across plans 01-10 and 01-14 instead of rewritten per plan.
- [Phase 02]: An intermittent device test is held by a non-strict xfail with evidence (#230): a strict mark flips the sweep gate on a pass; the mechanism question (content read of an undownloaded body) goes to 02.1.
- [Phase 02]: A new session re-asks the owner before any device run; one diagnostic re-run per failed nodeid; the watchdog precondition before every Mail run; Mail is never force-quit on a timeout hint alone — a bare Apple Event decides whether it is wedged.
- [Phase 02]: Planning records land by PR from a locked worktree like code (the main checkout had drifted 11 ahead / 8 behind by direct commits); `.planning/` is excluded from `ruff format` because ruff 0.16 formats Python fences in markdown.
- [Phase 02.1]: Mail does not reject an unowned `from_address` — it sends from the default account. `send_mail`/`create_draft` refuse it before any native write; `owned_addresses()` fails closed (the opposite of `account_map()`'s fail-open label lookup).
- [Phase 02.1]: Batch moves and trashes act by internal id from one bulk read (`«class mssg» id n of src`), behind a per-copy `considering case` identity guard; `ok` needs the source reference dead (-1728) plus a destination count rise.
- [Phase 02.1]: A timeout receipt marks its targets `unknown`, and `undo_plan` replays `unknown` as well as `ok`.
- [Phase 02.1]: No device probe targets a family account (Personal, Grandma, Mama) — this rule skipped the five #230 runs; both #229 and #230 stay open behind non-strict xfails with device evidence.
- [Phase 02.1]: Phase close runs validate-phase and secure-phase from the verify:post hooks; their files land in the same records PR as the UAT.
- [Phase 03]: Pre-code probes (03-01) overturned no premise: reminder lists save on the default source; Google refuses a list save with EKErrorDomain 24; reminder BY* parts and UNTIL (day granularity) round-trip; Google alarms unchanged from spike 008. — Measured on device 2026-10-06 before any Phase 3 code (D-23).
- [Phase 03]: Owner rulings after the 03-01 probes: A3 and A4 confirmed (alarms refuse a negative value on a timed event and a duplicate offset); A5 changed — reminders compare UNTIL at day granularity too (03-03); A9 changed — complete_reminder refuses with WriteRefused, no save, when the Reminders store cannot be read (03-08). — Probe 2 showed reminders keep UNTIL exactly; the owner prefers a refusal to a blind completion of a possible parent.

- [Phase 03.1]: #335 premise overturned on the iMac (2026-10-13): the SQLite plane, Notes.app and `notes_all` all count 1 live note; the 2 titled rows of the device report sit in Recently Deleted. No filter change; #335 closed with the record.
- [Phase 03.1]: Contacts route a (PR #355): on the Intel iMac every `whose` reference re-runs the scan, so each property is read with one Apple event over the whole match list (5 scans, 9 s measured) instead of one per person; a length mismatch across the five lists raises instead of mixing two people's fields. No host cap (route b) yet — 03.1-07 proves it through the daemon.
- [Phase 03.1]: `mail_overview` labels an id absent from a NON-empty account map `(account not in Mail)` (PR #356; cause: a removed account whose rows stay in the Envelope Index). An empty map keeps the uuid, so a cold cache never makes every account look removed.
- [Phase 04.1]: Bugs before any feature: #373 (hash-locked `build` group, the bundled wheel installed `--no-deps`), #383 (an existing target and a failed `mkdir` raise `WriteRefused`; `_guard` untouched), #384 (ruff on py312 with a drift-guard test), #387 (pid-tagged staging, a dead-pid sweep with five guards, a cleanup error never replaces a written result) — PRs #390/#392/#394/#396, close PR #398.
- [Phase 05.1]: Owner decisions 2026-10-24: O3/O4/O5 confirmed, O1 overturned → #450 (file-backed account-name cache; a Mail call at daemon start would launch Mail, so refresh only when Mail already runs). PM-04/PM-16 fixed by #451 on the owner's word.
- [Phase 05.1]: A wave that changes UI files needs a `<phase>-UI-SPEC.md`; the pointer form (sketches + plan truths) satisfies `ui.safety-gate`.
- [Phase 05.1]: Device UAT delegated to the session: sign-only same-Mac build, `ditto` over the moved-aside bundle, kickstart, `doctor().build` proof; a retrying port holder for the "port held" check; the page key never enters a transcript (Chrome gets the link through osascript on stdin).
- [Phase 04.1]: The Photos device fixture builds its `POSIX file` list outside the Photos tell: inside it Photos gets an object specifier and fails -1728. FIX-08 proven on device on the import path; the one test photo removed by the owner by hand (D-15), album by script, probe `([], [], [])` — PR #402.
- [Roadmap]: Owner decisions 2026-11-05 (PR #566 wrap-up): PR #566 merges before its device checks, which run on the next signed release candidate; advisory GHSA-xjgg-xphw-h6fp stays private until fixed, then is published, and joins Phase 05.12; #569 takes option 1 (a CLI row on Health); #568 and advisories GHSA-7772-4pjg-72m4 and GHSA-xjgg-xphw-h6fp share bug Phase 05.12 before Phase 05.10.
- [Roadmap]: Owner decision 2026-11-06 (codebase review): the ten confirmed defects (#572, #573, #574, #575, #576, #577, #578, #579, #580, #581) join bug Phase 05.12 before Phase 05.10.
- [Roadmap]: Owner decisions 2026-11-06 (fix dispatch): #572 fixes only the calendar or list move in Phase 05.12, and the keep rule for the other omitted fields is designed in Phase 05.10 with the 0.17.0 wire changes; `update_event(recurrence='none')` is refused on a repeating event and names `delete_event(span='future-events')` (#579).

### Pending Todos

- Next release: run the five open-app device checks from PR #566 ("Not run on device") on the signed candidate in /Applications (owner, 2026-11-05).
- Phase 3 security advisory A1: the spike 008 alarm harness (`.claude/skills/spike-findings-macos-apps-mcp/sources/008-eventkit-alarms/probe_alarms.py`) takes the first (source, title) match; add a several-match stop before it is reused (03-SECURITY.md).
- Phase 3 security advisory A2: the `google_calendar` device fixture checks only that `MACOS_APPS_IT_GOOGLE_CALENDAR_ID` exists and is writable; assert its source is "Google" (03-SECURITY.md).
- `adapters/messages.py` `_apple_date_to_dt` docstring still names `runtime.from_nsdate`, which card 7 moved to `eventkit.py`. Left out of PR #216 because the file was outside plan 01-06's scope; fix in a later card or a `/gsd-quick` task.

### Blockers/Concerns

- [Phase 04.1] Deferred: `export_mail` refuses mid-batch after earlier files were written, and the typed refusal hides that (review WR-02, tracked in #399).

- Spike-first items must open their phase, not follow it: REM-04 (Reminders tags — public write route may not exist), PHO-01 (`uv add osxphotos` resolution — pyproject conflict note likely stale), NOTE-01 (semantic search decision before any indexing code).
- [Phase 1] Code review WR-01 is open: `update_note(dry_run=True)` reports `body_chars: 0` when the current body fails to hydrate (`adapters/notes.py` `_update_preview`). IN-01 (the `delete` audit-verb prefix is looser than the GATE-05 `delete_` class) cannot fire today. See `01-REVIEW.md`.
- The installed daemon since 2026-11-19 is release 0.16.1 at f20b6ab (signed, notarized, stapled; `doctor()` reports version 0.16.1); it replaced release 0.16.0 at c994565 the same day. The builds it replaced are kept in `~/p052-gaps-rollback/` (3dd93b2, 873b553, c60c899, 13417ee, 26ba78a, c994565-0.16.0) until the owner removes them. Before that, since 2026-11-18: a develop build, 0.15.1 at c60c899 (signed, not notarized). Earlier record: 0.15.0 at 6e4aee5 (2026-10-24, signed, not notarized), installed with `ditto` after moving the 0.15.0 release bundle (7b26e22) to `~/Library/Caches/macos-apps-mcp-build/previous-0.15.0-7b26e22/`; `doctor().build` proves it. A release cut (version bump, notarization, PyPI) has not been made for the 05.1 work.
- [Phase 02.1] #229 (`rollback()` cannot verify a windowless delete) and #230 (reply quote content read exceeds 30 s on some messages, intermittent) were settled in 0.13.1, ahead of Phase 3 (MAIL-05/06 complete): #230 by a 120 s cap on every script that acts on the original (5 of 5 device runs, xfail removed); #229 by deciding that the loud leftover warning is the caller contract (xfail stays as the detector). The skip `test_mail_reads_return_id_triple_real_inbox` names a data property of this Mac (large inbox) rather than absent data — flagged in 02-VERIFICATION.md, unchanged.
- [Phase 2] Release install step: read the daemon probe's exit directly (`$?`), never `${PIPESTATUS[0]}` — under zsh it is empty and the 0.12.0 install was rolled back once by mistake before being redone.
- [Phase 02.1] Fixed in 0.13.1 (#261): macOS 27 has no per-user TCC.db; `doctor()`'s FDA probe now falls back to the system db, and an absent user db is not a partial grant read.
- The repo is not the daemon: merging changes nothing about what a Claude Code session sees until the `.app` is rebuilt and reinstalled.
- Every Mail write is verified by running it on device with the watchdog running — a green suite has passed a broken forward before.

### Quick Tasks Completed

| # | Description | Date | Commit | Directory |
|---|-------------|------|--------|-----------|
| 261006-uff | Harden PR #251 (Gmail label membership): locate backs up the target account's copy, deterministic label citation, UNION ALL, docs + device-verified facts | 2026-10-06 | 9de12e5 | [261006-uff-harden-pr-251-gmail-label-membership-bef](./quick/261006-uff-harden-pr-251-gmail-label-membership-bef/) |
| 261006-vu3 | Build the daemon bundle from uv.lock; cap mcp<2/fastmcp<4; smoke a streamed call in the build (#286, PR #288) | 2026-10-06 | 328ccec | [261006-vu3-build-the-daemon-bundle-from-uv-lock-and](./quick/261006-vu3-build-the-daemon-bundle-from-uv-lock-and/) |
| 261006-wa0 | Gmail follow-ups: refuse label-folder write sources; labels in thread, sent triage, stats; parity guard (#287, PR #289) | 2026-10-06 | 328ccec | [261006-wa0-gmail-follow-ups-to-251-label-source-gua](./quick/261006-wa0-gmail-follow-ups-to-251-label-source-gua/) |
| 4 | Precompile the daemon bundle's bytecode before signing so its code seal survives first launch | 2026-10-07 | 26baa9a | — |
| 261007-11j | Release bump 0.14.0 (EventKit depth): changelog corrections, version sites, Phase 3 device re-run record | 2026-10-07 | e672a4b | [261007-11j-release-bump-0-14-0-with-changelog-corre](./quick/261007-11j-release-bump-0-14-0-with-changelog-corre/) |
| 6 | Record v0.14.0 as the installed daemon (build a5766c9, ditto install, probe-proven 2026-10-07) | 2026-10-07 | 01972d9 | — |
| 7 | Release bump 0.14.1 — Gmail label fixes (#291, #285) | 2026-10-07 | c6ef3fa | — |
| 261007-1bq | Gmail write gaps: canonical source refused, label match in any spelling, label destination refused after a device run, undo explains, new labels without source detected (#291, PR #295); doctor reports bundled mcp/fastmcp (#285) | 2026-10-07 | f7967f4 | [261007-1bq-gmail-write-gaps-291-and-doctor-mcp-vers](./quick/261007-1bq-gmail-write-gaps-291-and-doctor-mcp-vers/) |
| 261007-o5a | Reads count a Gmail label without mailboxes.source: bare_label arm by the write guard's rule; deleted rows ignored; ~+20 ms per id lookup (#299, PR #305) | 2026-10-07 | b252353 | [261007-o5a-reads-count-a-gmail-label-without-mailbo](./quick/261007-o5a-reads-count-a-gmail-label-without-mailbo/) |
| 261007-o5d | save_mail_attachment names an id-only save after the attachment; stale-folder error; 120 s listing cap (#296, PR #304) | 2026-10-07 | b252353 | [261007-o5d-save-mail-attachment-names-an-id-only-sa](./quick/261007-o5d-save-mail-attachment-names-an-id-only-sa/) |
| 261007-tu3 | Universal2 .app (Apple silicon + Intel), macOS 15 floor, no cryptography; Intel-only allow-unsigned-executable-memory, notarization Accepted (#205, PR #308) | 2026-10-08 | e0a2264 | [261007-tu3-universal2-app-build-intel-apple-silicon](./quick/261007-tu3-universal2-app-build-intel-apple-silicon/) |
| 261009-l1b | pyproject [project.urls] (Homepage, Repository, Issues, Changelog) so the PyPI page links back from the next upload (#111, PR #314) | 2026-10-09 | cf23238 | [261009-l1b-111-add-project-urls-to-pyproject-toml-s](./quick/261009-l1b-111-add-project-urls-to-pyproject-toml-s/) |
| 261009-l1d | README recommends uvx macos-apps-mcp; from source becomes the development path; dated DESIGN.md amendment (#113, PR #315) | 2026-10-09 | 0203e2e | [261009-l1d-113-readme-recommends-uvx-macos-apps-mcp](./quick/261009-l1d-113-readme-recommends-uvx-macos-apps-mcp/) |
| 261009-l2j | Hash-based .pyc (checked-hash, +7% import) plus conversion of import-hook opt-* caches: a cp -R install keeps the code seal, proven on device; DAEMON.md installs with ditto (#297, PR #316) | 2026-10-09 | 1feab0c | [261009-l2j-297-keep-the-app-code-seal-after-a-cp-r-](./quick/261009-l2j-297-keep-the-app-code-seal-after-a-cp-r-/) |
| 261009-t11 | UDS clients drop anyio's cancelled-wait InvalidStateError (root cause in anyio's selector callback); the stream smoke fails on any other loop exception (#302, PR #319) | 2026-10-09 | c2d66e6 | [261009-t11-302-drop-anyio-s-cancelled-wait-invalids](./quick/261009-t11-302-drop-anyio-s-cancelled-wait-invalids/) |
| 261009-tqc | facts 5f: the Gmail-label undo on a healthy Mail still returns the copy; reply, reply_all and forward verified from a label (#291, PR #320) | 2026-10-09 | 5a456f1 | [261009-tqc-291-facts-5f-label-undo-on-a-healthy-mai](./quick/261009-tqc-291-facts-5f-label-undo-on-a-healthy-mai/) |
| 261009-ha3 | Local-list reminders are found: the Reminders store is keyed on ZDACALENDARITEMUNIQUEIDENTIFIER and every per-account store file is read; device-verified on iCloud and on a Local account (Intel iMac) (#307, PR #313) | 2026-10-11 | 39e2a33 | [261009-ha3-fix-307-key-reminders-store-reads-on-zda](./quick/261009-ha3-fix-307-key-reminders-store-reads-on-zda/) |
| 261011-4iv | The 0.14.2 universal .app verified on an Intel CPU (iMac, macOS 15): daemon, doctor, reads, seal; found #317, #318, #322 (#205, PR #323) | 2026-10-11 | 4b404eb | [261011-4iv-205-item-3-the-0-14-2-universal-app-veri](./quick/261011-4iv-205-item-3-the-0-14-2-universal-app-veri/) |
| 12 | Release bump 0.14.2 — Universal app (#205, #296, #299) | 2026-10-08 | 36827fe | — |
| 20 | Release bump 0.14.3 — Local reminders: pyproject, Info.plist, uv.lock root line, CHANGELOG header (PR #325; release PR #326, tag v0.14.3) | 2026-10-11 | c38a32b | — |
| 261011-imn | doctor counts an answered -1728 probe as ok (#317); grant map names the TCC denial reason, prompt-timeout reset command and AppleEvents target (#318); PR #328. Also: PyPI 0.14.3 published, Gmail test label removed | 2026-10-11 | ff345a5 | [261011-imn-317-318-doctor-counts-an-answered-1728-p](./quick/261011-imn-317-318-doctor-counts-an-answered-1728-p/) |
| 261011-p90 | uvx on an Intel Mac installs without Rust: cryptography<49 on darwin x86_64 only (48.0.1 is the last Intel wheel); PR #330, closes #322 | 2026-10-11 | 2fa3524 | [261011-p90-322-uvx-on-an-intel-mac-installs-without](./quick/261011-p90-322-uvx-on-an-intel-mac-installs-without/) |
| 261012-utn | Ship the macOS app icon: packaging/AppIcon.icon (Icon Composer), actool compile step in build_app.sh, Info.plist icon keys, packaging test, DAEMON.md note | 2026-10-12 | 22870dc | [261012-utn-ship-the-macos-app-icon-packaging-appico](./quick/261012-utn-ship-the-macos-app-icon-packaging-appico/) |
| 261018-1sb | mail_overview re-reads the account map once (per minute) before labelling an unknown id; a failed re-read keeps the known names (#359) | 2026-10-18 | 3fbc3d0 | [261018-1sb-fix-359-one-map-re-read-before-the-label](./quick/261018-1sb-fix-359-one-map-re-read-before-the-label/) |
| 261025-2fq | Dependabot on the uv ecosystem: lockfile-only, 7-day cooldown, one group per ecosystem incl. security (CI/security plan item 2) | 2026-10-25 | b4ced7e | [261025-2fq-move-dependabot-from-pip-to-uv-and-group](./quick/261025-2fq-move-dependabot-from-pip-to-uv-and-group/) |
| 261025-2s7 | Version gate runs only on release PRs (no paths filter) with root permissions contents: read for CodeQL alert #1 (CI/security plan item 4) | 2026-10-25 | 8c15cd2 | [261025-2s7-version-gate-runs-only-on-release-prs-wi](./quick/261025-2s7-version-gate-runs-only-on-release-prs-wi/) |
| 261025-3kk | Fix Dependabot alerts #21-#23 (fastmcp 3.4.11, opentelemetry-api 1.45.1), 29 other lock updates inside the limits with a 7-day cooldown, setup-uv v10.3.2 | 2026-10-25 | 000308f | [261025-3kk-fix-dependabot-alerts-21-23-and-refresh-](./quick/261025-3kk-fix-dependabot-alerts-21-23-and-refresh-/) |
| 261025-4qn | Dependabot uv cooldown 7 -> 3 days; uv.lock refreshed with a 3-day cutoff (12 updates inside the limits, python-dateutil 3.0.0 and starlette 1.9.0 among them) | 2026-10-25 | a038683 | [261025-4qn-set-the-dependabot-cooldown-to-3-days-an](./quick/261025-4qn-set-the-dependabot-cooldown-to-3-days-an/) |
| 261025-64s | ruff 0.16.10 -> 0.17.1 (cap <0.18); docs/DAEMON.md records why cryptography stays at 48.0.1 (nothing imports it; Intel stays supported; arm64-only revisit 2028) | 2026-10-25 | 60885e2 | [261025-64s-upgrade-ruff-to-0-17-and-document-why-cr](./quick/261025-64s-upgrade-ruff-to-0-17-and-document-why-cr/) |
| 261025-5sy | README first screen for new visitors (pitch, safety and privacy, first 5 minutes, why not apple-mcp) and CREDITS provenance fix; multi-AI review after each step; #471 filed | 2026-10-25 | 21434d3 | [261025-5sy-launch-readiness-readme-first-screen-and](./quick/261025-5sy-launch-readiness-readme-first-screen-and/) |
| 261025-h09 | server.json + glama.json + README mcp-name marker; CI publishes to the MCP Registry after PyPI (mcp-publisher v1.8.1 pinned, sha256-checked) behind a release-tag guard; in-repo Claude Code plugin marketplace (macos-apps + dry-run skill); multi-AI review after each step | 2026-10-25 | 6495e9a | [261025-h09-official-mcp-registry-metadata-and-an-in](./quick/261025-h09-official-mcp-registry-metadata-and-an-in/) |
| 32 | README pitch: 'destructive ones preview first' overclaimed (update_event/update_reminder/update_mail_status act when called) — now 'deletes, moves and sends preview first' (found by the multi-AI review of the awesome-mcp-servers entry) | 2026-10-25 | de5f293 | — |
| 33 | AGENTS.md rule: clean a lane only after gh pr view <n> says MERGED (a cleanup after a failed merge deleted #474's branch and closed the PR, 2026-10-25) | 2026-10-25 | 4b1c9f3 | — |
| 34 | README dashboard screenshots (invented data, served from a scratch state dir): batch detail (light/dark) in the first screen, word diff and adapter switches in the Dashboard section | 2026-10-25 | a8249a1 | — |
| 35 | README: Claude Desktop needs the full uvx path (it does not read the shell PATH) — found while writing the tester brief | 2026-10-25 | 9c5d4a6 | — |
| 36 | Logo (app icon exported at 512 px with ictool) in the README, the plugin icon and server.json icons, ahead of the 0.15.1 release | 2026-10-25 | e8b1ff5 | — |
| 37 | Release bump 0.15.1 (pyproject, Info.plist, server.json, uv.lock root line; CHANGELOG section Registry, plugin and dashboard fixes) | 2026-10-25 | 5f89921 | — |
| 38 | docs/PROMOTION.md (listings, launch plan, X, Glama score, screenshot recipe), docs/tester-brief.md, scripts/dashboard_demo.py (dashboard on invented data); RELEASING step 5 points to the listings | 2026-10-25 | 3bf281b | — |
| 261025-vuv | The server starts and lists its tools on Linux (Glama build test): macOS-only deps marked, load-time imports guarded, UnsupportedPlatform at every native door and CLI role, Linux CI job; multi-AI review after each task | 2026-10-26 | ee2163c | [261025-vuv-the-server-starts-and-lists-its-tools-on](./quick/261025-vuv-the-server-starts-and-lists-its-tools-on/) |
| 40 | Glama score badge in the README; PROMOTION.md records the 2026-10-26 score | 2026-10-26 | f7a648c | — |
| 41 | docs/PROMOTION.md: Next steps — start here (handoff for a fresh session), Glama build spec + pinned-commit trap, review method, X banner + release post; AGENTS.md points to it | 2026-10-26 | 7e23de1 | — |

### Roadmap Evolution

- Phase 1 edited: edited fields: success_criteria (5: fixture carries Sequoia shape, byte-identity baseline is pre-cut develop; 6: rebase onto current develop, 16 commits past the spike base)
- Phase 6 edited: edited fields: requirements (+DIST-06), success_criteria (+6: Intel build, #205)
- Phase 02.1 inserted after Phase 2: Mail fixes (#206 move/trash timeout + receipt, #208 create_draft from_address) — email before any feature phase (owner, 2026-09-24) (URGENT)
- Phase 3 edited: edited fields: depends_on (Phase 02.1), requirements (+CAL-04, +REM-06), success_criteria (+6: container id in Pointer.folder, #207)
- Phase 3 edited: edited fields: goal, requirements (+MAIL-05, +MAIL-06), success_criteria (+7: #229 rollback decision, +8: #230 five device runs) — carried over from Phase 02.1
- Phase 3 edited: edited fields: success_criteria (5: subtasks and tags read-only from the Reminders store — spike 002 found no public `parentReminder`); REM-03 and PROJECT.md reworded to match (2026-10-05, discuss-phase)
- Phase 03.1 inserted after Phase 3: Bug Fixes — Device-Report Findings Before Any Feature: #333-#337 from the Intel iMac report (PR #332) and #222; bugs and errors come before any feature (owner, 2026-10-11) (URGENT)
- Phase 04.1 inserted after Phase 4: Bug Fixes — Phase 4 Follow-ups Before Any Feature (#373, #383, #384, #387) (URGENT)
- Phase 05.1 inserted after Phase 5: Bug fixes — dashboard follow-ups (#427, #428, #430) (URGENT)
- Phase 05.2 inserted after Phase 5: Bug fixes — Automation grants unreadable on macOS 27 (#455) (URGENT)
- Phase 05.2 edited: edited fields: title, goal, requirements — #399 and #348 added beside #455, so every open bug is fixed before Phase 6 (owner, 2026-10-25)
- Phase 05.3 inserted after Phase 05.2: Feedback — problem reports and improvement suggestions (#465); before Phase 6 so the first outside users can report (owner, 2026-10-25)
- Phase 05.4 inserted after Phase 05.3: Migration — mcp 2 and fastmcp 4 (#470); after Phase 05.3 and before Phase 6 (owner, 2026-10-25)
- Phase 05.5 inserted after Phase 05.4: Dashboard at a domain — the loader page (#483); after Phase 05.4 and before Phase 6 (owner, 2026-10-25)
- Phase 05.6 inserted after Phase 05.2: Bug fixes — Notes write safety and system folders in any language (#500, #501); before Phase 05.3, bugs before features (owner, 2026-10-26)
- Phase 05.7 inserted after Phase 05.5: Agent guidance — error codes, server instructions and per-app skills (#502, #503, #504); before Phase 6 (owner, 2026-10-26)
- Phase 05.8 inserted after Phase 05.7: Notes depth — Markdown input and note attachments (#505, #506); before Phase 6 (owner, 2026-10-26)
- Phase 05.9 inserted after Phase 05.8: CLI and paged reads — tools from the shell, pages past the cap (#507, #508); before Phase 6 (owner, 2026-10-26)
- Phase 05.10 inserted after Phase 05.6: Tool surface — parameter descriptions, verb_noun names, merged duplicates (#514); before Phase 05.3, so the breaking rename lands before the testers and before Phases 05.7–05.9 add skills and tools (owner, 2026-10-26)
- Pending phases reordered by dependency, not insertion (owner, 2026-10-31, roadmap audit): 05.2 → 05.6 → 05.4 → 05.10 → 05.9 → 05.8 → 05.3 → 05.7 → 05.5 → 6 — the mcp 2/fastmcp 4 migration before every phase built on the middleware, proxy and registration it changes; the rename, error codes and cursors in one breaking release; agent guidance after the last tool lands; the domain loader optional and last. Every pending `Depends on` re-pointed; the execution-order line and the progress table list every pending phase
- Phase 05.6 edited: edited fields: title, goal, requirements (+#497 Adapters page grant chips on macOS 27, +#471 MIT notices in the `.app`) — open bugs with no phase (2026-10-31)
- Phase 05.10 edited: edited fields: title, goal, requirements, depends_on (05.4) — +#502 error codes from 05.7, +#508 paged reads from 05.9, one breaking release; `update_contact`/`delete_contact` dropped — Contacts depth is v2 (#94, 2026-08-28 review) (2026-10-31)
- Phase 05.9 edited: edited fields: title, goal, requirements, depends_on (05.10) — CLI only (#507); phase directory renamed to the new slug (2026-10-31)
- Phase 05.7 edited: edited fields: title, goal, requirements, depends_on (05.3) — #502 moved to 05.10; phase directory renamed to the new slug (2026-10-31)
- Phase 05.4 edited: edited fields: goal, depends_on (05.6) (2026-10-31)
- Phase 05.8 edited: edited fields: goal, depends_on (05.9) (2026-10-31)
- Phase 05.3 edited: edited fields: goal, depends_on (05.8) (2026-10-31)
- Phase 05.5 edited: edited fields: goal (optional), depends_on (05.7) (2026-10-31)
- Phase 6 edited: edited fields: depends_on (05.7), success_criteria (1, 2 and 6 landed as quick tasks in October; 4 partly) — DIST-01, DIST-02 and DIST-06 marked complete in REQUIREMENTS.md (2026-10-31)
- Phase 05.11 inserted after Phase 05.3: Paged reads — a cursor bound to the query (#508), split out of Phase 05.10 (additive, not breaking) so the breaking release reaches the testers sooner (owner, 2026-11-01, grill session)
- Phase 05.3 moved to right after Phase 05.10: the testers get the brief after cut 1 (release 0.18.0); its goal names the registry-driven `instructions` builder that Phase 05.7 extends, and the lazy package import stays in cut 1 (owner, 2026-11-01)
- Phase 05.10 edited: edited fields: title, goal, requirements — #508 moved to 05.11; the breaking release is 0.17.0, 1.0.0 is the launch release (owner, 2026-11-01)
- Phase 05.6 edited: edited fields: title, goal, requirements (+#521 `delete_draft` times out on a busy Mail, found at the 05.2-09 sitting) (2026-11-01)
- Phase 05.9 edited: depends_on (05.11); Phase 05.7 edited: goal, depends_on (05.8) (2026-11-01)
- Release rule (owner, 2026-11-01): one release at every phase close that changes the daemon; no per-phase release decision from now on
- Phase 05.6 edited: edited fields: title, goal, requirements (+#540 the state folder and its private files are readable by other local accounts, found at the 05.6 discuss session) (owner, 2026-11-01)
- Phase 05.12 inserted after Phase 05.6: Bug fixes — the app after an upgrade (#568) and two private advisories; before Phase 05.10, bugs before features; Phase 05.10 depends on 05.12 (owner, 2026-11-05)
- Phase 05.12 scope extended: the ten defects of the 2026-11-06 codebase review join the phase (#572, #573, #574, #575, #576, #577, #578, #579, #580, #581); the title names them and the phase folder keeps its slug (owner, 2026-11-06)
- Phase 05.12 scope extended: #585 (each AppleScript Mail tool fails while Mail.app is closed) joins the phase under the bugs-before-features rule (2026-11-06)
- Phase 05.4 completed: verification passed; the device read suite and a real-frontend restart and outage passed on build 3dd93b2 (2026-11-06)
- Phase 05.2 scope extended: #589 (the clipboard refusal text, from #543) joins the phase as FIX-26 (owner, 2026-11-06)
- Phase 05.13 inserted after Phase 05.12: VM acceptance harness — the release checks run unattended in a macOS VM (design 2026-12-09, council PR 664, spike 012 PR 666; plan 05.12-09 and the 0.16.2 release run through it)

## Deferred Items

Items acknowledged and deferred at milestone close, most recent first:

| Category | Item | Status | Deferred At | Milestone |
|----------|------|--------|-------------|-----------|
| *(none)* | | | | |

## Session Continuity

Last session: 2026-12-09
Stopped at: Phase 05.12: 10 of 12 plans are executed (01 in reduced form; 02 to 07, 11 and 12 merged; 08 done on 2026-12-08). Plan 09 is PAUSED (owner, 2026-12-09): Task 1 is done (build 1 d76e2d6 and build 2, both signed and smoke-tested; the gate on the merged tree and the store audit of develop's tip are green); the owner sitting stopped after the scripted steps of M10, M13 and the two first-open checks, because the owner wants no looks and no hand steps. A council (Opus, Mistral Large 4, Gemini 4 Neon) chose option D and the owner adopted it: one machine-read harness, run unattended in an Apple Silicon macOS VM for each release, and only a read-only smoke on the owner's Mac (05.12-09-COUNCIL-2026-12-09.md). The spike ran on mini2023, not Bragi, and validated it (spike 012, PR 666: grants survive a VM clone and a new build). The harness design is approved (.planning/design/2026-12-09-vm-acceptance-harness.md, PR 667). Phase 05.13 (the VM acceptance harness) is inserted after 05.12 and planned: 8 plans in 5 waves, none executed. Next: /gsd-execute-phase 05.13, starting with plan 05.13-01 (the AX and key proof and a rehearsal in a clone, then the one-time image sitting, owner, about 20 minutes, the only owner step); plan 09 resumes through that harness, then plan 10 (advisory merges, release). Issue 632 is not planned yet; the code plans for issues 500 and 521 from the 05.6-06 verdicts. Issues 611, 568, 585, 581, 626, 607, 609 and 610 stay open. Open for the owner: the CodeQL default setup (PR 617 is closed; the default setup is still configured), the three UI-review items of the Health page, the page-key rotation (T-05.2-22), the Dependabot PRs 644 and 661. The installed app is build 1 (d76e2d6, signed, not notarized); release 0.16.1 is kept for rollback.
Resume file: .planning/phases/05.12-bug-fixes-the-app-after-an-upgrade-568-and-two-private-advis/05.12-09-COUNCIL-2026-12-09.md
