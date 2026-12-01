# Mail.app AppleScript: device-verified facts

Everything here was verified by **running it against real Mail on macOS 25.5**, not read in a
dictionary or inferred from code. Each entry says what was observed and when.

**Do not re-derive these, and do not "improve" a workaround into something more elegant** — most of
them exist because the elegant version was tried first and lost. Add to this file whenever a device
probe teaches something new; that is cheaper than the next person paying for it again.

The costliest lesson of the 0.9.0 milestone frames the rest: three rounds of code review and a green
test suite all passed a `forward_mail` that delivered **completely empty emails and destroyed
attachments**. Reading code did not catch it. Sending one email caught it instantly.

---

## 1. Reading code cannot verify a Mail write

Mail's scripting layer lies in ways that only sending reveals. Every write/outbound path must be
exercised on device, and judged by **the resulting message** — its body, its attachment count — not
by the tool's return value.

- Send **only** to `andrei@lav.ren`. Never a third party, in any test, ever.
- Assert the outbox actually **drains** (`count of (messages of outbox)` → 0). `sent: True` proves
  nothing.
- Watch for **passing-count drops**: a fix wave once silently deleted five tests while the suite
  total stayed flat because new tests landed in the same commit. Check `grep -c "^def test_"`.

## 2. Timing: the trap that hid a bug for two days

**Mail's autosave is asynchronous, ~10–15 seconds after the message is created** (#133,
2026-07-26). A check that runs 3 seconds after a delete sees a clean Drafts mailbox and concludes
"no residue" — wrongly. Wait **at least 20 seconds** before asserting a draft is absent.

This single mis-timing produced repeated "cannot reproduce" verdicts on a bug that reproduces 100%
of the time when you wait long enough.

