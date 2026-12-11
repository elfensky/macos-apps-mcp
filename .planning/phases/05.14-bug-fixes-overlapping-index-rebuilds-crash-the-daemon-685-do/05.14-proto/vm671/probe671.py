"""Mechanism probe for #671, run AS the installed bundle in the guest.

    open -n -a /Applications/macos-apps-mcp.app --args -E -s -P \
        ".../probe671.py" <outdir> <mode>

It mimics the daemon: ONE EKEventStore made on a single-thread executor worker
("mac-native"), and the main thread blocks without a run loop (mode `runloop`: the
main thread pumps NSRunLoop instead). Protocol: writes <outdir>/ready-<mode> after the
first read, waits up to 600 s for <outdir>/go, then reads per mode. Each step is one
JSON line in <outdir>/probe-<mode>.jsonl. The outside change is calendar
p671-cal-B, list p671-list-B and event p671-event-B, made by ek_oneshot.py.

modes:
  plain   - reads only, at go+0, +5, +30, +120; then refreshSourcesIfNecessary; then reset
  refresh - read at go+0; refreshSourcesIfNecessary; read at +0, +2, +10
  reset   - read at go+0; reset; read; held-object checks; a fresh store's cost
  runloop - like plain, but the main thread pumps NSRunLoop
"""

import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import EventKit as EK
import Foundation as F

outdir, mode = sys.argv[1], sys.argv[2]
CAL, LST, EVT = "p671-cal-B", "p671-list-B", "p671-event-B"
TEST_CAL = "macos-apps-mcp-test"
T0 = time.monotonic()
log_f = open(os.path.join(outdir, f"probe-{mode}.jsonl"), "a")
notes: list[dict] = []
t_go = [None]


def log(step, **kw):
    kw.update(step=step, t=time.strftime("%H:%M:%S"), mono=round(time.monotonic() - T0, 2))
    kw["notif_n"] = len(notes)
    log_f.write(json.dumps(kw) + "\n")
    log_f.flush()


def nsd(dt):
    return F.NSDate.dateWithTimeIntervalSince1970_(dt.timestamp())


def today_events(s):
    d0 = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    d1 = d0.replace(hour=23, minute=59, second=59)
    pred = s.predicateForEventsWithStartDate_endDate_calendars_(nsd(d0), nsd(d1), None)
    return list(s.eventsMatchingPredicate_(pred) or [])


def snap(s, step, **extra):
    a = time.perf_counter()
    cals = list(s.calendarsForEntityType_(EK.EKEntityTypeEvent))
    b = time.perf_counter()
    lists = list(s.calendarsForEntityType_(EK.EKEntityTypeReminder))
    c = time.perf_counter()
    evs = today_events(s)
    d = time.perf_counter()
    log(
        step,
        since_go=None if t_go[0] is None else round(time.monotonic() - t_go[0], 2),
        cal_n=len(cals),
        cal_has=any(x.title() == CAL for x in cals),
        list_n=len(lists),
        list_has=any(x.title() == LST for x in lists),
        ev_n=len(evs),
        ev_has=any(x.title() == EVT for x in evs),
        ms_cals=round((b - a) * 1000, 1),
        ms_lists=round((c - b) * 1000, 1),
        ms_events=round((d - c) * 1000, 1),
        **extra,
    )


def timed(fn):
    a = time.perf_counter()
    r = fn()
    return r, round((time.perf_counter() - a) * 1000, 1)


def sleep_until(sec):
    while time.monotonic() - t_go[0] < sec:
        time.sleep(0.2)


