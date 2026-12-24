# Releasing

Two branches, two different shapes of history — on purpose.

- **`develop` is the trunk.** Every PR is **rebase-merged**, so develop is linear: one commit per
  logical change, no merge bubbles. All work lands here first.
- **`main` is release-only.** It receives nothing but release cuts, each a **merge commit** from
  develop, tagged `vX.Y.Z`. `main` therefore holds one commit per release and nothing else.

`.github/workflows/publish.yml` states the same rule from the CI side: *"`main` is release-only
(develop is the trunk), so a push to main is a per-release event."*

History note: develop was merge-committed until #74 (2026-07-13) and has been rebase-only since.
Merge commits before that point are historical, not the convention.

## Feature work

Every change — the release bump included — is made in its own worktree,
`~/Developer/.worktrees/macos-apps-mcp/<branch-with-hyphens>`, and reaches `develop` by a PR; the
procedure is the developer handbook's (`git-and-prs.md` § Worktrees). The main checkout never
branches or commits.

Rebase-merge, always — `--merge` would put a bubble on the trunk, `--squash` would collapse
commits whose messages are written to stand alone.

## Cutting a release

**1. Bump the version in all three files.** They must match; `tests/test_packaging.py` enforces it, and
a mismatch ships an `.app` that lies about itself (this happened — 0.8.0 shipped for a whole cycle
reporting the wrong version). A missed `server.json` lists a stale version in the MCP Registry.

- `pyproject.toml` → `version = "X.Y.Z"`
- `packaging/Info.plist` → `CFBundleShortVersionString`
- `server.json` → `version` and `packages[0].version`

A fourth place moves later: `plugin/.mcp.json` pins the exact release that the plugin runs
(`macos-apps-mcp==X.Y.Z`). Move that pin in a follow-up PR after PyPI holds the version: the plugin is read
from the default branch, and a pin to a version that PyPI does not hold stops the plugin.

`.planning/ROADMAP.md` § Releases has one line per minor release, and the roadmap page reads it (2026-11-17). An
`X.Y.0` cut while phases of its release are still open changes no status: the line stays `🚧`, and the bump PR updates
its `Next:` and `Waits for:` lines. When GSD has marked the last phase of the release done, the next bump PR turns the
line `✅` with `(shipped YYYY-MM-DD)`, the date of the `X.Y.0` heading in CHANGELOG.md. It moves `🚧`, `Next:` and
`Waits for:` to the next release.

Make the bump in a worktree (`~/Developer/.worktrees/macos-apps-mcp/chore-release-X.Y.Z`,
branch `chore/release-X.Y.Z`) and land it on `develop` by PR like any other change:

```sh
uv run pytest tests/test_packaging.py
git commit -am "chore(release): X.Y.Z — <milestone name>"
git push -u origin HEAD && gh pr create --base develop --fill
gh pr checks --watch --required && gh pr merge --rebase   # GitHub deletes the merged branch
```

**2. Verify develop is green** — the tree you are about to release, not one from earlier:

```sh
uv run pytest
MACOS_APPS_ALLOW_SEND=mail uv run pytest
uv run ruff check . && uv run ruff format --check .
```

