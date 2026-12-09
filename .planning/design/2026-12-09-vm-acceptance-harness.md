# Design: the VM acceptance harness (2026-12-09)

Status: approved by the owner on 2026-12-09. Sources: the council record
`.planning/phases/05.12-*/05.12-09-COUNCIL-2026-12-09.md` (PR 664) and spike 012
(`.planning/spikes/012-vm-grants/`, PR 666).

## Intent

A release of macos-apps-mcp must prove what only the installed, signed app can prove: the
upgrade open, the Mail reply paths, the first open, the private advisory fixes. Until now
that proof was an owner sitting of 75 to 90 minutes with looks and hand steps. The owner
refused that method on 2026-12-09: "CI/CD/testing should be automatable". Every look he was
asked for came back "idk".

The harness replaces the sitting. One command, run by an agent before a release, puts the
builds into a clone of a granted macOS VM, runs every acceptance check as a machine read and
writes a pass/fail record. Plan 05.12-09 and the 0.16.2 release wait for it.

## Goals

- The harness is the standing release gate: an agent runs it on demand before each release
  (owner, 2026-12-09). Version 1 covers the checks of plan 05.12-09; they are written as
  durable regression tests of shipped behaviour (the upgrade open, the uncertain outcome,
  the first open, the Mail reply refusals), so later releases run them unchanged.
  `docs/RELEASING.md` gets the run as a checklist step.
- One command runs the whole acceptance of a release candidate unattended, in about an hour.
- Every check that the plan 05.12-09 sheet gave to the owner's eyes or hands is a machine
  read or a scripted action inside the VM.
- The record is machine-readable: plan 05.12-09's 14 result lines (`m10` … `open-again`,
  values `passed`, `failed: <what>`, `not exercised`, `not available: <reason>`, `not run`)
  plus JUnit XML and screenshots.
- A missing grant, a dead VM or a broken fixture fails the run as a **harness error**, never
  as a passed check.

## Non-goals

- No GitHub runner and no run on every merge (owner, 2026-12-09: on demand).
- No test against a real mail provider (owner, 2026-12-09: local only). Provider quirks such
  as Gmail's late put-back stay covered by `docs/mail-applescript-facts.md` and the read-only
  device suite on the owner's Mac.
- No Intel coverage: the VM is Apple Silicon. The iMac stays the Intel and macOS 15 read host.
- No change to the hermetic unit suite or to CI.

## Anti-goals (a failure even if it works)

- Any step that asks the owner to look, click or answer during a run.
- Any mail that leaves the Mac, or any real account inside the VM.
- A refusal check that passes because a grant is missing (the refusal looked right for the
  wrong reason).
- The dashboard page key in a log, a screenshot, a record or an agent's context.
- A private advisory detail (title, file, function, test name, step) in a tracked file, a
  public record or a PR. The private checks keep their steps and evidence in the private
  folder.

## Constraints

- Host: mini2023 (Apple M2, 24 GB, macOS 27.2.1, the Developer ID signing key). Tart 2.42.0.
  At most 2 macOS VMs run at once (licence and Virtualization framework).
- `mcp-golden` holds the grants (owner, once per macOS version, about 10 minutes; spike 012).
  Scripted grants are not possible on macOS 27: the user TCC database moved out of reach.
  Clones keep the grants across a new build of the same bundle id and team (spike 012).
- A run never boots `mcp-golden` itself: it clones it and deletes the clone. Only image
  maintenance boots `mcp-golden`, and each maintenance ends with a grants check.
- Build 2 (the two private fixes) may run in the VM (owner, 2026-12-09). Its code stays on
  mini2023: the clone is deleted after the run, and nothing from it goes into a public file.
- Mail facts: Drafts autosave lands 5 to 30 s late, so Drafts checks run at +2 and +15 min;
  `delete` after `send` is a silent no-op; verify every Mail write by reading the result.