The same trap, slower, on Gmail (#291): a move out of a label read clean at +20 s, and the
copy was back by +2 min — on a slow Mail (2026-10-07) and again on a healthy one (2026-10-09).
Observe a Gmail write at +2 min and +15 min, never only at +20 s (§5f).

Corollary: `run_osascript` caps a script at **30 seconds**, so a probe that needs a long `delay`
must be run as raw `osascript` from a shell, not through the runtime.

## 3. Outgoing messages

| Fact | Verified |
|---|---|
| Mail autosaves **any** outgoing message into Drafts ~10–15s after creation. Asynchronous, and **unsuppressable** — one-shot `with properties`, post-creation writes, `visible:true`, `visible:false`, and `close … saving no` all still leave a copy. A **successful send litters too**; the copies persist indefinitely (12h+ observed). | #133, 2026-07-26 |
| An outgoing message has **no readable `message id`** — raises **-1700**. The autosaved draft's id is minted at autosave time, so our litter cannot be identified in advance, and any cleanup would have to guess by subject (and could delete a real draft). | #133, 2026-07-26 |
| **A compose window IS an `outgoing message` with 0 recipients.** So "delete every recipient-less outgoing message" would destroy a human's half-written email. Never sweep on that predicate. | #135, 2026-07-26 |
| `delete` **before** `send` works reliably — fresh messages and `forward`-derived alike, leaving no immediate residue. | #135, 2026-07-26 |
| `delete` **after** `send` is a **silent no-op**. Both `delete <ref>` and `delete outgoing message i` return cleanly, remove nothing, and the message delivers anyway. **Never roll back past the `send` verb** — report the leftover instead. | #135, 2026-07-26 |
| A successfully deleted message's reference goes **dead with -1728**. This is the only reliable way to *prove* a delete took; treat any other error as "unknown", never as success. It proves that Mail dropped its LOCAL copy, not that the server deleted it: in #291 T3 (out of a Gmail label; a slow Mail on 2026-10-07, a healthy Mail on 2026-10-09) the reference died and the message was back by +2 min (§5f). | #135, 2026-07-26 |
| `count of outgoing messages` counts script-session message **objects**, including already-delivered ones — it does not fall back to 0 and is **not** the outbox. Use `count of (messages of outbox)` for the real queue. | #135, 2026-07-26 |
| `send` returning means Mail **ACCEPTED** the message, not that it was delivered. An accepted send can sit in the Outbox for minutes. | 2026-07-25 |
| A message stuck in the Outbox clears when Mail is **quit and reopened** — the stranded entry is in-memory, not on disk. | #135, 2026-07-26 |

## 3b. You cannot script-send a stored draft

Verified 2026-08-05 (#157), against a real draft in the Drafts mailbox. This killed the
obvious implementation and shaped the one that shipped.

| Fact | Detail |
|---|---|
| **`send <message in the Drafts mailbox>` raises -1708** — *"message id 41611 of mailbox \"Drafts\" of account id … doesn't understand the “send” message"*. | `Mail.sdef` declares `send` with a `direct-parameter type="outgoing message"` and means it; a stored draft is a `message`. This is the rare case where the dictionary is honest. |
| **`open <draft>` DOES open a real compose window — and AppleScript never sees it.** `count of outgoing messages` stays 0 before and after, while `name of every window` shows the compose window plainly. | So there is no object to hand to `send`. A window Mail opens itself is not a scripting object; the compose window `make new outgoing message` creates IS one. That asymmetry is the whole reason the `open`-then-send route is dead. |
| Everything a rebuild needs IS readable off a stored draft: `subject`, `content` (unlike an outgoing message, whose content is permanently unreadable — §4), `sender` as `"Name <addr>"`, `to`/`cc`/`bcc recipients`, `count of mail attachments`, and `all headers`. | So the only mechanic left is **rebuild from the draft's own stored bytes and send that**, which is what `send_mail(draft_id=…)` does. `set sender of msg to "Andrei Lavrenov <andrei@lav.ren>"` — the display form Mail itself reports — is accepted. |
| A rebuild silently loses **attachments** and **In-Reply-To/References**. | `make new outgoing message` carries no attachments and cannot set headers (§6), so a reply draft would arrive detached from its thread. Both are detectable before sending (`mail attachments` count, `all headers contains "In-Reply-To:"`), so `send_mail(draft_id=…)` **refuses** those two cases instead of degrading them. |

## 3c. The autosave litter is real but NOT universal

Measured 2026-08-05 across four real sends through the outbound plane, counting the
Drafts mailbox before and 45–60 s after each (well past the ~10–15 s autosave window):

| Send | Drafts delta |
|---|---|
| `send_mail(draft_id=…)` — `_SEND` with plain `content` | **-1** (its source draft removed; no copy left) |
| `reply_all` — Mail's native `reply` verb | **0** |
| `forward` — Mail's native `forward` verb | **0** |
| `send_mail(html=True)` — `_SEND` writing `html content` | **+1** |

So #133's "a successful send litters too" is **not** something to count on in either
direction — it happened on one of four. Nothing here changes the posture: a dry run
still constructs nothing (that is the only guarantee), and `drafts()` + `delete_draft()`
are still the sweep. Do not "optimise away" the sweep on the strength of three clean
runs.

**Mail has a state where `delete <outgoing message>` silently no-ops on WINDOWLESS
messages only** (2026-08-13, found chasing #162's rollback failure). The same
`make new outgoing message {visible:false}` → `delete` → re-read probe returned
`-1728` (deleted, correct) 5/5 in one run and `subject readable, count growing 1→2→3`
(silent no-op) hours later on the same code — and in that state the discriminator is
sharp: `{visible:true}` deletes fine (-1728 immediately), `{visible:false}` survives
regardless of a 1 s or 3 s delay, `set visible … to true` after creation does not
rescue it, and the no-op **persists across graceful quits AND a force-quit** (unlike
#164's dropped deletes, which a restart cleared). The zombies accumulate as windowless
session objects, don't autosave to Drafts, and vanish on the next Mail restart — so
the litter self-clears, but a `ROLLBACK` running in that state returns `false` and the
outbound tools correctly emit their leftover WARNING instead of claiming a clean
rollback. `test_rollback_verifies_a_real_delete` fails exactly while Mail is in this
state and is telling the truth when it does; restart Mail and re-run before reading it
as a code regression, and if it survives a REBOOT, that is new information worth
filing. Everything scripted was also ~2× slower in the same state (0.58 s per
sent-record read; the awaiting-reply scans ran 37–58 s against their 30 s default
timeout), so a `NativeTimeout` from a bounded scan is the same symptom, not a second
bug. Spike 006 (2026-09-29) measured a steeper slowdown for per-id AppleScript scans
specifically: **5–9×**, not the ~2× above. A timing taken on a sick Mail is labeled
sick, never averaged with a healthy reading.

## 3d. Send Later has NO scripting surface (#84)

Verified 2026-08-11. The feature is real in the app and its mailbox is real on this Mac —
`local://A2025935-…/SendLater`, with an `Info.plist` and an entry in the Envelope Index —
which is what makes this look reachable. It is not.

| Fact | Detail |
|---|---|
| `Mail.sdef` contains **zero** occurrences of "send later", "deferred" or "schedul". The `outgoing message` class has **no date property at all** — its entire surface is `sender`, `subject`, `content`, `visible`, `message signature`, read-only `id`, and the two deprecated no-ops. | The only `type="date"` properties in the whole dictionary are `date received` and `date sent`, both `access="r"`, and both on `message`, not `outgoing message`. |
| **`send` takes no date.** `<command name="send"><direct-parameter type="outgoing message"/><result type="boolean"/></command>` — one parameter, no optional arguments. | So there is no place to put a time even if one were accepted. |
| Runtime, against a real outgoing message, all three spellings refused: `set sendLaterDate of m` → **-1700** *"Can't make sendLaterDate of outgoing message into type specifier"*; `set send date of m` → **-10006**; the raw four-char form `set «class sndL» of m` → **-10006**. | This is the case where the dictionary is HONEST. Compare `html content` (§4), which lies — but note that one is **declared** in the sdef and merely mis-described. An UNDECLARED Cocoa key has no four-char code, so AppleScript cannot build a specifier for it and no Apple Event can carry it. Declared-but-lying and undeclared are different failure classes; only the first can surprise you. |
| The mechanic exists entirely inside the compose back-end. `strings` on Mail: `_sendLaterDate` (`T@"NSDate",&,N,V_sendLaterDate`), `deliverMessageWithSendLaterDate:completionHandler:`, `generateAndSendMessageWithSendLaterDate:sendingProgress:completionHandler:`, `appendMessageToSendLaterQueue:sendLaterDate:`, `_initializeSendLaterStore`, `_presentSendLaterDatePicker`. | The date is a **parameter of the send/deliver call**, held by a separate send-later store. It is not a property of any object AppleScript can reach. |
| **The mailbox is a MIRROR, not the queue.** Mail's own log line: *"Appending **placeholder** message with ID:%@ to the sendLater mailbox for send later date:%@"*. | So a message you put in `SendLater` yourself has no entry in the send-later store and carries no date. The mailbox contents are a display of the schedule, not its cause. |
| `move`ing a real draft into `SendLater` **succeeds** and then does nothing. Device-probed with a draft addressed to the operator: the move verified (source empty, destination 1), and the message simply sat there — Outbox stayed 0 and nothing was sent. | The back door is reachable and inert — watched for 11 minutes (14:53→15:04), Outbox 0 throughout, no crash reports. It was never going to be more than that: even a mailbox that Mail *did* act on gives no channel to say **when**, and "when" is the entire feature. |
| Moving back **out** of `SendLater` works, but only to a CONCRETE mailbox url. `move … to "drafts"` — the unified accessor — returned cleanly and moved nothing, twice; the same move to `imap://<uuid>/Drafts` succeeded first try. | Not a `SendLater` property, and — per §5e's census — not a unified-accessor property either: the **`local://` SOURCE** is what fails. `move_mail`'s post-verify caught it and reported `status: ERROR`, so it was loud rather than silent — the #135 discipline working. |

**Consequence for #84.** Both branches of its sketch are closed. Native Send Later via
AppleScript does not exist, and the fallback ("create a draft now, send it later") inherits
§3b's two refusals — a draft carrying **attachments** and a **reply/forward** draft — because
a scheduled send would have to go through the same rebuild `send_mail(draft_id=…)` does.
A scheduled send that cannot carry an attachment and cannot stay in a thread is a different
product from the one the issue imagines, and must not be shipped under that name.

## 4. Content and attachments

- **`content` of an outgoing/forwarded message is permanently unreadable** (empty at 0s/1s/4s). Mail
  assembles the quoted original only in its compose UI, at send time.
- **Writing `content` on a forward destroys the attachments.** Verified by real send and real
  inspection: 7 attachments in, **0** out. Untouched, all 7 arrive intact with the full original
  body. This is why `forward_mail` carries no covering-note parameter — there is no way to add one
  without destroying the thing being forwarded.
- `html content` is **write-only** on an outgoing message, and is not a property of a stored message
  at all. **It also WORKS**, despite `Mail.sdef` declaring it `hidden="yes"` with the description
  *"Does nothing at all (deprecated)"* — verified 2026-08-05 by a real `send_mail(html=True)` to
  `andrei@lav.ren`: the HTML body arrived and rendered. So the dictionary lies in the *pessimistic*
  direction too, and a "the sdef says it's a no-op, let's rip it out" cleanup would have broken a
  working feature. Prove it either way before acting on that file.
- `to recipients` / `cc recipients` / `sender` **are** readable on a stored inbox message.
- Never `read` a body file directly — `read … as «class utf8»` raises **-39** on a zero-byte file, so
  a subject-only send crashes the script. Use the shared `READ_BODY` handler in `text.py` (empty
  body → empty text).

### 4b. Saving an attachment (#81)

Verified 2026-08-05 against real messages. `mail attachment` is entirely read-only in
`Mail.sdef` but declares `<responds-to command="save">` — and unlike most of that file, **this one
is true**. Three of the four things probing found are not in the dictionary at all.

| Fact | Detail |
|---|---|
| `save <mail attachment> in (path as POSIX file)` **works**, writing to the exact path given (it is a FILE, not a target directory). The saved bytes are the real thing — a 192,250-byte PDF opened as *"PDF document, version 1.5, 2 pages"*. | It does **not** need the message open, or a window, or Mail in the foreground. |
| **It OVERWRITES SILENTLY.** A 0-byte placeholder at the destination came back holding the full 192 KB, with no error. | So "never overwrite" cannot be enforced in AppleScript — `files.target_path` refuses in Python, before the Apple Event. |
| **Saving a NOT-downloaded attachment makes Mail FETCH the whole message**, synchronously. It does not fail and it does not write an empty file. | All seven attachments on one `.partial` message flipped to `downloaded=true` in the same call. So this is a network operation, not a read — hence `_SAVE_TIMEOUT = 300`, not the 30 s default. |
| **`file size` on a not-yet-downloaded attachment is the ENCODED estimate, not the byte count.** The same attachment reported 14,509 before the fetch and 8,755 after. | A size cap therefore over-refuses by roughly 4/3 on undownloaded attachments. That is the safe direction, and it is why the written file is `stat`ed afterwards rather than trusted. |
| A missing destination DIRECTORY raises **-10000** and writes nothing. | `files.resolve_dest` creates it first, inside the allowlisted root. |
| `id of <mail attachment>` is a **MIME part path** — `"2"`, `"1.12"`, `"1.14"` — unique within its message and derived from the message's own structure. | The NAME is not unique (`image001.jpg`…`image005.png` on one real message), so the id is what addresses an attachment when a name is ambiguous. |

Not provable on device, so handled defensively regardless: whether Mail's `name` can carry `/`,
`..`, a NUL or a bidi override. Crafting such an attachment needs hand-rolled MIME, and the
Python-side sanitiser is correct whatever Mail does — an attachment name arrives from whoever sent
the mail, so it is treated as hostile unconditionally. See `files` and
`tests/test_files.py`.

### 4c. `.partial.emlx` means NO ATTACHMENTS, not "no body" (#119)

Verified 2026-08-06, by classifying **all 22,748 `.partial.emlx` on this Mac** and by comparing
on-disk bytes against what Mail returns after a full fetch. This killed #119's entire premise:
the "63% of bodies are not local, download them" story was wrong, and the feature it specified
would have spent hours and GB to gain 99 messages.

| Fact | Detail |
|---|---|
| **A `.partial.emlx` carries a complete, extractable body 99.47% of the time.** Full-store census: 22,627 body_ok · 99 genuinely body-stubbed (0.44%) · 13 attachment-only with no text part · 9 with no `Message-ID` (unindexable by our citation contract, not by Mail's). | So the ~62% "coverage gap" `body_coverage()` used to report was **the indexer's own filename filter**, not missing bytes. `build_body_index` skipped `*.partial.emlx` and hid two thirds of the store from `mail_search(body=…)`. |
| **The body in the partial is BYTE-IDENTICAL to the body after a full fetch.** Not inferred — measured: extract body from the on-disk partial, read `source` of the same message over IMAP, extract again, compare. 7 of 7 identical, including a **27 MB** message whose 2,131-char body was already complete in its 17 KB partial. | What the partial omits is the attachment parts, which sit there as empty MIME parts carrying `X-Apple-Content-Length: <n>`. That header is the tell: the *shape* of the message is local, the attachment *payload* is not. |
| **Reading `content` does NOT fetch and does NOT fill the file.** Returned 5,795 chars in 1.0 s off a partial and the file was still `.partial.emlx` at the same size 30 s later. | #119's specified mechanism ("reading `content of message` forces Mail to fetch from IMAP; the `.emlx` then fills in") is simply false. |
| **Reading `source` DOES fetch the whole message** — 130,092 chars off a 50 KB partial, and 27 MB in 2.9 s off a 17 KB one — but it persists **unreliably**. Controlled probe on `Legal` (10 fetched vs 10 untouched control, re-checked at 120 s): **treatment 2/10 converted `.partial`→full, control 0/10.** | So `source` is a real trigger but a ~20%-per-2-min one, and Mail *also* converts partials on its own in the background (the store-wide partial count drifts down while nothing is running). Never attribute a conversion to your own script without a control group. |
| When a partial does fill in, the **ROWID is unchanged** — `4566.partial.emlx` → `4566.emlx`. And the size barely moves (22,477 → 22,514 bytes; one went *down*, 7,348 → 7,313). | Confirms the flip is bookkeeping plus attachment bytes, not a body arriving. It also means `indexed_files` (keyed by path) re-reads the filled-in file for free, and the `DELETE FROM bodies WHERE message_id` before insert stops it double-counting. |
| `messages.ROWID` in the Envelope Index **is** the `<n>` in `<n>.emlx` / `<n>.partial.emlx`, and the path encodes account UUID + mailbox. | So partial-vs-full is a pure filesystem question and scoping needs no Mail launch — confirmed, and still true. |

Cheap and safe by comparison: **`message id of every message of mb` is one Apple Event and O(mailbox)** — 161 ids in 0.7 s — and returns ids **without** angle brackets, while the Envelope Index stores them **with**. Normalise before joining. This is the fast way to map index-position → message without ever touching `whose` (§8b, and the ~56 s/set scan cost in `dedupe.py`).

**The trigger question is CLOSED: nothing scriptable converts a `.partial.emlx` to a full `.emlx`** (#167, measured 2026-08-13 — the third and last candidate probed with a control group, so nobody re-probes this a fourth time):

| Candidate | Converts `.partial`→full? |
|---|---|
| `content` | Not a trigger at all (above). |
| `source` | 2/10 vs 0/10 control at 120 s (above) — indistinguishable from Mail's own background drift. |
| `save <mail attachment>` | **0/10 vs 0/10 control** — at 30/60/120 s, at ~15 min, and after a full Mail quit+relaunch. And this is the strongest possible candidate: all 10 saves succeeded, the fetches were real (16–20 s of network each where the payload wasn't yet local), and the bytes written to the destination were the genuine attachment (an 832-byte `BEGIN:VCALENDAR`, byte-complete). Mail even REWRITES the `.partial.emlx` during the save (mtime moves) — and leaves the name and the `X-Apple-Content-Length` stubs exactly as they were. |

Two store facts the probe surfaced, both refining "the attachment *payload* is not local" above:

- **`save` materialises the payload as a SIDECAR, not in the `.emlx`**: the fetched bytes land in `Attachments/<rowid>/<part-id>/<name>` next to the message file, and the `.partial.emlx` keeps its stubs forever. So `save` is a reliable per-attachment fetch **for the caller** — 10/10, with the sidecar as a local cache making repeats instant (0.3 s vs 16–20 s) — but it never upgrades the store file.
- **`.partial` does NOT mean the payload is absent**: 8 of 10 untouched control partials already had complete payload sidecars (weeks old — Mail parks earlier fetches there and still never converts the `.emlx`). So "is this message's content fully local?" is a question about `Attachments/<rowid>/`, not about the `.partial` suffix — and `downloaded of <attachment>` reading `true` tells you about the sidecar, not the `.emlx`. An export that stamps `fidelity` by filename alone is CONSERVATIVE (it may call a fully-recoverable message partial), which is the safe direction — but the sidecar is where a future lossless export would look.

### 4d. A reply's native quote and the reply text (#348)

Question: can reply text go ahead of the native quote that Mail's `reply` verb builds, with no
read-and-rewrite of the body? Probed on 2026-10-26 (macOS build 26A434, Mail 3901.100.1.1.12) with
the draft-only probe in `05.2-proto/`, one mode at a time, the Mail watchdog running, nothing sent.
Each stored draft was judged by the inspector against a hand-made reference, never by a return
value.

Test original: an HTML mail from the owner's own Gmail to `andrei@lav.ren`, in the INBOX. It had
about 9,200 characters of text, bold, a link, two inline images (`cid:`) and a unique last
sentence. Reference: the owner's own reply in Mail (Reply, type a marker, Cmd-S, close). The stored
reference has the quote bar (`<blockquote type="cite">`), Mail's attribution line
(`On 26 Oct 2026, at 01:36, <Name> <<sender>> wrote:`), both `cid` references, the last words and
the marker ahead of the quote. It carries the two `cid` references but no image MIME part.

| Mode | Window | Delay | Write | Quote bar | Attribution | Image refs | Last words | Marker |
|---|---|---|---|---|---|---|---|---|
| reference (by hand) | yes | - | - | yes | yes | 2 | yes | before quote |
| P0 (no write) | yes | 0 | none | yes | yes | 2 | yes | none written |
| P0 (no write) | yes | 3 | none | yes | yes | 2 | yes | none written |
| P3 `set content` | yes | 0 | ok | wrapper only | no | 0 | no | in wrapper |
| P3 `set content` | yes | 3 | ok | wrapper only | no | 0 | no | in wrapper |
| P1a insert at beginning | yes | 0 | ok | wrapper only | no | 0 | no | in wrapper |
| P1a insert at beginning | yes | 3 | ok | wrapper only | no | 0 | no | in wrapper |
| P1a insert at beginning | no | 0 | ok | wrapper only | no | 0 | no | in wrapper |
| P1b insert at beginning | yes | 0 | ok | wrapper only | no | 0 | no | in wrapper |
| P1b insert at beginning | yes | 3 | ok | wrapper only | no | 0 | no | in wrapper |
| P1b insert at beginning | no | 0 | ok | wrapper only | no | 0 | no | in wrapper |
| P2 insert at beginning | yes | 0 | ok | wrapper only | no | 0 | no | in wrapper |
| P2 insert at beginning | yes | 3 | ok | wrapper only | no | 0 | no | in wrapper |
| P5 insert at end | yes | 0 | ok | wrapper only | no | 0 | no | in wrapper |
| P5 insert at end | yes | 3 | ok | wrapper only | no | 0 | no | in wrapper |

| Fact | Detail |
|---|---|
| **Every write mode destroys the native quote.** P3 (`set content`) and P1a, P1b, P2 (insert at the beginning) and P5 (insert at the end) leave a 25-27 character body: the marker alone inside an `Apple-Mail-URLShareWrapperClass` blockquote. The attribution line, both `cid` references and the last words are gone. Delay 0 or 3, with or without a compose window: the same. | 14 runs, 2026-10-26 |
| **`write=ok` proved nothing.** Every write reported `ok`; only the stored draft showed the loss. | same runs |
| **The control keeps the quote.** P0 (a reply with no write) matches the reference at delay 0 and 3: quote bar, attribution, both `cid` references, last words. So the loss comes from the write, not from the reply verb. The control ran with a compose window only; a windowless reply with no write was not run. | same runs |
| **`delete` of the reply answered `-1728` (dead) on every run, windowless ones included.** Section 3c says a windowless outgoing message can survive `delete` until Mail restarts; on this run it did not. No probe draft was left at +20 s after any run. | same runs |
| **Autosave landed after 25 s on the first run.** The probe read the Drafts mailbox at 25 s and found nothing; the draft appeared afterwards. The probe waited 45 s for every later run, and each later draft was found. Section 2's "~15 s" is the lower end, not a bound. | P3 first run |
| **One `delete_draft` call timed out at 30 s** with no audit row and the draft still present. One retry a minute later deleted it. | 2026-10-26 |

Route: **`option2-both`**. No insert mode keeps the native quote, so the quote cannot be kept
without reading it and writing it back into the new body. The winning mode and delay are `none`.
For the same reason no insert phrase is recorded here, and the encoding re-run (a two-line marker
with non-ASCII text) was not run: it applies to a winning insert mode only.

Two notes for anyone who repeats this probe:

- The Drafts mailbox spans every account on the Mac. Take a new draft only when its subject
  matches the probe's own subject prefix, or the probe deletes someone else's draft.
- `drafts()` caps at 25 across all accounts. Baseline by subject in the Envelope Index instead.

### 4e. Reply text above Mail's native quote through Accessibility (#348)

Question: section 4d showed that no scripted write keeps Mail's native quote. Can the reply text go
on top of Mail's own, untouched reply through the Accessibility (AX) API, and which identity,
window check, key event and cleanup does that need? Probed on 2026-10-31 (macOS 27, build 26A434;
Mail 3901.100.1.1.12; bundle version 0.15.1) at one owner sitting, with the Mail watchdog loaded.
The probe is `05.2-proto/reply_gui_probe.py`, run as the installed bundle (`open -n`). Every stored
draft was judged by `05.2-proto/inspect_draft.py` against the owner's hand-made reply on the same
original, after the autosave wait, never by a return value. The original is the section 4d kind: an
HTML mail with about 9,200 characters, a link, two inline `cid:` images and a unique last sentence.

Identity that held the grant: the installed bundle `ren.lav.macos-apps-mcp`. macOS 27 names the
Settings pane "Privacy & Security → Device Control and Data Access" (the Accessibility list). The
owner switched the bundle on there; the only prompt was the system password for the settings
change, and no app prompt appeared. No terminal or agent host got a grant.

Route: **(a) with mechanism M2**: Mail builds its normal reply, and one Cmd-V posted to Mail's pid
pastes the reply text from a borrowed and restored clipboard. M1 failed. M3 was not needed and not
run. Route (b) was not run. Handoff: `gap-route: a`, `gap-mechanism: M2`,
`gap-no-quote: gui-replace`, `gap-cleanup: rollback-sweep`.

| Run | Mechanism | Window | Insert result | Confirmation | Quote bar | Attribution | Image refs | Last words | Marker position | Wrapper | Clipboard |
|---|---|---|---|---|---|---|---|---|---|---|---|
| hand Reply, Cmd-S (reference) | - | yes | - | - | yes | yes | 2 | yes | before quote | 0 | - |
| hand Reply All, sent to the owner's Gmail address | - | yes | - | - | yes | yes | 2 | yes | before quote | 0 | - |
| 1 | M1 (AX write) | yes | `AXSelectedText` set returned 0, nothing landed | marker not found | yes (autosave copy) | yes | 2 | yes | none written | 0 | untouched |
| 2 | M2 | yes | settle 92 ms | marker first, quote follows | yes | yes | 2 | yes | before quote | 0 | restored, equal |
| 3 | M2 | yes | settle 133 ms | marker first, quote follows | yes | yes | 2 | yes | before quote | 0 | restored, equal |
| 4 | M2 | yes | settle 80 ms | marker first, quote follows | yes | yes | 2 | yes | before quote | 0 | restored, equal |
| 5 | M2 | yes | settle 128 ms | marker first, quote follows | yes | yes | 2 | yes | before quote | 0 | restored, equal |
| 6 (empty clipboard) | M2 | yes | settle 90 ms | marker first, quote follows | yes | yes | 2 | yes | before quote | 0 | restored, equal (empty to empty) |
| 7 two-line non-ASCII marker | M2 | yes | settle 123 ms | squashed compare equal | yes | yes | 2 | yes | before quote | 0 | restored, equal |
| 8 beside a hand reply, `--activate` | M2 | yes | settle 92 ms | marker first | - | - | - | - | - | - | restored, equal |
| 9 another app in front | M2 | yes | refused without `--activate`; with it, a late paste (see below) | false settle at 4 ms (prefix marker) | - | - | - | - | - | - | restored, equal |
| 10 "Quote the text of the original message" off | M2 | yes | settle 122 ms | quote missing, exit 4 | no | no | 0 | no | before (alone) | 0 | restored, equal |
| 11 stray viewer selection | M2 | yes | settle 119 ms | quote missing, not sent | no | no | 0 | no | before (alone) | 0 | restored, equal |
| 12 Reply All, sent | M2 | yes | settle 138 ms | marker first, quote follows | yes | yes | 2 | yes | before quote | 0 | restored, equal |
| 13 whole-body replace | M2 `--replace-all` | yes | settle 157 ms | marker first, nothing follows | no | no | 0 | no | alone | 0 | restored, equal |
| 14 `set content` | windowed reply | yes | ok | - | wrapper only | no | 0 | no | in wrapper | 1 | untouched |

Runs 2 to 6 are the five M2 runs of the pass. Every restore was hash-equal to the run's own
snapshot (SHA-256 per item and per type, never the content). The owner's clipboard changed between
runs several times, so the baseline was taken again each time.

Findings that shaped the recipe:

- **A scripted `reply … opening window yes` on a tiled Mail viewer opens two new windows**: the
  closeable compose window and a 13-pixel non-closeable divider window that Mail owns. "Exactly one
  new window id" refuses there. Count only closeable new windows.
- **A fresh reply's body takes AX focus late.** An insert straight after the reply refused (no
  focused element); the focus check now waits up to 3 s for it.
- **"Starts with the marker" is not proof that the paste landed.** The marker of run 9 was a prefix
  of the marker already in the window, so the check read "settled" at 4 ms, the clipboard was
  restored, and Mail (still activating from TextEdit) ran the queued Cmd-V and pasted the owner's
  own clipboard into the reply. The settle check now also needs the body to differ from the body
  just before the key event. Nothing reached TextEdit or the hand reply.
- **A text selection left in Mail's viewer removes the quote.** With "Include selected text, if any;
  otherwise include all text" on, a scripted reply came out without a quote although "Quote the text
  of the original message" was on. Runs 10 and 11 show the two triggers. The confirmation caught
  both, so the call must refuse when the quote does not follow.
- **Mail can leave an autosave copy of a scripted reply in Drafts.** Its own timestamp was 5 s to
  70 s after the window opened; the copy was only ever looked for by a Drafts read at +45 s or
  later. It stayed after a discard (runs 1 to 6, 10, 13, 14) and after the send (run 12, whose copy
  landed before the insert and held no reply text). A hand reply to the same original, closed with
  Cmd-W and Delete, also left its autosave. A discard that beats the autosave leaves nothing (5 of 5
  below). Every leftover was deleted afterwards by message id; no tool ran a sweep as one step.
- **`delete_draft` walks the unified Drafts mailbox one Apple Event per message.** With 287 drafts and
  a busy Mail it timed out three times at 30 s, while a `messages of <account Drafts> whose message
  id is` query took 0.3 s. Filed as #521.
- **The Mail 16 layout differs from section 4d's.** See the `Layout` row.

Proven recipe (what the sitting proved; 05.2-10 to 05.2-13 build exactly this):

| Row | What worked |
|---|---|
| `Identity` | The installed bundle `ren.lav.macos-apps-mcp`, launched with `open -n`, so only that bundle holds the grant. macOS 27 pane: "Privacy & Security → Device Control and Data Access" (the Accessibility list). The only prompt was the system password for the settings change. A terminal was never granted. |
| `Accessibility check` | `AXIsProcessTrusted()`, never the prompting `…WithOptions` form. Off: it returns False with no prompt, and insert refuses ("Accessibility is off for this process") before any key event, the clipboard untouched. Back on: True with no restart of anything (each probe call is a fresh process). The daemon's own in-process read keeps its first answer for the life of the process, in both directions (05.2-13 G2), so the tools read the switch through a fresh child process on every call (`runtime.accessibility_trusted`). |
| `Window identity` | B1: the window ids before and after `reply m opening window yes [reply to all doAll]` (`m` is `«class mssg» id n of mb`, the original's Mail-internal id that `_ORIGINAL` returned; its `message id` is re-read and compared first; not yet run as the target of `reply`, 05.2-13), counting only closeable new windows (a tiled viewer adds a 13-pixel divider). B2 (`document of window` equal to the reply) never read. `id of window 1` alone never binds. A hand-opened reply in front, or opened first, was never chosen; the probe's reply can open BEHIND a hand reply. Zero new closeable windows refuses at once and rolls back: there is no delayed second read, because the device listed the reply window at the first read in all 43 opens and a late read could bind a window the owner opened in that second. |
| `Activation` | The window check needs Mail active and the reply at index 1 (`index of window id N` is 1). With another app (TextEdit, or the app the owner was using) or another Mail window in front, activate Mail and set the reply window's index to 1 first, then check again. TextEdit received nothing. "Mail is active" is read live from Mail's own process: `AXFrontmost` on Mail's application element, true only when Mail is the ACTIVE app (an unreadable value counts as not active). Three earlier reads were each wrong: `NSWorkspace.frontmostApplication` caches until the main run loop turns and so froze at its first answer in the daemon (43 of 44 reads stale); the owner pid of the topmost on-screen layer-0 window (`CGWindowListCopyWindowInfo`) follows window order, not activity, so with two displays it named another app than `lsappinfo front` in 152 of 557 reads over 300 s (review of PR #530), and an active app with no layer-0 window (a panel, a menu-bar app, Spotlight) is invisible to it. Not device-run: the `AXFrontmost` read itself. Device steps for 05.2-13: the installed daemon, another app in front, after a prior call; then two displays with a menu-bar app or Spotlight in front of the reply window (the read must say not active, and the call must activate Mail and still insert), and one with Mail active on the display whose window is not on top (the read must say active). Since macOS 14 an activation is a request, and a background agent cannot force it (#607). The window check therefore runs ONE activation script, then polls only `AXFrontmost` (an Accessibility read, no Apple Event) every 50 ms for at most 2.0 s (`_ACTIVATE_WAIT_S`; the default of D6 of Phase 05.12, not measured: section 4f, M1 and M2), then reads the window index once. A refusal names the half that failed (Mail did not become the active app in time, or Mail is active and the reply window is not its front window), says that the text was not inserted, and tells the person not to use the Mac while a reply runs and to run the call again. There is no second activation: a person who types in another app would send keys into the reply. Unit-tested with fakes; the device check is M14 of the acceptance sitting. |
| `Insert` | M2, in this order: (1) snapshot the general pasteboard; complete means every type of every item returns data; 0 items with types present refuses; 0 items and 0 types (an emptied pasteboard) is complete and restores with `clearContents`; (2) the window check (with activation), then the focus check; (3) refuse when the pasteboard `changeCount` moved since the snapshot; (4) write the text with the `org.nspasteboard.TransientType` and `ConcealedType` types; (5) `CGEventPostToPid` a Cmd-V to Mail's pid (last check to event 2 to 6 ms). Focus passes when Mail's `AXFocusedUIElement` is an `AXWebArea` whose window (`_AXUIElementGetWindow`) is the bound id. The probe waits up to 3 s for a fresh reply's body: an untested bound, because the wait on the one-call path was 21 to 28 ms, and the one insert made with no wait refused (no focused element). M1 fails: `AXSelectedText` is not settable on Mail's compose `AXWebArea` (the set returns 0 and writes nothing). M3 was not run. |
| `Confirm` | Read the body back through AX (walk the `AXStaticText` parts). Compare whitespace-squashed, because the walk drops empty lines; the quote tail compares by letters and digits only, because the walk splits one line at each inline run (a link then a period reads `example.com .`). Settled only when the body starts with the text AND changed since just before the key event. In a quoted reply that is not enough: when the fresh reply already starts with the text (a signature or Mail's first line with the same first words), any other body change (a late render, a cut read) read as settled with no paste, and `reply_all` would send. So settled also needs the body from just before the key event to follow the text, by letters and digits (`_prepended`; a cut read may hold less of the old body on either side; an empty old body is followed by nothing, and the confirm step then names the missing quote). A whole-body replace has no old body to follow: its proof is that nothing follows the text. Found by the phase-close review of 05.2 (2026-11-19); unit-tested, the device run is recorded with the 05.2 close. Quoted reply: `quote_follows` must be true (the original's tail follows the text) or the call refuses. The sitting passed the tail by hand (`--expect-tail`); a tool takes it from the original's own text (its last words, folded and squashed the same way), and an unknown tail refuses. The probe's walk stops after 400 nodes (no depth cut) and the tool reports a walk that ended early (budget or a failed AX read): on a much longer original a quoted reply refuses with "too long to check", and gui-replace never confirms on a cut walk. Triggers seen: "Quote the text of the original message" off, and a text selection left in Mail's viewer. gui-replace (no quote): no quote check; settled AND nothing follows the text (run 13: `more_text_follows` false), else refuse. Count rule (#609): the signature that Mail put into this reply can hold the original's last words, so the tail must occur MORE often after the text than in that signature (by letters and digits); one more occurrence than the signature brings is proof of Mail's quote. With a readable signature the rule only adds refusals; the whole-body replace and the cut-read branches do not change. Residual: when the signature did not read, the older check applies, and an unreadable signature that holds the original's last words still passes without the quote (D7 of Phase 05.12). The signature is compared only and never enters a refusal text or a log. Unit-tested; the device check is M15 of the acceptance sitting. |
| `Pasteboard` | paste settle: 133 ms over 5 runs; bound 1 s. The 1 s bound is calculated (at least twice the largest settle), not run: the probe waited 2 s, then held the text on the pasteboard 3 s more. After an activation Mail can run the queued Cmd-V late, at a delay that was not measured (run 9). **No restore (owner decision 2026-12-01, #610):** the tool never puts the earlier clipboard content back, on any path. The reason: after a restore, a late Cmd-V pasted the owner's own clipboard into the reply (run 9), and Mail's autosave stores such a window in Drafts; without a restore, a late Cmd-V can paste only the call's own text. So the tool skips steps (1) and (3) of row `Insert` (no snapshot, no `changeCount` check); that row records what the 2026-10-31 sitting ran. The written item carries `org.nspasteboard.TransientType` and `org.nspasteboard.ConcealedType`. These tell clipboard-history tools to skip the item; they do not change what a paste does. When the text did not settle, the insert step rolls the reply back, once. A copy by the user during the call: before the write, the call's text replaces it; between the write and the Cmd-V, the Cmd-V pastes that copy, the paste check refuses (its text names a copy during the call as a possible cause) and the reply is rolled back; after a settled paste, the copy stays. Residuals of #610, not run on a device: (1) a late Cmd-V after the refusal and the discard pastes the call's own text into the compose window that is key then; (2) with `include_quote=False`, a late Cmd-A and Cmd-V replace the body of the window that is key. For a device check: a call that wrote raises `changeCount` by 1 (derived from the 05.2-16 count of 2, one write and one restore; not run), and the clipboard then holds the call's text. |
| `Send after insert` | send by outgoing message id: works. The send ran in a later osascript than the one that opened the reply, addressed by `outgoing message id`; the outbox was empty at the first read, +20 s (Undo send delay 10 s; the outbox inside the delay was not observed). The delivered message went to the owner's Gmail address only. Mail's autosave copy survives the send (run 12: it landed 5 s after the window opened, before the insert, and was still in Drafts at +2 min; not always: at 05.2-18 no threaded Drafts row existed 76 s after the send, because Mail had removed its own autosave copy, and the Drafts result is then `none`), so after a confirmed send the call runs the `Refusal cleanup` sweep too. Section 3c's "no copy" holds for the windowless verb only. **Rule (owner decision 2026-11-01, built in 05.2-11 for `reply_all`):** `_SEND_OUTGOING` sends `outgoing message id N` with 120 s, outside every rollback and with nothing after the `send` verb (section 3); a failing send (a timeout included) is re-raised with the warning that the reply may have been sent (check Outbox and Sent before retrying; the send is never retried, because a retry could send twice) and that a Drafts copy may also be left, and is never followed by a discard or a sweep. After the send answers, the call takes the index top (`landed_by`: the window is gone, the own autosave landed before it), waits until 45 s after the window opened, then sweeps with the `Refusal cleanup` rules (the baseline rule (2), the claim window and the sending account (3), the text and the quote (6) and (7)): only the stored Drafts row proved the call's own, in the account the reply was sent from, is deleted, by its message id, in its own Drafts mailbox. The sent message creates rows of its own that thread to the original (its Sent copy and, on Gmail, an All Mail twin): a threaded row in a mailbox whose name exactly matches `mailbox_url.SENT_LEAVES` (English names and the canonical translations added by #501, D-14) (directly under the account or under `[Gmail]` / `[Google Mail]`) or in Gmail's `All Mail`, with a Message-ID, the call's exact squashed text (optionally followed by the reply's own signature, equal except for white space, then by Mail's attribution line; rule (6)) and the original's quote, is set aside: never claimed, never deleted, not a reason for `unproven`. After a send, a threaded row in the INBOX directly under an account (`mailbox_url.path(url) == "INBOX"`) whose normalized Message-ID equals that of a set-aside copy, and whose stored headers also carry a `Received` field, is the delivered copy of the same message (owner decision 2026-11-18, PM-172: every mail server on the route adds a `Received` field, and a draft and a Sent copy carry none; at 05.2-18 the delivered Gmail copy had `Received` fields and the Sent copy none; an account whose INBOX holds message rows: IMAP, iCloud, POP; unit-tested, not run on device. A Gmail INBOX holds label memberships and no rows (section 5f), so a copy delivered to Gmail is a `[Gmail]/All Mail` row and is judged by its text like the Sent copy. At 05.2-16 step D the delivered copy was such a Gmail row; read from the index on 2026-11-18, its ROWID lies above a row received 22 minutes after the send, so it was added after the sweep's read and did not cause that `unproven`, whose branch was not recorded); it is set aside the same way, whatever the order of the two rows. An INBOX row with that Message-ID and no `Received` field stays `unproven` (`inbox_row`), whatever the row order. An INBOX row with no Message-ID or with another one, an INBOX row after a refusal, and a row elsewhere with that Message-ID (a localized Drafts, `Projects/INBOX`, a user folder, a second Drafts row) stay `unproven`: the Drafts autosave may share the sent message's Message-ID, so only the INBOX counts. A Sent or All Mail copy needs no `Received` field. The postmark rule keeps a leftover draft in an account whose Drafts mailbox is its INBOX (not tried on device) from passing for the delivered copy. The delivered copy reached the Gmail account's All Mail 22 s after the send at 05.2-18 (inside the sweep's window) and was added to Mail's index more than 22 minutes after the send at 05.2-16; neither time had an INBOX row, so the INBOX rule stays unit-tested only. Every `unproven` result names its branch with one fixed code, as `drafts_copy_reason` beside `drafts_copy` (`reply_all`) and as ` Drafts check: <code>.` at the end of a refusal; a code never holds message text, a Message-ID, a url, an account id or an address. The codes of the index read: `too_many_rows` (more than 300 new rows, which are then not read; or more than 8 candidate rows: a candidate row after the eighth is not parsed, and nothing was deleted), `unreadable_row` (a new row has no readable file), `drafts_late` (a Drafts row landed after the window was gone, or the index top did not read), `drafts_not_own` (a Drafts row is not provably the call's own: another text, no Message-ID or no quote), `sent_not_own` (after a send, a Sent or All Mail row is not the sent message's copy), `inbox_row` (an INBOX row that is not the delivered copy), `other_mailbox` (any other mailbox), `several_rows` (two or more rows that could each be the call's own), `body_too_large` (the decoded body of a candidate row is longer than 2,000,000 characters: the body was decoded and measured, the strip did not run, and nothing was deleted; a candidate row is a Drafts row that is not late and has a Message-ID, or, after a send, a Sent or All Mail row with a Message-ID; no other row is measured), `combining_run` (the text of a candidate row, or a text argument of the sweep (the call's text, Mail's attribution line, the signature, the original's tail), holds more than 30 combining characters in a row, counted in canonical decomposition (U+0344, U+0F73, U+0F75 and U+0F81 count as two), the limit of Unicode's Stream-Safe Text Format (UAX #15, section 13); that text was not normalized, no body is parsed for an argument over the limit, and nothing was deleted), `header_too_large` (the value of a header field that the sweep reads is longer than 998 characters: a bound on the whole raw field value, with every line of a folded field and its fold bytes, whose basis is the 998-character line limit of RFC 5322 section 2.1.1, which a valid message id cannot pass; or the field lies outside the first 131,072 bytes of a row whose header block does not end there; or the fields that one parse reads are longer than 200,000 characters together. The sweep reads `In-Reply-To` of every new row, `Message-ID` and `Received` of a row in the thread only, and the `Content-Type` and `Content-Transfer-Encoding` fields of a candidate row (its own and those of each part), where the bound holds too. The header read does not parse the top-level `Content-Type`, so a new mail outside the thread with a long file name in that field is skipped as before. Measured reach, for a candidate row: a file name of 253 bytes, the longest a Mac allows, fits as the RFC 2231 `name` parameter of `Content-Type` (about 920 characters by the standard library's folding; Mail's own folding was not measured); a percent-encoded name over about 270 bytes outside ASCII does not fit in one field value; about 42 attachments with the longest names fit the 200,000 (42 fit, 43 are refused). Nothing was deleted), `message_too_large` (the stored message of a candidate row is larger than 50,000,000 bytes, or has more than 1,000,000 lines or more than 1,000 part-delimiter lines (lines that start with two hyphens), so it was not parsed, and nothing was deleted). The reply sweep strips `script` and `style` blocks and tags in linear time, with the output of the two older patterns (#611: 28 s before and about 0.01 s now for 256 KB of unclosed `<script ` openers; prototype run of 2026-11-20: 0 differences in 8,000 generated bodies and 200,000 crafted texts; the committed tests run 2,000 and 20,000 with the same seed; not yet compared on real stored mail). The other steps of the sweep's read are bounded too (#626): a scan for a run of combining characters before each normalization; the header read (the first 131,072 bytes of a stored file, a field value of at most 998 characters, and a `Message-ID` that is parsed for a row in the thread only, so a new mail outside the thread with an unreadable `Message-ID` no longer makes the result `unproven`); and the message parse of a candidate row (the size bounds of `message_too_large`, the same field bound, 200,000 characters of field values for one parse with a budget of its own, and at most 8 parsed rows, counted when a parse starts); and the decode of a text part (a part that declares the charset `punycode` or `idna` is not decoded: those two are domain-name encodings, and the decode of `punycode` takes quadratic time; every other text encoding of Python 3.14.5 decoded 1 MB of crafted input in at most 0.12 s, and a codec that is no text encoding, such as `zlib`, is refused by the standard library before it runs). A message was read whole when the read met the end of the file; the size from `stat` decides only the 50,000,000-byte bound, because a file can grow between the two calls. A header block that does not end inside the bytes read loses its last field, and a field or a postmark that is not found there is a refusal, never "absent". Every value that decides a delete is the standard library's value or no value: the bounds only refuse. A `text/html` or `text/plain` part of a candidate row that cannot be decoded is never skipped (`read_failed`): before #626 such a part was skipped, so a draft with typed text in a part with an unknown charset could read as the call's own copy. Charset labels that real mailers send and Python does not know (for example `x-mac-roman`, `x-sjis`, `x-gbk`, `x-euc-jp`, `iso-8859-6-i`, `viscii`, `unknown-8bit`, `cp-1252`, `win-1252`, `iso-2022-jp-ms`, `cp50220`, `euc-tw`, `x-user-defined`, `ucs-2`, `windows-949`) therefore make a `text/html` or `text/plain` part of a candidate row read `read_failed`; for a single-part copy the old result was already `unproven`; Mail writes the reply's own parts itself, so such a label on the original is not expected in the stored copy of the reply (not device-verified). Known limit: text in a part of another text type (a text attachment, `text/csv`) is not read, so typed text there is not seen. Before, one crafted mail held the one native worker: 7 s for a run of 120,001 combining marks (four times longer for each doubling), about 27 s for a header field of 100,000 dots, 3.4 s for 25,001 small parts, 7 s for a 40,000-byte `Content-Type` field of a part, 9.4 s for a 200,000-byte body with `charset=punycode`. Worst case that stays: the time of one sweep is bounded, and linear in the number of new rows (at most 300). The largest sweep built in the review of the change took 75.3 s: 292 rows of the thread at the header bounds (300 such rows take 26.8 s), and 8 candidate rows that are each a 50,000,000-byte `text/html` file with `charset=iso-8859-8` and a body of 0xFF bytes (6.3 s each: the decode runs on the whole part before the cap of 2,000,000 characters, a single-byte decode with replacement costs about 0.125 s per MB, and the row then reads `body_too_large`). A bound on the raw size of a text part before its decode is a possible later step. Evidence (prototype run of 2026-11-20, generated input): 0 differences and 0 refusals in 100,000 texts in 13 scripts and 4,000 Mail-layout bodies, in 4,000 header blocks, and in 4,000 messages of which every tenth has 1 to 100 attachments; 100,000 crafted field chains at each of three read sizes read equal or refused, 0 different; the committed tests run smaller sets with the same seed. Not compared on real stored mail; not run on device. The reply flow before the sweep still normalizes the original's text without this bound (`_quote_facts`, `compose_insert`), so a crafted original can still stall a reply before the sweep starts; that is tracked in #632. The codes of the flow: `claim_refused` (the flow's own conditions failed: the claim span, the sending account or an open compose window), `read_failed` (the parser raised on one row, or a `text/html` or `text/plain` part of a candidate row cannot be decoded or declares the charset `punycode` or `idna`: that row is `unproven` and the other rows are still judged; or the read raised something other than an index error), `delete_alive`, `delete_gone`, `delete_several` (the delete script's answers: the copy was still there, was not found, or matched several messages), `delete_failed` (the delete raised or answered something else), `sweep_failed` (after a send, the sweep itself raised). The first row that could not be set aside names the branch; INBOX rows after a send are judged last. Any other extra threaded row (another text, a trimmed quote, an unknown or case/NFD-variant Sent name, a localized Drafts, a user folder, a second Drafts row) keeps the result `unproven`. Canonical translated Sent matching has synthetic coverage; non-English device acceptance remains open. The outcome is reported beside `sent` as `drafts_copy` (`removed`, `none`, `late`, `unproven`, `unavailable`) with a plain note; a sweep failure never changes `sent` and never raises, and nothing in Sent or All Mail is ever deleted. `late` is the refusal rule applied to the send: a read under 30 s after the send answered cannot say `none`. Not yet run on device (05.2-13): whether `sender` of the outgoing message reads (and in which spelling) while the reply exists, whether `reply` accepts `«class mssg» id n of mb`, whether the sent message's Sent copy keeps the draft's Message-ID, whether Gmail's All Mail twin and a localized Sent match as described, and that the Drafts copy is gone at +45 s and +2 min. |
| `No-quote reply` | gui-replace: Cmd-A to Mail's pid, focus checked again, then the paste. The result is the marker alone, wrapper 0, threading kept (`In-Reply-To` and `References` = the original). `set content` puts the text inside the cite wrapper (wrapper 1), which delivers the stray `i` line and the self-quote of 05.2-05. The owner chose gui-replace on 2026-10-31. |
| `Refusal cleanup` | discard by outgoing message id: works (a later osascript runs `delete (outgoing message id N)`; the next read answers -1728 and the window closes). A rollback that beats the autosave leaves nothing (5 of 5, each open to discard in 1.9 to 3.2 s, Drafts clean at +45 s and +2 min). The autosave landed 5 s after a window opened and survived later discards AND the send, so a refusal after the window opened, and a send, need rollback + sweep. Timing: every leftover was seen only by a Drafts read at +45 s or later, and a sweep right after a refusal was never tested; the sweep reads Drafts at +45 s after the window opened (the proven read time), or the call reports that a leftover may still land. Scope and baseline: the copy lands in the Drafts of the account the reply is SENT FROM, which is not always the account that holds the original (spike 005: a message from a family address in the owner's inbox got a reply from that address's account), so no account and no Drafts mailbox is named in advance. The Envelope Index has no mailbox role (`mailboxes` holds a url and counters only), the draft flag in `messages.flags` was set on 1 of 287 stored drafts on the owner's Mac, and a Drafts can be localized or sit beside a user folder named `Drafts`. The baseline is therefore the highest `messages.ROWID` (the column is AUTOINCREMENT, so a new row always sorts above it), taken before the window opens, and the read covers EVERY live row above it, in any mailbox of any account; an alias original (`inbox`) or an On My Mac original needs no account for it. More than 300 new rows (a sync) are not read: `unproven`. Selector (a design rule, not run as one step: the sitting deleted each leftover by message id after such a read): a new row whose `In-Reply-To` is the original. A hand reply to the same original matches too, so delete only when ALL of these hold. (1) Exactly one candidate matches, and no new row was unreadable (the read stops at the first unreadable row; only the headers of an unthreaded row are parsed, the body of a threaded candidate only). (2) No scripted compose window that was open at the start (the `_OUTGOING_IDS` baseline, taken before the open) can autosave a reply to THIS original: an earlier `mail_reply` or `reply_all` window to the same message, or a retry after a lost answer, can autosave the same text during the wait, so no candidate could be proven this call's own. With an empty baseline nothing is read. Otherwise `_BASELINE_CLEAR` reads the subject of the original (by its internal id) and of each baseline window, and answers `clear` only when every window has a readable, non-empty subject that does NOT end with the original's (the `_DISCARD_NEW_REPLY` predicate; a `create_draft` window or a reply to another message is clear). An empty original subject, an empty or unreadable window subject, a window that is gone by then and a failed read all block: the result is `unproven` and nothing is deleted. Cost: a window the owner re-titled to match, or a hand window, is not seen here; hand windows are not scripting objects (`Id-free discard`), so (3) covers those. A `none` stays `none` beside an open window: no new row threads to the original anywhere. (3) The claim window. (a) The row is not above the `messages` top read again right after the discard answered (`landed_by`, read BEFORE the 45 s wait): a row that landed after the window was gone is not proven the window's own, so a family or hand draft that arrives later is never claimed. The cost is accepted: an own copy that the index writes after the discard is reported, not deleted. (b) The window STARTS at the reply verb: `_ORIGINAL` does the `whose message id` scan (0.1 to 0.25 ms per stored message, 5 to 12 s on a 50k Archive) and returns the original's Mail-internal id; the baseline (`_OUTGOING_IDS`, then the index top) is read after it; `_REPLY_OPEN` addresses the original by `«class mssg» id n of mb` (4 to 12 ms, spike 006) and re-reads its `message id` first. So a row that lands during the scan is older than the baseline and is never new. (c) The span from the baseline read to the moment the discard (or the send) answered is recorded; a span longer than the open's own timeout (120 s) means Mail stalled, and the row is `unproven`. (d) The row sits in the account the reply is SENT FROM: `_REPLY_OPEN` reads `sender` of the outgoing message while the reply exists ("" when Mail does not answer it), and one script (`_ACCOUNT_ADDRESSES`: each account's id and email addresses, no message) matches that address to the one account that holds it; the row's mailbox url must name that account. An unreadable sender, an address no account (or two accounts) holds and a failed read are `unproven`; the open that never answered leaves the sender unknown, so a copy found after it is reported, not deleted. A family account's Drafts is never a candidate. Residual: a hand draft of the owner's, in the SENDING account's Drafts, with exactly the call's text (and the signature Mail puts into a reply from that account; owner decision 2026-11-01) and the original's full quote, that lands between the reply verb and the discard (seconds, at most the 120 s bound) is indistinguishable from the call's own. (4) It carries a Message-ID (a delete by `whose message id is ""` would match nothing or the wrong message). (5) It sits in a mailbox named `Drafts` or `Draft`, directly under its account or under `[Gmail]` / `[Google Mail]` (never `Projects/Drafts`, never a user folder such as `[Archive 2019]/Drafts`, never a localized name). (6) The squashed text before its quote EQUALS the call's own full squashed text, optionally followed by Mail's attribution line for this original (built from the original's sender and date the way the quote is, matched anchored). The text may also be followed by the reply's own signature, then optionally the attribution: the signature is what Mail put into THIS reply, read as the `content` of the outgoing message's `message signature` in `_REPLY_OPEN` while the reply exists, and must be equal to the text after the call's text EXCEPT FOR WHITE SPACE (after NFC, white space and U+FFFC removed; punctuation, symbols and emoji are never ignored, so `text + "!!!" + signature` or `text + signature + "👍"` is a hand copy). If Mail's stored signature HTML differs from the `content` read by more than white space, the copy reads `unproven` and nothing is deleted (fail-safe; 05.2-16 checks it on device). A reply without a quote (gui-replace replaces Mail's signature too) gets no signature shape. An empty or unreadable signature allows none; a different signature, other text between, or the attribution before the signature is a hand copy; an empty or blank call text matches nothing. Owner decision 2026-11-01: the sweep deletes a draft only when it holds nothing the owner wrote — the call's own text, the signature Mail put into this reply, Mail's attribution line and the quote; never a draft with any other content. Whether `message signature` reads on a scripted reply is a 05.2-16 device step (an unreadable one keeps the rules without the signature: `unproven`, nothing deleted). Text that merely starts with the call's text is a hand reply ("Hi" against "Hi Jane, ..."; review of PR #530, which found the first fix still deleted it). (7) It carries the original's quote and nothing after it: the text after the call's text ENDS with the tail the insert confirmed (the original's last six words), compared by letters and digits (`runtime._alnum`), or, for `include_quote=False`, nothing at all follows the text. Before that compare the sweep drops Mail's inline-image placeholder inside the quote only, from the first `<blockquote` to the last `</blockquote>` (owner decision 2026-11-18; the same element before the quote, below it, or in a quote that is not closed stays text): an element in exactly one of the two forms of `Layout`, case-sensitive, with no tag inside, whose text, unescaped and with white space at both ends removed, is one `<…>` token that holds a character that is not white space. A typed `<x.png>`, any other element or spelling (another attribute, other quotes, upper case, an id that does not start with `cid:`), a `cid:` span that holds a tag or more than one token, and anything before the quote stay text, so such a copy reads `unproven`. Because the compare reads letters and digits only, a token with none (`<>`, `< >`) is proven with or without this rule. If Mail changes the form, the result goes back to `unproven` (fail-safe). Before this rule every reply to an original that ends with an inline image read `unproven` (05.2-18: `sent_not_own`). The call pastes only at the top, so its own copy never has text below the quote; a PS or a signature below the quote is a hand copy. A trimmed or removed quote is a hand copy. Cost, loud: a draft whose original has trailing text that is not in `content` reads `unproven`. Residual: an inline answer inside the quote that leaves the tail last is still taken for the call's own. An empty copy, an attribution-only copy, a copy in a localized or label-backed Drafts and any other text are reported as a copy that may be left, never deleted (owner rule: leave nothing, never touch what is not provably ours). The `.emlx` of a row is looked up only in the `V*` folder of the Envelope Index that was read (a ROWID means nothing in another version's tree). The AUTOINCREMENT claim above is checked at run time, once per index file, from `sqlite_master`; an index without it makes the sweep unavailable. A refusal that cannot read the index (no Full Disk Access) says a copy may still land up to about a minute after the window opened, and where to look. A discard that ended less than 30 s before the index snapshot of the read (the sitting proved 35 s or more; the gap is counted to the moment before the read starts, not to the end of reading the files) cannot say "nothing was created" either, and neither can a late read after a discard that was not proven. The refusal text follows what happened: after a proven discard it names only the Drafts copy that may be left, not an open window; after an unproven discard that still deleted a copy it says so. Delete with `messages of <the Drafts the copy sits in> whose message id is …` (0.3 s), never with `delete_draft`'s walk of the unified mailbox (#521); `delete` clears the source asynchronously (section 5c), so the script re-counts once after one `delay 3`. Whether Drafts clears within 3 s is a 05.2-13 device step. |
| `Id-free discard` | id-free discard: works. With the outgoing ids taken before the reply, the call finds the new outgoing message and discards it (-1728, window gone, Drafts clean at +45 s and +2 min). It spares a Cmd-N window and a hand reply, which are not scripting objects. |
| `Layout` | Mail 16 has no "Include original message text". The switch is Settings → Composing → Responding → "Quote the text of the original message" (Message format: Rich Text). The account's signature ("place above quoted text") did not appear in hand or probe replies at 05.2-09; at the 05.2-13 sitting the sending account's signature did appear between the text and the quote, seen in a compose-time copy as `div#AppleMailSignature`, and every own copy and sent twin read `unproven`; rule (6) now accepts the reply's own signature (05.2-16 checks it on device). That id is Mail's compose-time editing marker (Mail's compose code removes it from HTML it copies out of the editor and when the signature text changes), and the delivered HTML of the 05.2-16 reply carried no element with that id. The sweep compares the signature by its text (`_is_own`), never by the id, and the device check finds the delivered signature by its text before the first quote (the probe's `sig-check`). The probe text lands at the owner's own typing offset (marker at HTML offset 154 in both). **Inline-image placeholder (05.2-18, 2026-11-18):** in a stored reply Mail's quote holds, in the place of each inline image of the original (`<img src="cid:…" alt="<file name>">` in the original's HTML), one element `<span id="cid:…">&lt;file name&gt;</span>` in Sent and delivered copies, or `<span class="AppleTemporaryEditingElement" id="cid:…">&lt;file name&gt;</span>` in drafts and autosaves (the compose-time form, like `AppleMailSignature`). A count-only scan of the evidence folder the same day: 21 files, 42 spans, 30 in the class form, 12 in the id-only form, none in another form; all double-quoted, the class always before the id. The compose-time AX text holds no placeholder: `quote_follows` passed on the same original. |
| `Delivered text/plain` | The delivered Reply All (run 12): the `text/plain` part starts with the marker, has no stray `i` line, no quoted marker, and 0 U+FFFC, equal to the hand reference. The HTML route checks (marker before the quote, wrapper 0, marker outside the blockquote, attribution, both `cid` references) equal the owner's own hand Reply All. |

Two sends left the Mac, both approved by the owner and both to the owner's Gmail address only:
the hand Reply All and the probe's run 12. Every other reply was discarded. Every autosave copy,
run 12's after the send included, was found by a Drafts read at +45 s or later and deleted by
message id. At the end Drafts held nothing new, no compose window was open, and Accessibility was on.

### 4f. Measurements for the quote check and the HTML strip (#609, #611)

Run on 2026-11-21 (macOS 27.2.1, build 26B131; Mail 3901.200.71.1.16; the installed bundle,
release 0.16.1) with `05.12-proto/sitting1_probe.py`, started as the installed bundle, with the
Mail watchdog loaded. Nothing was sent. Owner decision of the same day: the timing measurements
of the plan are not run; clipboard and activation timing count as fine until a bug report.

| Measurement | Result |
|---|---|
| M6 (#609): is the signature text in the Accessibility text of a reply? | **Yes.** One scripted reply to the scratch original in the signature account: `message signature` read (58 characters), and its letters and digits occur in the body that the Accessibility walk returns (7,448 characters). So the quote check cannot take "text follows the reply text" as proof of Mail's quote: the signature follows it too. |
| M9 (#611): the old and the new HTML strip on stored mail | **0 differences.** 156 stored files of the Sent and Drafts mailboxes of the signature account, 156 parsed, 140 with HTML, 0 different, 0 errors, the whole set inside the time budget. For 6 files the body was over 100,000 characters, so the old strip did not run and they were not compared. |

The same run opened the reply with the Phase 05.2 scripts in the id form (`tell application id
"com.apple.mail"`): the open bound one new closeable window, the focus check passed in 22 ms,
the discard answered -1728, and Drafts held no new reply row at +30 s and at +3 min.

Not verified:

- M1, M2 (#607): the time from the activation script to an active Mail, and which half of the
  window check was false. Not run. The poll bound stays the default of 2.0 s.
- M3, M4, M5 (#610): the paste settle time while Mail is busy, Cmd-V on an emptied pasteboard,
  and a key that Mail runs after a stop. Not run. The settle bound stays the default of 1.0 s.
- M7, M8 (#585): how an app name and a bundle id resolve while the app is closed. Not run on
  release 0.16.1; the id-form scripts are checked on the next signed build.

## 5. Addressing a mailbox by name

Verified 2026-07-31 (#146), probing every branch against real accounts.

| Fact | Detail |
|---|---|
| `mailbox "<path>" of account` takes the mailboxes.url path **DECODED**, with `/` separators. | `mailbox "[Gmail]/Spam" of acct` → 80 messages. The encoded spelling `"%5BGmail%5D/Spam"` does **not** resolve — this is the same decoded-vs-encoded split as #144, from the other side. |
| `name of <mailbox>` returns the **LEAF ONLY**, never the path. | Spam's name is `"Spam"`, and `mailbox "Spam" of acct` then **fails** — the nesting lives in `container`, so a name read back from Mail is not a usable address. Round-trip the url, never a name. |
| `mailboxes of <account>` returns the account's mailboxes **flat**, nesting erased. | So "find the mailbox named X" cannot distinguish `[Gmail]/Drafts` from a user folder `Drafts`. |
| An account is addressable by `first account whose id is "<uuid>"` — the uuid is exactly the segment in mailboxes.url. | Unknown uuid raises `Can't get account 1 whose id = …`, unknown folder raises `Can't get mailbox "Nope" of account …`. Both fail loudly; neither silently falls back to another mailbox. |
| **On My Mac mailboxes hang off the APPLICATION, not an account** — `mailbox "Outbox"` inside `tell application id "com.apple.mail"`. | `every account` never lists that store, so its `local://` uuid would never resolve through the account path. It needs its own branch. |
| A mailbox reference **returned from a handler survives the `tell` boundary** and is usable in the caller's own `tell` block. | Verified against a real filed message: `set mb to my mailboxFor(…)` outside, `messages of mb whose message id is mid` inside. This is what lets one shared resolver serve every id-addressed script. |

## 5b. Creating, moving and deleting mailboxes

Verified 2026-08-03 (#78/#159), probing every branch against real accounts. **Three of
these contradict what `Mail.sdef` reads like** — the dictionary is not the device.

| Fact | Detail |
|---|---|
| **`move {a, b, c} to mb` — an AppleScript LIST — raises -1700 and moves NOTHING.** | `Can't make {…} into type specifier`. The `list="yes"` direct parameter that makes a batch look like one Apple Event is inside a **commented-out block** of `Mail.sdef`; the live definition is a singular `type="specifier"`. `whose message id is in {…}` fails identically. So a batch is **N events in one script**, never one event — which is what the 25 cap and the raised host-side timeout exist for. The failure was atomic: 0 of 3 moved. |
| `move <one ref> to dst` and `move (messages of src whose message id is "…") to dst` both work. | The `whose` form re-evaluates per iteration, so it is immune to the moved-out-of-the-collection reference rot in §6. |
| **A cross-account `move` is a TRUE move: source 0, destination 1, stable after 45s and in the Envelope Index.** | Mail.app's own UI **drag** copies — that is where #140/#153's ~3.9k duplicates came from — but the `move` verb does not. So there is no copy → verify → delete-source dance to build. Verify anyway: `move` on a 0-match `whose` is a silent no-op. Exception: OUT of a Gmail label folder it left a copy (§5f, #291). |
| `make new mailbox with properties {name:"a/b"}` **auto-creates the missing parent**, at application level and via `at end of mailboxes of <account>`. | So nesting needs no per-level loop. |
| It returns **`missing value`** — there is nothing to read the new mailbox's address back from. | Combined with "the `mailbox` class has no url property" and "the Envelope Index does not know it exists until Mail syncs", all three possible sources are blind. The address must be **synthesised** (`<scheme>://<uuid>/<name>`), which works because the path is percent-DECODED before use. |
| **`make new mailbox at <account> …` (the bare `at acct` form) raises a coercion error AND CREATES THE MAILBOX ANYWAY.** | Reports failure, leaves a folder behind. Only the `at end of mailboxes of <account>` form is safe. |
| `mailboxes of <account>` omits container-only parents. | Creating `a/b` over IMAP makes `a` a `\Noselect` folder; `mailboxes of acct` then lists `b` (with `container` → `a`) and never `a`. Refines §5's "returns flat": it is **leaves plus selectable top-level**, not everything. |
| **`delete <mailbox>` is NOT scriptable — -10000 (`AppleEvent handler failed`) in every form**, by name, by `first mailbox whose name is …`, on a local or an account mailbox. Re-verified 2026-08-13, including with the mailbox's on-disk folder already deleted. | So `create_mailbox` has no scripted undo; removing a mailbox is a Mail.app UI action. Do not build a delete_mailbox tool against this. |
| **A LOCAL (On My Mac) mailbox CAN be removed outside the UI** — verified 2026-08-13 removing `171Probe`: quit Mail, `rm -rf` the `.mbox` under `~/Library/Mail/V10/<local-uuid>/`, AND remove its entry from `.mboxCache.plist` in the same directory (`plutil -remove mboxes.<name>`), then relaunch. Deleting only the `.mbox` is NOT enough: the mailbox keeps appearing in the sidebar and in `every mailbox` across restarts, fed by the cache plist — Mail does not reconcile against the missing folder and does not recreate it. | Empty-mailbox-only manoeuvre by policy (bytes in a removed `.mbox` are unrecoverably gone), and a stale `mailboxes` row lingers in the Envelope Index — inert, and Mail's own DB is not ours to write. This is a documented recovery path for probe litter, not a delete_mailbox tool: it requires quitting Mail, which no tool may do. |
| Opening a backup `.eml` whose Message-ID is **still in the store** is a silent no-op — no window, no error. | Mail dedupes by Message-ID. So "the backup won't open" reads as a corrupt-file failure when the file is perfect. Verify a backup by rewriting its Message-ID first; with a fresh id both a full and a `.partial`-derived `.eml` open normally. |

## 5c. Deleting a message — and why there is no permanent delete

Verified 2026-08-05 (#80), against real messages in `Personal/macos-apps-mcp-test`. **Four of
these contradict `Mail.sdef`**, and together they cut a scoped feature: a targeted permanent
delete cannot be built.

| Fact | Detail |
|---|---|
| `delete <message>` in an ordinary mailbox is a **MOVE TO THAT ACCOUNT'S TRASH**, and the message stays addressable there. | Source 1→0, Trash 0→1, and `messages of trash mailbox whose message id is …` finds it afterwards. This — not any erase verb — is what `trash_mail` is built on. |
| **`delete` is ASYNCHRONOUS on the source side.** At t0 the source still counts the message; it clears by t3. The Trash side is populated immediately. | Measured t0/t3/t10 in one script: `t0 src=1 trash=1`, `t3 src=0 trash=1`. So a delete must be verified by **present-in-Trash** (immediate and reliable), never by absent-from-source at t0 — the opposite of `move`, which verifies synchronously on both sides. Verifying a delete the way `move_mail` verifies a move reports a clean failure on a delete that worked. |
| **`delete` on a message ALREADY IN TRASH is a silent no-op.** | Both `delete (first message of mb whose …)` and the collection form `delete (messages of mb whose …)` return cleanly and remove nothing; the message is still in Trash 5s later. Re-verified on a freshly restarted, healthy Mail after the first run overlapped a crash window. **Trash is terminal for AppleScript.** |
| **`set deleted status of <message> to true` raises -609 (`Connection is invalid`)** — on a healthy Mail, in a mailbox whose store is open, where READING the same property on the same message succeeds. | `Mail.sdef` line 577 declares `deleted status` with no `access="r"`, i.e. writable. It is not. The read/write asymmetry is the tell: `read deleted status=false` then `write ERROR -609` in consecutive statements. |
| **`delete` returning cleanly and removing NOTHING is a symptom of a SICK Mail, not a property of the verb** (#164, resolved 2026-08-06). The 2026-08-05 evidence — 2 of 10 sets dropped, ~56 s per set — was collected in a session that took **19 crashes** and spent time in the §8b crash-loop. Re-measured on a freshly restarted Mail: **0 failures in 232 delete-observations**, and ~50x faster. | Two arms, both on 2026-08-06. FAST: 200 deletes in a 10-message mailbox, 0 reported failures and **0 silent drops** against an independent post-count, 0.57 s each. SLOW: 32 sets in `Personal/Gaming` — the very mailbox #164 was found in, 3,454 messages — 32/32, **0.98 s per set against the 56 s baseline**. The clincher: the one message that had failed TWICE (`1bc5d9cb…`, still 2 copies a day later) collapsed in ~1 s in that run. Nothing about the message, the mailbox or the batch size ever predicted it; Mail's process health did. |
| So the mitigation is **restart Mail, then re-run** — not a code change, and above all not a retry loop. | **Never "fix" this with a retry loop inside the script** (facts §8: bounded waits only) — retrying belongs at the CLI, where re-running IS the retry and a human is watching. What earns the trust is the VERIFICATION, which was never the weak part: all 3 historical drops were caught and reported as `ERROR expected 1 copy to survive but 2 remain`, and the 2026-08-06 arms add 232 observations with zero silent drops. A dropped delete is loud and is a no-op — never a wrong delete. |
| `Mail.sdef` has **no `erase` and no `expunge` command** at all. The full verb list is GetURL, bounce, check for new mail, delete, duplicate, extract address/name from, forward, import Mail mailbox, mailto, move, perform mail action with messages, redirect, reply, send, synchronize. | With `delete`-in-Trash a no-op, `deleted status` unwritable and no erase verb, **there is no scriptable targeted permanent delete.** Emptying Trash stays a human act in Mail.app — which is also why `empty_trash` was cut from #80. Do not build a permanent-delete tool against this; prove it changed before trying again. |
| **`trash mailbox of <account>` raises -1728 for EVERY account**. `Mail.sdef` (read on 2026-11-21, macOS 27.2.1, build 26B131) declares `drafts mailbox`, `junk mailbox`, `sent mailbox` and `trash mailbox` on the application and on the message viewer, not on the account class. | Only the APPLICATION-level `trash mailbox` works, and it is the unified **"All Trash"** across accounts. So an account's own Trash cannot be read from Mail; get it from the Envelope Index (`mailboxes.url`), whose per-account spellings differ — `…/Trash` (IMAP), `…/Deleted%20Messages` (iCloud), `…/%5BGmail%5D/Trash` (Gmail). |
| **`move` OUT of the unified `trash mailbox` accessor does the move and then CRASHES Mail** — and the caller hangs, host-side timeout and all. | The messages did land in the destination (verified in the index afterwards), then Mail died with the §10 assertion and the `run_osascript` call never returned — an MCP client aborted it at **1800s**, far past `_MOVE_TIMEOUT=300`. A dead Mail mid-Apple-Event does not surface as a timeout. So an undo must move back **from the message's own account Trash url**, read out of the index, never from the unified accessor. Counting through the unified accessor is fine; moving through it is not. |

## 5d. Cross-account copies are the SAME message with DIFFERENT bytes (#153)

Verified 2026-08-06 over all 3,948 cross-account duplicate sets on this Mac, plus a
400-set body comparison and a negative control. This killed #153's inherited identity
rule.

| Fact | Detail |
|---|---|
| **`size + date_sent` — #140's byte-identity gate — agrees on only 1.2% of cross-account sets.** 1.1% of the 3,926 Google+Personal ones. | `date_sent` matches essentially always (it is a header); `size` almost never does. Gmail rewrites headers in transit (`X-GM-*`, extra `Received:`) without touching a word of the content. #140's gate is right *within* one mailbox, where every copy came off one server — it does not survive the crossing. Gating #153 on it would have shipped a cleanup that declines 99% of the garbage it exists to remove. |
| **The extracted BODY matches on ~100%** — 397/397 Google+Personal sets in a 400-set sample, every copy readable. | And it is local, thanks to #119: a `.partial.emlx` holds a complete body 99.47% of the time, so this needs no IMAP. Sets where the bodies genuinely differ are real (33 of 3,948) and are exactly the forwarded/edited copies #153 said must never be collapsed. |
| **A body hash is NOT an identity on its own.** Negative control over 792 distinct Message-IDs: 784 distinct hashes, i.e. **6 real collisions** — all bulk-sender templates (the same newsletter sent twice). | So Message-ID stays the key and the hash is only ever the CONFIRMATION on copies that already share one. Run the control before trusting a 100%: a broken extractor returning a constant looks identical to a perfect match rate. |
| A cross-account delete lands the loser in **its own account's Trash**, and does not perturb the keeper. Verified per message on two accounts, and **re-checked after an IMAP round and a full Mail quit+relaunch**. | Google: loser left `[Gmail]/All Mail` for `[Gmail]/Trash`, keeper untouched in Personal — so the archive-vs-trash suspicion is answered, deleting a Gmail label copy did NOT remove the message elsewhere. iCloud: loser left `Sent Messages` for `Deleted Messages`, its own spelling. |
| A loser **already in a Trash mailbox must not be targeted at all**. | §5c: `delete` on a message already in Trash returns cleanly and removes nothing. Targeting them manufactures guaranteed failures that read exactly like #164's dropped deletes — and the copy is already where a delete would put it. The first cross-account dry run turned up 6 of these. |
| The two planes disagree on Message-ID spelling and **the mismatch fails SILENTLY**: sqlite stores `<a@b>`, AppleScript's `message id` reports `a@b`. | Feeding index ids straight to the delete/verify scripts matched nothing and reported every keeper missing — no error, just a pass that did nothing and a verification that cried wolf. Normalise with `mail_addressing.bare_id` at the boundary. Caught on device; a green suite did not. |

## 5e. A unified accessor AS A MOVE DESTINATION — the census (#171)

Verified 2026-08-11 on one throwaway draft, every leg reversed and re-located through the
Envelope Index. #171 was filed as "a unified accessor cannot be a move destination". **That
premise is wrong.** Four of the five worked on the first try; the reported failure was the
`local://` SOURCE, not the destination.

The one line that explains all of it: **a unified accessor is a `container` with no
`account`** — `account of drafts mailbox` raises *"Can't get account of drafts mailbox"*,
where a concrete mailbox answers with its account. So `move … to <unified>` has no store of
its own to file into and uses the **source message's own account's** mailbox of that role.

| Source | `to_mailbox` | Result |
|---|---|---|
| `imap://B88…/Drafts` | `inbox` | **ok** → `imap://B88…/INBOX` |
| `imap://B88…/Drafts` | `sent` | **ok** → `imap://B88…/Sent%20Messages` |
| `imap://B88…/Drafts` | `junk` | **ok** → `imap://B88…/Junk` |
| `imap://B88…/Drafts` | `trash` | **ok** → `imap://B88…/Deleted%20Messages` (no crash — §10's crash is moving **out** of the unified trash, not into it) |
| `imap://B88…/INBOX` | `drafts` | **ok** → `imap://B88…/Drafts` |
| `imap://B88…/Drafts` | `drafts` | no-op — *"the message is in BOTH mailboxes … this was a COPY, not a move"* |
| `imap://B88…/INBOX` | `inbox` | no-op — same status |
| `local://A20…/171Probe` | all five | no-op — *"move returned cleanly but the message is not in the destination"*, message untouched |

Two failure classes, and they need different handling:

- **`local://` source.** The On My Mac store has **no** inbox/sent/drafts/trash/junk, so the
  unified name resolves to nothing for it. Same root cause as #80's `trash_mail` refusal for
  a local message — one store, no system mailboxes. `move_mail` now **refuses this at the
  boundary**, before any Apple Event.
- **Self-move** (the unified container already includes the source). A genuine no-op that the
  post-verify misreports as a COPY. Deliberately not refused: recognising a concrete url's
  ROLE needs a per-account five-role url map, and the leaf-name shortcut that would avoid it
  (`Sent Messages` / `Deleted Messages` / `[Gmail]/Trash`) is the per-locale name table #61
  deleted. Nothing moves, nothing is lost, the status is loud — it just uses the wrong words.

Also learned on this pass, both about `outgoing message`, both §6-class:

- **`delete <outgoing message>` must iterate in REVERSE by index.** Forward iteration over
  `every outgoing message` invalidates the reference after the first delete — *"Can't get
  item 2 of every outgoing message"*, exactly §6's mailbox trap on a different class.
- **`close <compose window> saving no` reports success and leaves the window open.** It ran
  clean for three windows and all three stayed. Deleting the underlying `outgoing message`
  discards the content; the empty window shell is a ⌘W for the human. So a probe that opens
  compose windows cannot fully sweep its own litter from a script.

## 5f. Gmail membership is not the physical message location

Observed in user-supplied V10 Envelope Index schema and read-only counts on
2026-10-02. Gmail INBOX had **0 direct message rows but 82 live label memberships**
(10 unread); Sent Mail had 0 direct rows and 6,486 label memberships. All 58,001
label records referenced existing messages and mailboxes. These are raw row counts,
not a verification of deduplicated totals or of a patched live server.

- `labels.message_id` references **messages.ROWID**, not `messages.message_id` or
  `global_message_id`; `labels.mailbox_id` references `mailboxes.ROWID`.
- Mail's `after_insert_message` and label counter triggers define membership:
  direct rows count when `mailboxes.source IS NULL`; label rows count only when
  `mailboxes.source = messages.mailbox`. Merely unioning every label can include
  relationships outside the mailbox's backing store.
- Logical reads must follow those memberships. The on-disk `.emlx` location remains
  `messages.mailbox`; expanding backup/file-location queries to label URLs would
  point at files that need not exist there.

**Device-verified 2026-10-06** on macOS 27.0.1 against one Gmail account:

- Mail's own triggers `after_insert_message`, `after_insert_label` and
  `before_delete_message` use exactly this membership rule.
- With the rule, overview counts equal `mailboxes.total_count` / `unread_count` on all
  4 label-backed mailboxes (Inbox, Sent Mail and 2 custom labels); the other 152
  mailboxes read unchanged.
- Backup consequence: a label folder is never a physical row, so the recover plane's
  location query never matches it; `locate` now prefers the row in the target's own
  account and only then the first row — 272 of 1,056 label members had a copy in
  another account that the old fallback picked.

**Device-verified 2026-10-06 (#287) — a move from a label folder is a copy.**

- A `move_mail` from a Gmail label mailbox to INBOX, through the real daemon, added the
  INBOX label and kept the source label. It stayed that way for 5+ minutes.
- The tool's own post-check reported the message present in BOTH mailboxes and
  deleted nothing; `mail_undo` answered that it had no messages to restore.
- Rule: a mailbox with `mailboxes.source` set is refused as the source of `move_mail`
  and `trash_mail` before any native call, dry runs included. Widened by #291 (below):
  in an account that holds labels, a folder with no stored row, or a url the index does
  not know, is refused too.
- `trash_mail` from a label was not run; it is refused by extension.
- A route from a label ships only after a device run shows the source label gone. The
  #291 run (below) did not: the label came back.

**Device-verified 2026-10-07 (#291) — moves into and out of a label.** One throwaway
message, sent from andrei@lav.ren to itself. Accounts: Personal (plain IMAP) and Google.
Code: develop 70186a1, before the #291 refusals. Mail watchdog running. Mail was slow
(health read 5.9–10.8 s against the 2.0 s cap, from memory paging), so the run is labelled
slow. N = 1 per test. Each test was observed at +20 s, +2, +5 and +15 min. T1 and T2 did
not change across their observations; T3 changed between +20 s and +2 min, then held.

| Test | Tool status | What Mail and the index showed |
|---|---|---|
| T1: Personal INBOX → a new Gmail label (no `source`, not indexed before the move) | `ok` | A move. The Personal INBOX row was gone (the Sent copy from the send stays); Gmail had one All Mail row with the label. |
| T3: `mail_undo` of T1 (the label → Personal INBOX) | `ok` | A copy. At +20 s the message was gone from Gmail. At +2 min it was back: a new All Mail row with the label kept; Gmail Trash unchanged. |
| T2: Gmail All Mail → Gmail INBOX | present in BOTH | INBOX gained the message; All Mail and the other label kept it; Gmail Trash unchanged. |

- Outcome: in every run (#287 within Gmail, health not recorded; #291 T3 to another
  account on a slow Mail; the 2026-10-09 rerun on a healthy Mail, below), a move out of a
  label left the message in that label, and in T3 the tool's own check read `ok`. So it is
  not a slow Mail dropping the delete (§5c, #164). The refusal holds.
- Gmail's side: this account has Auto-Expunge on ("Immediately update the server", the
  default; read from Gmail web by the operator, 2026-10-07), and Google documents that
  "You can find messages you delete from an IMAP folder in your 'All Mail' label in
  Gmail" (https://support.google.com/mail/answer/78892, read 2026-10-07). So a delete
  that reached Gmail would have removed the label at once; in T3 the label stayed, so
  the delete did not reach Gmail. And even when it does, the message stays in All Mail:
  a move out of a label to another account cannot leave one copy.
- So `mail_undo` cannot reverse a move into a label: its route is a move out of the label.
  No other undo route was run (for example a cross-account move from the All Mail row).
- T2 matches a label add, and also a dropped source-side delete on a slow Mail. A healthy
  run may trash the message instead (a delete from All Mail lands in Trash, §5d).
- A label made by `create_mailbox` had `source IS NULL` and `total_count = 0` for the whole
  run (38 min, one label). The index had no row for it before its first message (O0) and
  had one 45 s after T1. So the label check does not rely on `source` alone (Rules below).
- Reads share the blind spot, run on the real index at T2+15m: `mail_overview` showed
  the new label at 0, and a `mail_search` scoped to it found nothing, while Mail listed
  the message there. Mail's own counter also said 0, so a parity check against it cannot
  see this. Since #299 the reads count such a label by the label guard's rule (Rules
  below): a mailbox with no `source` that stores no message row counts a `labels` row
  whose message lives in the same account. Mail's own counter still says 0 for it. A
  parity check against `total_count` therefore cannot see it (Mail's counter is 0);
  compare it against an AppleScript count instead (AGENTS.md). The new read is
  unit-tested and has not run on device yet.
- Cleanup: `trash_mail` from Personal INBOX, Personal Sent and Gmail All Mail (each a
  physical folder), all `ok`. Gmail Trash gained the message, its INBOX and label
  memberships were gone, and Gmail INBOX was back to 13 messages (held to +15 min). Mail's
  pid did not change during the run. The operator removed the empty label by hand (a
  mailbox cannot be deleted by script, §5b), and its index row went with it.
- Not run: a move into or out of an established (sourced) label across accounts, and a
  cross-account move into or out of All Mail. Not recorded: Gmail's "expunged from the
  last visible IMAP folder" action; the message stays visible in All Mail here, so it
  does not apply.

**Device-verified 2026-10-09 (#291 T3 rerun) — the same undo on a healthy Mail.** One
throwaway message, sent from andrei@lav.ren to itself. Accounts: Personal (plain IMAP) and
Google. A new label `mcp-291-rerun`, made by `create_mailbox`. Code: develop 70186a1 (the
move and the undo before the #291 refusals), run in-process with a scratch state dir. Mail
watchdog running. Health read (one bulk read of the Fiction INBOX ids, cap 2.0 s): 1.35,
0.65, 1.62 and 1.56 s across the run, so the run is labelled healthy. N = 1.

| Step | Tool status | What the index and Mail showed |
|---|---|---|
| T1: Personal INBOX → the new label | `ok` | A move, at +20 s and +2 min: the Personal INBOX row was gone; Gmail had one All Mail row with the label; Mail counted 1 in the label. |
| T3: the undo of T1 (the label → Personal INBOX) | `ok` | At +20 s: the Gmail row was gone, Personal INBOX had a new row, Mail counted 0 in the label. At +2 min: a **new** Gmail All Mail row (a new ROWID) with the label; Mail counted 1 in the label. Held at +5 and +15 min. |

- Decided: on a healthy Mail too, a move out of a label leaves the message in Gmail with
  its label, and Mail's next sync brings it back as a new row. With Auto-Expunge on (above),
  the delete does not take effect on Gmail. Not measured: Mail's IMAP commands (whether it
  sends no delete, or one that Gmail ignores).
- Cleanup: `trash_mail` from Personal INBOX, Personal Sent and Gmail All Mail (the reply
  and the forward below included), all `ok`; at +2 and +15 min every copy was in a Trash
  and the label had 0 memberships. The empty label is left for the operator to remove by
  hand (§5b).

**Rules (#291).**

- A label folder is matched on account uuid + decoded path, case-insensitively — the key
  `mailbox_args` addresses — so `%5BGmail%5D/Sent%20Mail`, `[Gmail]/Sent Mail` and a
  re-cased url are one folder.
- A canonical name is refused as the `move_mail` source: a unified name spans accounts,
  resolves to a label folder for a Gmail message, and a move out of the unified Trash
  crashes Mail (§5c).
- A label folder is refused as the `move_mail` destination, and so is a canonical
  destination when the source account has label folders (§5e: a unified name files into
  the source account's mailbox of that role).
- `mail_undo` of a receipt whose destination is a label folder or a canonical name is
  refused, with how to restore by hand.
- A label is: a mailbox with `mailboxes.source` set; or, in an account that holds labels
  (a sourced mailbox, or a `labels` row whose message lives in the same account), a
  mailbox with no stored message row, or a url the index does not know. Accepted false
  positives, refused on the safe side: an empty physical folder (Drafts, an emptied Trash
  or Spam) and a mistyped url.
- A route into or out of a label ships only after a device run shows a working undo on a
  healthy Mail.

**Device-verified 2026-10-07 (#291) — the other Mail tools on a label folder.** Code at
develop 70186a1, one Gmail account, macOS 27.0.1, Mail watchdog running.

- `mail_body` reads a message from the INBOX label, the `[Gmail]/Sent Mail` label and a
  custom label: `whose message id` inside the label mailbox finds it.
- `mail_attachments` with `message_id` lists the attachments from the INBOX and Sent
  Mail labels.
- `update_mail_status` sets and clears `flagged` on a message in a custom label; a fresh
  read confirms each state. The message was restored.
- `save_mail_attachment` from the INBOX label writes the whole file (79,229 bytes, equal
  to the reported size).
- 2026-10-09, daemon 0.14.2, one throwaway message in a custom label, Mail healthy (the
  rerun above). Judged on the delivered messages, sent to andrei@lav.ren only:
  - `mail_reply` opens a threaded draft in the Personal account's Drafts: From and To
    andrei@lav.ren, `In-Reply-To` and `References` = the original. After `delete_draft`
    its compose window stays open; closing it is a ⌘W for the human (§5e).
  - `reply_all`: the dry run named only andrei@lav.ren; sent; the outbox drained in about
    15 s. Delivered `Re: …`, From andrei@lav.ren, To andrei@lav.ren only, `In-Reply-To` =
    the original; the body is the reply text plus the quoted original.
  - `forward_mail` to andrei@lav.ren: sent from Mail's default account (andrei@lav.ren).
    Delivered `Fwd: …` with the full original body. The message had no attachment, so
    attachment fidelity (§4) was not re-tested here.
  - Neither send left a draft (0 rows; compare §3c).
- Seen once: Mail can disagree with itself about a message that earlier label moves
  touched. In the test label, the index gave row 77215 the subject and Message-ID of one
  message, and its `.emlx` held another. The first `mail_body` for the index's id
  returned the other message's body; one minute later the same call answered "no
  message with that message id". This tool never writes into `~/Library/Mail`, so the
  wrong body came from Mail. A check of Mail's own `message id` cannot catch it: the
  `whose` filter matched, so Mail reported the stale id at that moment.

## 6. Addressing and iteration

- **`whose` is unreliable on the Drafts mailbox** — raised -1728 on a draft that demonstrably
  existed. Address drafts by iterating `message i of dm` and comparing `message id`.
  On an account's own Drafts mailbox (probe of 2026-11-21, macOS 27.2.1, build 26B131; scratch
  drafts made by `create_draft`, their compose windows closed first): `messages of <that
  account's Drafts> whose message id is` found exactly one draft in 5 of 5 single runs with Mail
  idle and in 5 of 5 runs after a sync start, for an IMAP account, an iCloud account and a Gmail
  account. Worst time 268 ms; highest `mail_cpu` in the sets after a sync start 70.9, 116.9 and
  86.2. The draft's row was in the index at most 4.8 s after the `create_draft` call started.
  The Gmail draft had one live index row at first, and two rows with its Message-ID about a
  minute later: one in `[Gmail]/Drafts` and one in `[Gmail]/All Mail`. Not verified: an Exchange
  account, and a Drafts mailbox with another name.
- **Mail saves an open draft again as a new index row** (the same probe). Each of three drafts
  that `create_draft` had just opened got a new row in its Drafts mailbox about 30 s later,
  and the first row was gone. A scoped `whose message id is` on the first row then counted 0
  (the fifth of five runs, 4 of 5 found). After that second save the rows stayed for 50 s, also
  with the windows still open. So an id that `drafts()` returned for a draft whose compose
  window is open, and that is younger than about a minute, can be dead a moment later. On
  Gmail the first version stayed for a short time as a row in `[Gmail]/All Mail` with a
  Message-ID of its own, so there the Message-ID changed with the row. Not checked: the
  Message-ID of the other two kinds.
- `delete_draft` (the walk of the unified Drafts mailbox, about 290 drafts, Mail idle) deleted each
  of the three scratch drafts on the first call; each row was then in the account's own Trash
  (`Trash`, `Deleted Messages`, `[Gmail]/Trash`) and no scratch row was in a Drafts mailbox at
  +4 min. The timeout of #521 was not seen on an idle Mail.
- **Deleting while iterating forward invalidates the reference** (-1728). Always iterate in reverse
  by index: `repeat with i from n to 1 by -1`.
- Mail's default sender is **not** predictable from account order (with 4 accounts, the first is
  `andrei@lavrenov.io` but Mail picks `andrei@lav.ren`). `set sender` **does** work — which is why
  `send_mail` takes `from_address` and the preview never guesses.
- **Addressing a message by Mail's internal id** (spike 006, 2026-09-29; #206). `«class mssg» id n
  of mb` resolves in 4–12 ms on any mailbox size — write the raw class: the English spelling
  `message id n` parses as the `message id` **property**, not an object specifier. The per-id
  `whose message id is` scan is the alternative's whole cost: it reads the WHOLE mailbox every
  time, 0.1–0.25 ms per stored message, and a hit costs the same as a miss (position never
  matters). Bulk reads on the same mailboxes (Fiction INBOX 9.5k / Archive 49.5k): `message id of
  every message` 0.9 s / 11.2 s; `id of every message` 0.17 s / 1.5 s (6–7× cheaper, same order).
  `message k of mb` — index access — is ALSO O(mailbox) (0.17 s / 1.8 s), and new mail shifts
  every later index, so it is not a safe substitute either. A moved message's SOURCE reference
  dies with -1728 right after the move; the destination is verified as a bulk-read count RISE
  (before vs. after the batch), never by presence alone — duplicates exist. Duplicate rule: when
  a Message-ID has more than one internal id in the source, every copy moves (today's `whose`
  semantics, kept) — so an undo from a duplicate-rich destination can pull pre-existing copies
  back into the source, true before this change and unchanged by it.
- **Device proof** (02.1 device session, 2026-10-02, labeled sick — the run's own health read was
  2.762 s against the 2.0 s healthy cap): a 25-message move → undo, trash → undo and their three
  dry runs all ran through `recoverable()` on the Fiction account. All 26 osascript calls stayed
  well under their host cap — worst ratio 0.092 (`undo_move`'s `_BULK` call, 16.523 s against
  180 s; clears the healthy ×9 margin too, 148.7 s < 180 s). Final state: all 25 messages back in
  Fiction INBOX, none left in Archive or Trash. The by-ID `_TRASH` ran on device for the first
  time in this session and passed (`{"ok": 25}`, same shape as move). List-membership cost: 25
  `is in` tests against the Archive list measured FASTER than the one bulk read that preceded it
  (13.231 s vs. 15.642 s) — no added cost at all, let alone the proposed 10% ceiling. The owner
  accepted the AppleScript presence match and the host caps as shipped; no gap-closure plan
  followed.
- **MAIL-04** (spike 005, 2026-09-29; 02.1 device session, 2026-10-02/03). Mail does **not**
  reject an unowned `sender` — no error, no domain match; it sends from its default account
  instead. The match is case-insensitive (uppercase resolves to the owning account); `Name <addr>`
  resolves the same way. The stored `sender` keeps the **caller's** spelling, not Mail's — and
  Mail can report `sender` as `x@y <X@Y>` (a display name containing an `@`, no quotes), which
  `email.utils.parseaddr` does not read (`('', '')`). So the refusal runs in Python before any
  native write, and when it passes it sets Mail's own spelling from `email addresses`, not the
  caller's. Device-verified: an owned non-default `from_address` sticks on a real draft filed in
  that account's own Drafts; an unowned address is refused with exactly one native call (the
  ownership read) and no draft appears within 60 s; the outbound dry run makes zero native calls
  and previews `from` exactly as typed.
- A reply to a third-party message held by a non-default account (02.1 device session,
  2026-10-02) was sent from (drafted as) the receiving account, and its autosaved draft carried
  both `In-Reply-To:` and `References:`.
- The Envelope Index's `subjects` table stores a subject with any `Re:`/`Fwd:` prefix already
  STRIPPED into a column the search query does not select (02.1 device session, 2026-10-02) — so
  matching a reply draft by `summary.startswith("Re:")` finds nothing, even against the real
  reply. Disambiguate candidate drafts by account + mailbox scope and the newest-first order
  instead; no subject-prefix assumption needed.

## 7. AppleScript language traps

- **Address an app by its bundle id, never by its name** (#585). Write `tell application id
  "com.apple.mail"`. Three bundles carry the name Mail: Mail.app and two extensions inside it.
  On 2026-11-06 (macOS 27.2), with Mail closed and the Quick Look extension running, the name
  resolved to that extension, and every Mail script failed with a syntax error (-2741). The
  same script inside a `tell` with the id `com.apple.mail` compiled while Mail stayed closed.
  The first command to an id starts the app (Apple's rule for the `application id` form; not
  measured here). `runtime` holds the one table of ids (`BUNDLE_IDS`), and its timeout hint
  reads the process name from it. **Not run on a device yet:** an id-form script against a
  Mail that it just started (Phase 05.12, plan 09, M13).
- **`st` is a reserved word** — the ordinal suffix, as in "1st". `set st to "x"` fails with
  *"Expected expression but found “st”"* (-2741) at a character offset that points at the
  assignment and explains nothing. Caught 2026-08-03 by running `move_mail` for the first time,
  after a green 1,024-test suite had passed the script; a scratch variable named `st` in three
  new scripts was the whole bug. Add it to the list below and use `outcome`.
- **`after`, `before`, `at`, and `me` are reserved words.** Using them as variable names breaks
  scripts in ways whose error messages point somewhere else entirely — `set mE to …` fails with
  *"Can't set me to …"* (-10003), naming a line you never wrote, and `repeat with at in (mail
  attachments of m)` fails with *"Expected variable name or property but found parameter name"*
  (-2741), naming nothing useful (`at`, 2026-07-31).
- **`try` accepts exactly ONE `on error` clause, not one per error number.** Two chained clauses
  (`on error number -1728 … on error …`) fail to compile — confirmed with `osacompile` (02.1
  device session, 2026-10-02). Branch on the number INSIDE a single clause instead: `on error
  errNum number errNum … if errNum is -1728 then …`.
- **`with timeout` is lexical.** It does **not** cover a handler body called from inside it. Every
  handler that talks to Mail needs its own `with timeout` (#56), or a hung Mail can pin an Apple
  Event indefinitely.
- **A `repeat with x in (<an application list property>)` loop gives `x` as an application
  reference.** `x as text` then raises -1700 ("Can't make item 1 of … into type text"), and a
  surrounding `try` hides it: the `reply_all` preview read no account address until 05.2-13
  caught it on device (G1). Read the list into a variable first (`set addrs to (email
  addresses of …)`, then `repeat with ea in addrs`); a property read on the loop variable
  (`address of r`) and a coercion of the whole list (`(email addresses of acc) as text`) are
  not affected.

## 8. TCC and background agents

- `sample <pid>` works **without** TCC — safe from a launchd agent.
- **Apple Events from a launchd agent do not work.** Background agents get no Automation grant and
  fail instantly, which reads as a false "Mail is hung". Never probe Mail with AppleScript from a
  daemon; the watchdog is deliberately passive (CPU/RSS only).
- Never leave a polling loop pointed at Mail. One orphaned `until … osascript … sleep 4` loop was
  found still hammering Mail after a force quit. Bounded waits only, or let launchd own the cadence
  — one probe per invocation, never `while true`.

## 8b. Walking every mailbox crashes Mail

Verified 2026-08-05 (#80), 19 crashes in one probing session. A script shaped like

```applescript
repeat with a in accounts
  repeat with mb in (mailboxes of a)
    count of (messages of mb whose message id is mid)   -- "where does this message live?"
```

forces Mail to open a message **store** per mailbox, and on a store it cannot open it aborts:
`+[MFLibrary defaultLibrary]` → `NSAssertionHandler` → `objc_exception_throw` → `abort()`,
**SIGABRT on the `MFMailbox.storeCreationQueue`** (`-[MFIMAPAccount storeForMailbox:]` →
`-[MFLibraryStore initWithMailbox:readOnly:]`). Wrapping each count in `try` does not help — the
abort is on Mail's own queue, not in the Apple Event.

Two consequences, both bought the hard way:

- **Mail then CRASH-LOOPS.** Once it has aborted, every later store access re-aborts: reading
  `name of every account` still works while `count of messages of inbox` raises -609, and
  `first account whose id is …` raises -10000. It reads exactly like broken permissions or a
  corrupt index — the Envelope Index passed `PRAGMA integrity_check` throughout. Only a **full
  quit + relaunch** clears it; relaunching into the same state does not.
- **This is why "sqlite locates, AppleScript acts" is a rule and not a preference.** Answering
  "which mailboxes hold this Message-ID?" is an Envelope Index query
  (`query_message_locations`), and it costs one read with no Mail launch. The AppleScript
  spelling of the same question is what took Mail down.

Corollary for probes: address the **specific** mailboxes an operation touches, by account id and
path through `mailboxFor`. Never enumerate `mailboxes of <account>` to find something.

## 9. When Mail freezes

Mail **hangs** rather than crashes, so macOS writes no crash report and a force quit destroys the
only evidence.

**Run `~/mail-watchdog/capture.sh` BEFORE force-quitting.** It samples Mail's main-thread stack,
which names the blocking call.

## 9b. A wedged event queue: -1712 forever from an IDLE Mail (#183)

Observed once, 2026-08-13, during a cockpit session against a same-day Yahoo account (~5k
messages): five `mail_body` reads (explicit `imap://` folder tokens) raced the user renaming the
target folder in Mail's UI (`ADVOCAT` → `АДВОКАТ`, an IMAP rename + resync). Every Apple Event
from then on — including a bare `count accounts` from a fresh `osascript` — timed out (-1712)
for 37+ minutes while Mail sat in state S at ~1% CPU. The sqlite plane never blinked.

Three facts bought:

- **Concurrency is not required.** The five reads were SERIALIZED — every `run_osascript`
  dispatches through `runtime`'s single `max_workers=1` worker, so the osascript processes ran
  one after another (each timing out at its own 30 s cap). One in-flight event racing the
  rename is enough; #183's proposed per-app mutex already exists and did not prevent the wedge.
- **A UI quit is not a restart.** The user quit and reopened Mail; AppleScript stayed dead —
  `ps` still showed the 37-minute-old process. Only `killall Mail && open -a Mail` recovered
  it (responsive in seconds). Remediation must verify the PID actually changed.
- **The wedge and the benign resync share -1712 and nothing else.** Post-restart account
  resync also refuses Apple Events, but that process is ACTIVE and recovers on its own; the
  wedge is idle (state S, ~1% CPU) and permanent. CPU + process state is the distinguisher a
  classifier can read.

Single observation, and the watchdog was NOT run before the force-quit (§9 — the stack that
would have named the blocking call is lost), so "the rename did it" is a hypothesis without a
control, not a verified mechanism. What IS verified: the signature, the recovery, and the
serialization.

**#230 (02.1 device sessions, 2026-10-02/03).** A #230 stall reads as a transient IMAP body
fetch that clears in 30–90 s, not the permanent wedge above — `quoted_body` now waits 120 s for
the original (D-13). This phase's five dedicated runs did not happen: the newest unified-INBOX
message belonged to a family account, which no Mail probe may target, and the owner chose not
to wait for the precheck to clear rather than widen the target. The phase's one incidental data
point: the Mail integration sweep's own invocation of the reply test (predating this phase's
family-account guard) XPASSed once, in 96.8 s, under the new 120 s cap — consistent with the
transient-stall reading above, not a reproduction of the permanent wedge. The xfail stays
non-strict; the issue stays open.

**#230 settled (2026-10-05, macOS 27.0.1, watchdog running).** The first dedicated run
failed one step later than before: `_ORIGINAL` finished under its 120 s cap, then `_REPLY`
— still on the 30 s default — hit its host cap, 83 s in total, with Mail at ~0% CPU in
every watchdog sample. The newest inbox message's body was on disk (all 411 newest inbox
rows had a `.emlx`), so "the body is not downloaded" is not the trigger here. With every
script that acts on the original (`_ORIGINAL`, `_REPLY`, `_REPLY_ALL`,
`_REPLY_ALL_RECIPIENTS`, `_FORWARD`) at 120 s, the reply test passed 5 of 5 in 52–72 s
each, and two replies to `.partial.emlx` messages took 5–7 s. No marker draft, outgoing
message or compose window was left 60 s later. The xfail is removed (0.13.1).