Then run the [VM acceptance](#vm-acceptance-before-a-release) on the signed build of that tree.
The release PR waits for its record. The release PR body names the gate result only, and never
copies a line of the record about the private checks.

**3. Merge to main and tag.** The release cut is a PR `develop` → `main`, merged with a merge
commit: the merge commit *is* the release marker, and the tag points at it. The `main` ruleset
allows only that merge method — a rebase-merge would rewrite the SHAs and fork `main` from
`develop`. Delete no branch by hand here: the head branch is `develop`, the default branch, and it stays.

```sh
gh pr create --base main --head develop --title "Release vX.Y.Z — <milestone name>" --body ""
gh pr checks --watch --required && gh pr merge --merge --subject "Release vX.Y.Z — <milestone name>"
git fetch -q origin
git tag -a vX.Y.Z origin/main -m "vX.Y.Z — <milestone name>"
git push origin vX.Y.Z
```

Merging to main triggers **TestPyPI** automatically. Production PyPI is the next step.

**4. Upload to production PyPI — only with the operator's explicit approval.** A PyPI upload is
permanent: a version number can never be uploaded again, even after deletion. So the upload is a
manual `workflow_dispatch` with `target=pypi`, and the operator approves it at every release — an
agent asks, and never dispatches on its own. Dispatch on the **tag**, not on `develop`, so the
package is built from the released commit. Auth is Trusted Publishing (OIDC); there are no stored
tokens.

```sh
gh workflow run publish.yml --ref vX.Y.Z -f target=pypi
gh run list --workflow publish.yml --limit 1          # note the run id
gh run watch <run-id> --exit-status
curl -sf -o /dev/null https://pypi.org/pypi/macos-apps-mcp/X.Y.Z/json && echo "X.Y.Z is on PyPI"
```

The per-version URL is the proof; the project page's "latest" lags behind the CDN cache. This step
is easy to skip — 0.9.0, 0.11.0 and 0.12.0 reached PyPI only on 2026-10-01. Never upload a tag
before `v0.6.0`: those build `apple-mcp` (a PyPI name owned by someone else) or `mac-mcp`.

The same run then publishes `server.json` to the official MCP Registry (mcp-publisher v1.8.1, GitHub
OIDC). The registry checks that the PyPI version exists and finds the `mcp-name` line in the README.
Check the listing:

```sh
curl -s "https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.elfensky/macos-apps-mcp" \
  | grep -q '"version":"X.Y.Z"' && echo "X.Y.Z is on the MCP Registry"
```

If the registry step fails after the PyPI upload, publish by hand from the tag checkout with
`mcp-publisher login github`, then `mcp-publisher publish`.

**5. Publish the GitHub release** with `gh release create vX.Y.Z`, and close the milestone if the
release completes it. A release may ship without closing its milestone — see below. Then check the
listings in [PROMOTION.md](PROMOTION.md): Glama's Auto-Release rebuilds from the GitHub release.

## VM acceptance before a release

The release checks run unattended in a clone of the golden VM `mcp-golden` on mini2023. The run
takes about an hour and needs no owner step. Start it in the background on mini2023:

```sh
uv run python scripts/vm_acceptance.py --build1 <app> [--build2 <app>] \
  --evidence ~/Developer/.acceptance/macos-apps-mcp/<UTC stamp>
```

- `--build1` is the signed build of the release candidate.
- `--build2` is the private build when the release holds private fixes. Else omit it: the run
  then makes build 2 as a re-signed copy of build 1 with a new build stamp.
- `MACOS_APPS_VM_PRIVATE_RUNNER` names the runner of the private checks. Its location stays out of
  this file. When it is unset, `m19` reads `not run`.
- For a release that holds no private fix, leave `MACOS_APPS_VM_PRIVATE_RUNNER` unset. The result
  of the private checks on a public build can tell that a fix is missing, and the record must not
  hold it.
- Whenever the release merges a private fix, pass `--build2 <the private build> --require-private`.
  A missing private build, an unset runner, or a run with no private result then ends in a
  harness error, never in `m19: not run`.
- The evidence folder must be new or empty, and outside every git work tree. Build 2 and the
  clone stay on mini2023: the run deletes the clone, and nothing of build 2 goes into a tracked file.

The record is `vm-results.md` in the evidence folder: the 14 result lines, the build stamps, the
times and one `harness:` line. It stays in the evidence folder and never goes into the repo. The
exit code is 0 for `harness: ok` with no failed line, 1 for a failed line, 2 for a harness error.
A harness error keeps the clone for inspection; delete it with
`uv run python scripts/vm_tart.py down --name <clone>`.

The gate rule. The release may go ahead only when all of these hold:

- The record exists and ends with `harness: ok`. An empty or missing record blocks the release.
- Every key reads `passed`, with these exceptions only:
  - `open-spotlight` may read `not available: ...`.
  - `m12` may read `not available: the start took <n> s`.
  - `m16` may read `not exercised`.
  - `m19` may read `not run` when the release holds no private fix (the runner variable unset).
- Any other value blocks the release: a `failed:` line, a `not run` line, and `not exercised` or
  `not available` on any other key (for example `m11: not exercised`).
- A release that merges a private fix runs with `--build2 <the private build> --require-private`.
  Its `m19` must read `passed`: a private check that did not run ends the run in a harness error.
- The release PR body states the gate result only (passed or blocked). It never copies the `m19`
  line or any other detail of the private checks.

A run with `--select` is a partial run for development: its record always ends in a harness error,
so it never passes the gate.

The image after each release: move the image's old build forward to the released app.

```sh
uv run python scripts/vm_golden.py maintain --old-build <the released app>
```

It must print `image-check: ok` and make a backup. A move of the gate to a new macOS major version
needs one new owner sitting.

## Deploying to the daemon

**The repo is not the daemon.** Merging and tagging changes nothing about what Claude Code sees;
`/Applications/macos-apps-mcp.app` keeps serving its old build until you rebuild and reinstall.
0.8.0 served for three sessions of fixes because this step was skipped.

Follow [DAEMON.md](DAEMON.md) for build → sign → notarize → staple → install → kickstart, then
**prove it**:

```
doctor().version   # must report the version you just cut
doctor().build     # must report the sha you just built (#143) — version alone
                   # cannot see a same-version rebuild
```

Judge that output. A successful build says nothing about which binary launchd is running.

Then run the read-only smoke against the installed daemon. It reaches the Mac only through the
daemon's socket (`MACOS_APPS_DEVICE_SOCKET`, default `~/.local/state/macos-apps-mcp/daemon/mcp.sock`),
and every call passes one guard that refuses a write to anything this run did not make:

```sh
uv run pytest -m "device and not vm"                    # reads only
```

The write run is on the owner's request only; a release does not need it: the VM acceptance
covers the write checks.

```sh
MACOS_APPS_DEVICE_WRITES=1 MACOS_APPS_TEST_ADDRESS=<your own address> \
  uv run pytest -m "device and not vm"                  # + Calendar, Reminders, one Mail flow
```

The write tests need one calendar named `macos-apps-mcp-test` (create it in Calendar.app). The
reminder list of that name is created when absent. The Mail flow sends one mail and one
forward to `MACOS_APPS_TEST_ADDRESS`, so the daemon must list `send_mail`
(`MACOS_APPS_ALLOW_SEND=mail`). It takes about 5 minutes: its cleanup waits 2 minutes for a
Gmail put-back. Without the socket every device test skips.

To test the daemon of another Mac, name that Mac as an ssh destination that logs in with a key:

```sh
MACOS_APPS_DEVICE_SSH=<user>@<other-mac>.local uv run pytest -m "device and not vm"
```

The suite then forwards that Mac's socket for the session, and it asks that Mac which apps
run, so a read never opens a closed app there. `MACOS_APPS_DEVICE_SOCKET` then names the path
on that Mac. The write tests use the test calendar, the test list and the Mail accounts of
that Mac. The `ps` locale check skips: it reads this checkout on this Mac.

Before notarization, run `xcrun notarytool history --keychain-profile notary` on the build Mac.
The existing profile is named `notary`, not an account email. See [profile checks and recovery](DAEMON.md#notarization-profile).

## Milestones vs releases

They are not the same thing and do not have to line up. A milestone is a body of work; a release is
a cut of the trunk on a given day. `0.9.0` shipped with its milestone still open — the remaining
issues land in `0.9.1`, `0.9.2`, and so on. Do not hold a release hostage to a milestone, and do
not close a milestone just because a same-numbered release went out.

The roadmap page shows releases, not GSD milestones: `.planning/ROADMAP.md` § Releases holds one line per minor
release, and each open phase stands in exactly one of them (owner, 2026-11-17).

## Checklist

- [ ] Version bumped in `pyproject.toml`, `packaging/Info.plist` **and** `server.json` (both fields)
- [ ] `.planning/ROADMAP.md` § Releases: the line of the release in work has current `Next:` and `Waits for:` lines.
      When all its phases are done, it is `✅` with the shipped date, and `🚧` stands on the next release
- [ ] `uv run pytest` green, gated **and** ungated
- [ ] `ruff check` + `ruff format --check` clean
- [ ] VM acceptance of the release candidate (`scripts/vm_acceptance.py`, with `--build2 <the private build>
      --require-private` when the release merges a private fix): `vm-results.md` reads `harness: ok` and every
      line meets the gate rule (see VM acceptance before a release)
- [ ] Release PR `develop` → `main` merged with a merge commit, tagged `vX.Y.Z`, tag pushed
- [ ] PyPI upload **approved by the operator**, dispatched on the tag, and
      `https://pypi.org/pypi/macos-apps-mcp/X.Y.Z/json` returns 200
- [ ] MCP Registry lists X.Y.Z (the `/v0.1` search check in step 4)
- [ ] GitHub release published
- [ ] Daemon rebuilt, reinstalled, kickstarted
- [ ] Build log shows `smokes ok: arm64` and `smokes ok: x86_64` — each slice passed imports and actual-shim smokes for both protocol eras, notifications, large responses and abandoned streams (#205, #286, #470)
- [ ] Build log shows `entitlements ok: x86_64 has the exception, arm64 is strict` — only the Intel slice carries `allow-unsigned-executable-memory` (#205)
- [ ] Build log shows `signed smoke ok: arm64` and `signed smoke ok: x86_64` — each signed slice loads the server and allocates a ctypes closure under the hardened runtime (#205)
- [ ] Build log shows `universal2 gate ok` — every binary is arm64 + x86_64 and needs no newer macOS than `LSMinimumSystemVersion` (#205)
- [ ] `doctor().version` reports the new version and `doctor().build` the built sha
- [ ] `uv run pytest -m "device and not vm"` green on the installed daemon, reads only (see Deploying to the daemon)
- [ ] VM image moved forward: `vm_golden.py maintain --old-build <this release's app>` printed `image-check: ok`
      and made a backup