- `doctor()` can hang on a pending prompt (spike 012): every call has a time bound.
- `macos-apps-mcp <role> --help` RUNS the role (#665): never probe a CLI role with `--help`.
- Public repo: no address, account name, subject, message id, page key or home path in a
  tracked file or a public record.

## Approaches

The council (2026-12-09) weighed five options; the owner adopted D.

| Option | What | Verdict |
|---|---|---|
| A | Harness on the owner's Mac | Rejected as the gate: the GUI checks share his screen, focus and clipboard, and his family accounts are in Mail |
| B | Harness in a macOS VM | The gate (inside D) |
| C | The Intel iMac as the device host | Kept for Intel and macOS 15 reads only |
| **D** | **A's harness, run in full in B; on the owner's Mac only a read-only smoke** | **Chosen** |
| E | GitHub-hosted macOS runners | Rejected: no route for user TCC grants |

Inside D, two ways to build the runner:

- **Extend the device suite (chosen).** `tests/device/` already drives a daemon on another
  Mac over ssh (`MACOS_APPS_DEVICE_SSH`, socket forward, `Guard`), and it ran against the
  VM in spike 012 (18 passed). The VM checks become pytest tests with a `vm` marker, and a
  thin runner script owns the VM life cycle around them.
- A standalone runner script with its own checks. Rejected: it duplicates the Guard, the
  socket forward and the refusal rules that the device suite already holds.

## The design

### 1. The golden image (`mcp-golden`, set up once, then kept ready)

The owner sets the image up in ONE sitting (owner, 2026-12-09: "setup everything then keep a
ready to go image, I'm okay doing it ONCE"). A setup script does every step it can; the
sitting covers only what macOS 27 gives to a person: Mail's account sheet, the first-run
dialogs, the driver's grants. After the sitting the image is ready and frozen:

- No macOS update inside the image (automatic updates off), so no update can drop a grant.
- A backup export (`tart export`) on mini2023, refreshed after each maintenance run, so a
  lost or broken image comes back without a new sitting.
- Moving the "old build" forward at a release is a scripted maintenance run with no clicks
  (spike 012: grants survive a new build of the same id and team).
- Only a move of the gate to a new macOS major version needs a new sitting, and only when
  the owner chooses that move.

The setup, then a grants check (`doctor()` reads 12 of 12 OK) and a clean shutdown:

- Gatekeeper on (`spctl --global-enable`): the template turned it off, and the open checks
  must see what a user sees.
- A test mail server inside the VM, bound to localhost only: macOS's built-in postfix for
  SMTP (no relay host) and an IMAP store. One test account (`test@vm.test` style, a domain
  that does not resolve) and a second identity for the signature account of M15. The
  maintenance script asserts that postfix has no relay host.
- Mail set up with that account, the quote setting on, and the seeded originals imported
  from `.eml` fixtures that the repo holds: the test original and the signature original
  (its last text line equals the signature's last line, built from made-up text).
- Photos with an empty library, Music and Contacts past their first run, the test calendar
  and the test reminder list of the device suite (`macos-apps-mcp-test`).
- TextEdit available as "the other app" for focus checks (one display in a VM; M14 tests
  the focus change, not the second display).
- The installed app is the previous release (the "old build" of the upgrade checks): 0.16.1
  now. Each release moves it forward by one maintenance run, followed by the grants check.
- A driver identity, separate from the app under test: the Finder, Dock, System Events and
  Spotlight actions run from the ssh session, and the image setup grants that identity the
  Automation and Accessibility it needs. The app under test holds only its own 12 surfaces,
  so an extra grant cannot hide a consent problem in `open-first` or M13.

### 2. The runner (`scripts/vm_acceptance.py`)

One command:
`uv run python scripts/vm_acceptance.py --build1 <app> [--build2 <app>] --evidence <dir> [--keep]`

1. Preflight: `mcp-golden` exists and is stopped; at most one other macOS VM runs; each
   build verifies (`codesign --verify --deep --strict`, bundle id, team, designated
   requirement); the evidence folder is outside the repo. The runner always has two new
   builds: `--build2`, or else a second build of the same commit with a new build stamp
   (M11 needs a build change to cause the restart).
2. `tart clone mcp-golden mcp-run-<timestamp>`; `tart run` with a window (screenshots need
   it) and `--dir` sharing a staging folder that holds the builds; wait for ssh.
3. Grants preflight: `doctor()` within 60 s reads 12 of 12 OK, else a harness error.
4. `pytest -m vm` with `MACOS_APPS_DEVICE_SSH=admin@<ip>`, JUnit XML into the evidence
   folder. The tests follow the order of the sheet: the 15-minute wait of M17 holds M11 and
   the first-open checks.
5. Write `vm-results.md`: the 14 result lines in plan 05.12-09's format, the build stamps,
   the run times, and a `harness:` line (`ok` or `error: <reason>`).
6. Stop and delete the clone (kept with `--keep`, or after a harness error for inspection).

### 3. Machine reads (the checks)

New pytest tests in `tests/device/` with the marker `vm` (they skip unless the runner sets
`MACOS_APPS_VM=1`). Commands inside the VM go through `Guard.on_device`. AX reads, clipboard
hashes, Drafts rows and the SIGSTOP of Mail run AS the installed bundle through the phase
05.12 probe, promoted from throwaway code to a kept helper. Each refusal check has a
positive control in the same run.

| Check | Action (scripted) | Machine read |
|---|---|---|
| M10 upgrade open, `open-finder` | Build 1 over the running daemon of 0.16.1, no kickstart; open through Finder (AppleScript `open` of the bundle) | Daemon pid changes once; identity route reads build 1; the alert process (`osascript … display alert`) appears and ends; the screenshot shows it; the opened page PATH from a new log line in `deploy.py` (path only, never the query) |
| M11 uncertain outcome | Build 2 over build 1; a slow tool call in flight through the INSTALLED shim (`~/.local/bin/macos-apps-mcp` inside the VM, an MCP stdio session over ssh), because the uncertain-outcome text comes from the shim; open | The call's error holds "daemon connection ended without a result" and "MAY HAVE COMPLETED"; the audit log has no entry of that call after the restart |
| M12 start delay | Only when the first answer comes after 30 s | `sample` of the new pid, `syspolicyd`/`amfid` log lines, the start time |
| M13 Mail closed | Quit Mail; Quick Look on an `.eml` keeps its extension running | `drafts()` answers or refuses naming Mail; TCC log shows 0 prompting lines; a scratch draft is created and deleted by exact id |
| M14 focus | Focus TextEdit, then `mail_reply` within 2 s | AX read of the reply window: text above the quote, or the refusal text that starts with `window check:` |
| M15 quote setting | The setting off, then on (Mail preference written while Mail is closed) | Off: the refusal text; on: success and the stored draft's quote read from Mail |
| M16 stop between paste and settle | A "hand" compose window made by script with a marker body; the probe stops Mail for 6 s, up to 3 tries | The settle refusal; the hand window's hash unchanged |
| M17 reply-all | Dry run, then the send to the VM's own test address | The preview lists only that address; `sent`, `outbox_pending` 0, `drafts_copy` `none`/`removed`; Drafts rows at +2 and +15 min |
| `open-dock`, `open-spotlight` | AX click of the Dock item; Spotlight by key events from the probe | The same reads as M10; Spotlight may be `not available` when the VM has no index |
| `open-first`, `open-again` | `uninstall-agent`, open; then the setup marker and two opens | Agent registered, Health page path, marker gone, the link in `~/.local/bin` |
| M19 (private) | A private runner in the private folder, using the same clone | One word in `vm-results.md`; steps and evidence stay in the private folder |

Builds go into the VM without the quarantine flag, as in the owner sittings: the checks test
the app's open path, not Gatekeeper's download dialog. Gatekeeper's verdict on the notarized
release stays a machine check in plan 10 (`spctl --assess` on the stapled build).

### 4. Guards

- The grants preflight, the time bound on every `doctor()`, a positive control per refusal.
- The page key: the harness never reads the key file; the page reader keeps only the URL
  path; screenshots are taken when no URL with a query is on screen, or the address bar is
  cropped.
- No mail leaves: postfix has no relay host (asserted at each run start), and the VM's Mail
  holds the test account only.
- Records pass the same filter as the probe's `say()` (no at sign, no home path).

### 5. On the owner's Mac

After a deploy, only the read-only smoke: build stamp, `doctor()`, `pytest -m device`
without writes. No GUI check, no Mail write.

## Delivery

A phase of its own, inserted after Phase 05.12 (`/gsd-insert-phase`), planned with
`/gsd-plan-phase <phase> --prd` and this design. Not new plans inside 05.12: the `--prd`
path regenerates the phase's CONTEXT.md, and 05.12's holds its own decisions. Phase 05.12
stays open: plan 09 resumes through the harness, then plan 10. The planner splits the work;
a likely split: (1) the golden image maintenance script and fixtures, (2) the
runner and the grants preflight, (3) the probe promotion and the `deploy.py` path log line,
(4) the checks M10 to M17 and the opens, (5) the private M19 runner. Plan 09 then runs the
harness instead of the sitting.

## Left to the builder

- The IMAP store software and how it is installed in the image.
- The exact Mail preference key for the quote setting, and how Dock and Spotlight are driven.
- The slow tool call for M11 (it must be a real tool, slow on the seeded data).
- The screenshot route for a run (the window, or VNC).
- Where the evidence folder lives on mini2023.

## Open risks

- A macOS point update inside the image may drop the grants (not checked; avoided by the
  frozen image).
- Mail in a VM with no Apple Account sign-in: assumed to work for a local IMAP account.
- Accessibility reads and key events from the probe inside the VM are assumed to work as on
  a real Mac; the first plan proves it before the checks build on it.
- Spotlight in a fresh VM may have no index for the app.