def work():
    s = EK.EKEventStore.alloc().init()

    def on_change(n):
        notes.append(
            {
                "mono": round(time.monotonic() - T0, 2),
                "thread": threading.current_thread().name,
                "main": bool(F.NSThread.isMainThread()),
            }
        )

    nc = F.NSNotificationCenter.defaultCenter()
    token = nc.addObserverForName_object_queue_usingBlock_(  # noqa: F841
        EK.EKEventStoreChangedNotification, s, None, on_change
    )
    log("start", worker=threading.current_thread().name)
    snap(s, "before")
    open(os.path.join(outdir, f"ready-{mode}"), "w").close()
    go = os.path.join(outdir, "go")
    end = time.monotonic() + 600
    while not os.path.exists(go) and time.monotonic() < end:
        time.sleep(0.2)
    if not os.path.exists(go):
        log("no-go")
        return
    t_go[0] = time.monotonic()
    snap(s, "go+0")
    if mode in ("plain", "runloop"):
        for sec in (5, 30, 120):
            sleep_until(sec)
            snap(s, f"go+{sec}")
        r, ms = timed(s.refreshSourcesIfNecessary)
        snap(s, "after-refresh", ms_call=ms)
        r, ms = timed(s.reset)
        snap(s, "after-reset", ms_call=ms)
    elif mode == "refresh":
        r, ms = timed(s.refreshSourcesIfNecessary)
        snap(s, "after-refresh+0", ms_call=ms)
        for sec in (2, 10):
            sleep_until(sec)
            snap(s, f"after-refresh+{sec}")
        r, ms = timed(s.refreshSourcesIfNecessary)
        snap(s, "after-refresh-2nd", ms_call=ms)
        r, ms = timed(s.reset)
        snap(s, "after-reset", ms_call=ms)
    elif mode == "reset":
        test = next(
            c
            for c in s.calendarsForEntityType_(EK.EKEntityTypeEvent)
            if c.title() == TEST_CAL
        )
        test_id = test.calendarIdentifier()
        held_ev = next((e for e in today_events(s) if e.calendar() == test), None)
        r, ms = timed(s.reset)
        snap(s, "after-reset", ms_call=ms)
        out = {}
        try:
            out["held_cal_title_ok"] = test.title() == TEST_CAL
            fresh = s.calendarWithIdentifier_(test_id)
            out["held_cal_is_fresh_obj"] = fresh is test
            out["fresh_cal_found"] = fresh is not None
        except Exception as exc:  # noqa: BLE001
            out["held_cal_error"] = f"{type(exc).__name__}: {exc}"
        if held_ev is not None:
            try:
                out["held_ev_title"] = held_ev.title() is not None
                out["held_ev_cal_ok"] = (
                    held_ev.calendar() is not None
                    and held_ev.calendar().calendarIdentifier() == test_id
                )
                out["held_ev_refresh"] = bool(held_ev.refresh())
                held_ev.setNotes_("p671 held-object save after reset")
                ok, err = s.saveEvent_span_commit_error_(held_ev, 0, True, None)
                out["held_ev_save_ok"] = bool(ok)
                out["held_ev_save_err"] = None if err is None else str(err.code())
            except Exception as exc:  # noqa: BLE001
                out["held_ev_error"] = f"{type(exc).__name__}: {exc}"
        else:
            out["held_ev"] = "none in the test calendar today"
        log("held-objects", **out)
        # the other fix candidate: a new store per call
        _, ms_new = timed(lambda: EK.EKEventStore.alloc().init())
        s2 = EK.EKEventStore.alloc().init()
        snap(s2, "fresh-store", ms_new_store=ms_new)
        _, ms_again = timed(s.reset)
        snap(s, "reset-again-no-change", ms_call=ms_again)
    log("notifications", items=notes)


ex = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mac-native")
fut = ex.submit(work)
if mode == "runloop":
    rl = F.NSRunLoop.currentRunLoop()
    while not fut.done():
        rl.runUntilDate_(F.NSDate.dateWithTimeIntervalSinceNow_(0.25))
try:
    fut.result(timeout=900)
except Exception as exc:  # noqa: BLE001
    log("error", error=f"{type(exc).__name__}: {exc}")
log("end")
