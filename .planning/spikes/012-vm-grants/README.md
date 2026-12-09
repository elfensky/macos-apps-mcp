---
spike: 012
idea: vm-acceptance
name: vm-grants
type: standard
validates: "Given a Tart macOS 27 VM on mini2023 where the owner granted the released app once, when the VM is cloned and a newer build of the same bundle id and team is installed in the clone, then doctor() in the clone still reads every grant"
verdict: VALIDATED
related: []
tags: [vm, tart, tcc, acceptance, device, ci]
---

# Spike 012: do TCC grants survive a VM clone and a new build?

## What This Validates

The council of 2026-12-09 (`05.12-09-COUNCIL-2026-12-09.md`, PR 664) chose option D: one
self-observing harness, run unattended in an Apple Silicon macOS VM before each release. Its
one missing fact: do grants given once in a VM image survive a clone and a new build of the
same bundle id and team? On the owner's Mac they did on 2026-12-09. The owner moved the host
from Bragi to mini2023 (24 GB memory, 849 GB free disk, the signing key) and chose on-demand
runs, no GitHub runner (2026-12-09).

**Answer:**

- **The grants survive a clone and a new build.** A headless clone of the granted image reads
  all 12 surfaces OK with build A, and again after build B replaced it through the upgrade open
  (the daemon restarted once, pid 752 → 975, in 10 s). `doctor(request=True)` sent a real Apple
  Event to each of the six apps: all `ok`. The clone's TCC log holds 0 prompting lines.
- **The control separates the explanations.** A clone of the image that was never granted
  shows the Calendar and Reminders prompts and the app's own consent alert on the first open.
  Nobody answers, and `doctor()` does not return: the unanswered EventKit request holds the
  single native worker. So the grants come from the golden image, not from the VM.
- **The bootstrap took one sitting of about 10 minutes.** On the first open of build A the
  owner clicked Allow on each prompt (Automation for six apps, Calendar, Reminders), then
  turned on Accessibility and Full Disk Access in System Settings. Those two are in the system
  TCC database with `auth_reason=4` (set in Settings); the user database is no longer at
  `~/Library/Application Support/com.apple.TCC/` on macOS 27, even for root with an FDA sshd.
  Scripted grants are therefore out; the golden image plus clones is the route.
- **The read-only device suite runs against the clone over ssh**: 18 passed, 6 skipped (write
  tests, one this-checkout check), 3 failed. The 3 failures are an empty VM, not grants:
  no Photos library, an empty Music library (`-1728` on `every track of library playlist`),
  and Contacts did not answer within 30 s (likely a first-run dialog, not confirmed).

## Setup

- Host: mini2023, Apple M2, 24 GB, macOS 27.2.1. Tart 2.42.0 (`brew install openai/tools/tart`;
  Homebrew asks to trust `openai/tools/softnet`: trust that formula only, not the tap).
- Image: `ghcr.io/cirruslabs/macos-golden-gate-vanilla:latest` (macOS 27.2, 4 CPU, 8 GB, 50 GB
  disk, 35 GB on disk, user `admin`, auto-login, ssh on, passwordless sudo, SIP on). The
  template turns Gatekeeper off (`spctl --global-disable`): an open check of the harness must
  turn it on again.
- Build A: the released 0.16.1 zip (notarized Developer ID, build f20b6ab). Build B: the
  develop build d76e2d6 of plan 05.12-09 Task 1 (Developer ID, not notarized). Same bundle id
  `ren.lav.macos-apps-mcp`, same team, same designated requirement. No private build went
  into a VM.
- `doctor_probe.py` forwards the VM's daemon socket over ssh and records `doctor()`.

## Steps

1. `tart clone <image> gg-vanilla`, then `tart clone gg-vanilla mcp-golden` (APFS clones).
2. `tart run mcp-golden --dir=share:<builds>`; the builds show at
   `/Volumes/My Shared Files/share`. Install the host's ssh key once with the image's default
   password (`SSH_ASKPASS` helper), then every call uses `BatchMode=yes`.
3. `ditto` build A to `/Applications`, `open` it over ssh: the first open registers the agent,
   runs the consent pass and opens Health. The owner answers the prompts in the VM window and
   turns on Accessibility and Full Disk Access (`open "x-apple.systempreferences:…?Privacy_Accessibility"`
   opens the pane). `launchctl kickstart -k`, then `results-golden-granted.json`.
4. `sudo shutdown -h now` in the VM (a clean stop), `tart clone mcp-golden mcp-run1`,
   `tart run mcp-run1 --no-graphics`.
5. Start the six apps by bundle id (`open -g -b …`, no Apple Event), `results-clone-buildA.json`.
6. Move build A to `~/rollback/`, `ditto` build B, `open` it, wait for the new daemon pid:
   `results-clone-buildB.json`, then `results-clone-buildB-request.json` (`request` argument).
7. Count `AUTHREQ_PROMPTING` lines in the clone's TCC log; run
   `MACOS_APPS_DEVICE_SSH=admin@<ip> uv run pytest -m device -q`.
8. Control: `tart clone gg-vanilla mcp-fresh`, build B, open, no clicks:
   `results-fresh-buildB-control.json`. Delete `mcp-fresh` and `mcp-run1`; keep `mcp-golden`.

## Results

| Run | Build | Surfaces OK | Apple Event probes | TCC prompts |
|---|---|---|---|---|
| golden, before the owner's clicks finished | A | 10 of 12 | not run | answered by the owner |
| golden, granted | A | 12 of 12 (mail, contacts not running) | not run | — |
| clone, headless | A | 12 of 12 | not run | 0 |
| clone, after the upgrade open | B | 12 of 12 | 6 of 6 ok | 0 |
| never-granted clone (control) | B | `doctor()` blocked | not run | Calendar, Reminders, consent alert |

## For the harness design

- The host can screenshot the VM window (`screencapture -l <window id>`, window from
  `CGWindowListCopyWindowInfo`, owner `tart`): a machine read of an alert or a page, with no
  owner look. A headless run (`--no-graphics`) has no window: it needs another route
  (VNC, or a run with a window).
- Time-bound every `doctor()` call: a missing grant can hang it on a pending prompt. A hang
  is a harness error ("grants missing"), never a passed refusal check.
- The golden image needs, besides the grants: a Photos library, an initialised Music library,
  Contacts past its first run, Gatekeeper on, and a Mail account on a test server.
- The bootstrap repeats once per macOS version (a new image). Whether a macOS point update
  inside the image keeps the grants is not checked.
