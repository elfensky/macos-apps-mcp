"""One-shot EventKit process run AS the installed bundle (its EventKit grant).

    open -n -W -a /Applications/macos-apps-mcp.app --args -E -s -P \
        ".../ek_oneshot.py" <out.json> <action> [suffix]

actions: count | create | delete. The objects are named p671-cal-<suffix>,
p671-list-<suffix> and p671-event-<suffix> (the event goes into the test calendar).
Writes one JSON object to <out.json>.
"""

import json
import sys
import time
from datetime import datetime

import EventKit as EK
import Foundation as F

TEST_CAL = "macos-apps-mcp-test"
out, action = sys.argv[1], sys.argv[2]
suffix = sys.argv[3] if len(sys.argv) > 3 else "A"
CAL, LST, EVT = f"p671-cal-{suffix}", f"p671-list-{suffix}", f"p671-event-{suffix}"
res = {"action": action, "t": time.strftime("%H:%M:%S")}


def nsd(dt):
    return F.NSDate.dateWithTimeIntervalSince1970_(dt.timestamp())


def today_events(s):
    d0 = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    d1 = d0.replace(hour=23, minute=59, second=59)
    pred = s.predicateForEventsWithStartDate_endDate_calendars_(nsd(d0), nsd(d1), None)
    return list(s.eventsMatchingPredicate_(pred) or [])


def counts(s):
    cals = list(s.calendarsForEntityType_(EK.EKEntityTypeEvent))
    lists = list(s.calendarsForEntityType_(EK.EKEntityTypeReminder))
    evs = today_events(s)
    return {
        "cal_n": len(cals),
        "cal_has": any(c.title() == CAL for c in cals),
        "list_n": len(lists),
        "list_has": any(c.title() == LST for c in lists),
        "ev_n": len(evs),
        "ev_has": any(e.title() == EVT for e in evs),
    }


s = EK.EKEventStore.alloc().init()
try:
    if action == "create":
        local = next((x for x in s.sources() if x.sourceType() == 0), None)
        c = EK.EKCalendar.calendarForEntityType_eventStore_(EK.EKEntityTypeEvent, s)
        c.setTitle_(CAL)
        c.setSource_(local)
        res["cal_ok"] = bool(s.saveCalendar_commit_error_(c, True, None)[0])
        dflt = s.defaultCalendarForNewReminders()
        lst = EK.EKCalendar.calendarForEntityType_eventStore_(
            EK.EKEntityTypeReminder, s
        )
        lst.setTitle_(LST)
        lst.setSource_(dflt.source())
        res["list_ok"] = bool(s.saveCalendar_commit_error_(lst, True, None)[0])
        test = next(
            c
            for c in s.calendarsForEntityType_(EK.EKEntityTypeEvent)
            if c.title() == TEST_CAL
        )
        e = EK.EKEvent.eventWithEventStore_(s)
        e.setTitle_(EVT)
        d0 = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)
        e.setStartDate_(nsd(d0))
        e.setEndDate_(nsd(d0.replace(minute=30)))
        e.setCalendar_(test)
        res["ev_ok"] = bool(s.saveEvent_span_commit_error_(e, 0, True, None)[0])
    elif action == "delete":
        for c in s.calendarsForEntityType_(EK.EKEntityTypeEvent):
            if c.title() == CAL:
                res["cal_del"] = bool(s.removeCalendar_commit_error_(c, True, None)[0])
        for c in s.calendarsForEntityType_(EK.EKEntityTypeReminder):
            if c.title() == LST:
                res["list_del"] = bool(
                    s.removeCalendar_commit_error_(c, True, None)[0]
                )
        for e in today_events(s):
            if e.title() == EVT:
                res["ev_del"] = bool(s.removeEvent_span_commit_error_(e, 0, True, None)[0])
    # read back with a NEW store: what a fresh process sees
    res["fresh"] = counts(EK.EKEventStore.alloc().init())
except Exception as exc:  # noqa: BLE001
    res["error"] = f"{type(exc).__name__}: {exc}"
with open(out, "w") as f:
    json.dump(res, f)
