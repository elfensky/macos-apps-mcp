"""Host driver for the #671 evidence run. Every guest command and tool call is bounded.

    uv run --project <checkout> python <phase-dir>/05.14-proto/vm671/host671.py up <name>
    uv run --project <checkout> python <phase-dir>/05.14-proto/vm671/host671.py main <dest>
    uv run --project <checkout> python <phase-dir>/05.14-proto/vm671/host671.py probe <dest>
    uv run --project <checkout> python <phase-dir>/05.14-proto/vm671/host671.py down <name>

Records JSON lines to /tmp/p0514-671/ (main.jsonl, probe-*.jsonl); the guest scripts are staged from /tmp/p0514-671/share/.
"""

import json
import sys
import time
from datetime import datetime
from pathlib import Path

CHECKOUT = str(Path(__file__).resolve().parents[5])  # the repo root this file lives in
sys.path.insert(0, CHECKOUT)
from scripts import vm_tart  # noqa: E402

HERE = Path("/tmp/p0514-671")
SHARE = HERE / "share"
GSHARE = vm_tart.GUEST_SHARE
APP = vm_tart.APP
PREFIX = "p0514-671-"


def rec(fh, step, **kw):
    kw = {"t": datetime.now().strftime("%H:%M:%S"), "step": step, **kw}
    line = json.dumps(kw)
    print(line, flush=True)
    fh.write(line + "\n")
    fh.flush()


def oneshot(dest, home, action, suffix):
    out = f"{home}/p671/oneshot-{action}-{suffix}.json"
    vm_tart.sh(dest, "rm", "-f", out, timeout=30)
    vm_tart.sh(
        dest,
        *("open", "-n", "-W", "--stdout", f"{home}/p671/oneshot.out"),
        *("--stderr", f"{home}/p671/oneshot.err", "-a", APP),
        *("--args", "-E", "-s", "-P", f"{GSHARE}/ek_oneshot.py", out, action, suffix),
        timeout=90,
    )
    done = vm_tart.sh(dest, "cat", out, timeout=30)
    try:
        return json.loads(done.stdout)
    except ValueError:
        err = vm_tart.sh(dest, "tail", "-5", f"{home}/p671/oneshot.err", timeout=30)
        return {"error": "no output", "stderr_tail": err.stdout[-400:]}


def dcall(dest, fh, label, suffix):
    names = {
        "calendars": f"p671-cal-{suffix}",
        "reminder_lists": f"p671-list-{suffix}",
        "events": f"p671-event-{suffix}",
    }
    row = {}
    for tool, name in names.items():
        args = {"when": "today"} if tool == "events" else {}
        a = time.monotonic()
        try:
            is_err, data, text = vm_tart.call(dest, tool, args, 60)
        except vm_tart.HarnessError as exc:
            row[tool] = {"harness_error": str(exc)}
            continue
        items = data if isinstance(data, list) else []
        row[tool] = {
            "n": len(items),
            "has": any(name in json.dumps(i) for i in items),
            "err": is_err,
            "s": round(time.monotonic() - a, 1),
        }
    rec(fh, label, **row)
    return row


def wait_until(t_ref, sec):
    while time.monotonic() - t_ref < sec:
        time.sleep(1)


def restart(dest, fh):
    a = time.monotonic()
    done = vm_tart.sh(
        dest,
        "sh",
        "-c",
        f"launchctl kickstart -k gui/$(id -u)/{vm_tart.BUNDLE_ID}",
        timeout=60,
    )
    vm_tart._wait_daemon(dest, 180)
    rec(fh, "daemon restarted", rc=done.returncode, s=round(time.monotonic() - a, 1))


def cal_id(dest, name):
    _, data, _ = vm_tart.call(dest, "calendars", {}, 60)
    return next((i["id"] for i in data if i.get("summary") == name), None)


def main_run(dest):
    home = vm_tart.must(dest, "pwd", timeout=30)
    vm_tart.must(dest, "mkdir", "-p", f"{home}/p671", timeout=30)
    with open(HERE / "main.jsonl", "a") as fh:
        rec(fh, "begin main")
        dcall(dest, fh, "T0 daemon before create", "A")
        res = oneshot(dest, home, "create", "A")
        t_c = time.monotonic()
        rec(fh, "oneshot create A", **res)
        dcall(dest, fh, "create+0", "A")
        wait_until(t_c, 30)
        dcall(dest, fh, "create+30", "A")
        wait_until(t_c, 120)
        dcall(dest, fh, "create+120", "A")
        restart(dest, fh)
        dcall(dest, fh, "after restart 1", "A")
        stale_id = cal_id(dest, "p671-cal-A")
        res = oneshot(dest, home, "delete", "A")
        t_d = time.monotonic()
        rec(fh, "oneshot delete A", **res)
        dcall(dest, fh, "delete+0", "A")
        wait_until(t_d, 30)
        dcall(dest, fh, "delete+30", "A")
        wait_until(t_d, 120)
        dcall(dest, fh, "delete+120", "A")
        if stale_id:
            day = datetime.now().strftime("%Y-%m-%d")
            is_err, data, text = vm_tart.call(
                dest,
                "create_event",
                {
                    "title": "p671-event-stale",
                    "start": f"{day}T13:00:00",
                    "end": f"{day}T13:30:00",
                    "calendar": stale_id,
                },
                60,
            )
            rec(
                fh,
                "create_event into the deleted calendar (by id)",
                is_error=is_err,
                text=text[:300],
            )
        restart(dest, fh)
        dcall(dest, fh, "after restart 2", "A")
        rec(fh, "end main")


def probe_run(dest):
    home = vm_tart.must(dest, "pwd", timeout=30)
    pdir = f"{home}/p671/probe"
    vm_tart.must(dest, "sh", "-c", f'rm -rf "{pdir}"; mkdir -p "{pdir}"', timeout=30)
    modes = ("plain", "refresh", "reset", "runloop")
    with open(HERE / "main.jsonl", "a") as fh:
        rec(fh, "begin probe")
        for m in modes:
            vm_tart.sh(
                dest,
                *("open", "-n", "--stdout", f"{pdir}/{m}.out"),
                *("--stderr", f"{pdir}/{m}.err", "-a", APP),
                *("--args", "-E", "-s", "-P", f"{GSHARE}/probe671.py", pdir, m),
                timeout=60,
            )
        end = time.monotonic() + 120
        while time.monotonic() < end:
            ls = vm_tart.sh(dest, "ls", pdir, timeout=30).stdout.split()
            if all(f"ready-{m}" in ls for m in modes):
                break
            time.sleep(2)
        rec(fh, "probes ready", files=sorted(ls))
        res = oneshot(dest, home, "create", "B")
        rec(fh, "oneshot create B", **res)
        vm_tart.must(dest, "touch", f"{pdir}/go", timeout=30)
        rec(fh, "go")
        end = time.monotonic() + 300
        while time.monotonic() < end:
            done = vm_tart.sh(
                dest, "sh", "-c", f'cat "{pdir}"/probe-*.jsonl', timeout=30
            ).stdout
            if done.count('"step": "end"') >= len(modes):
                break
            time.sleep(5)
        for m in modes:
            text = vm_tart.sh(dest, "cat", f"{pdir}/probe-{m}.jsonl", timeout=30).stdout
            (HERE / f"probe-{m}.jsonl").write_text(text)
            err = vm_tart.sh(dest, "tail", "-3", f"{pdir}/{m}.err", timeout=30).stdout
            if err.strip():
                (HERE / f"probe-{m}.err").write_text(err)
        rec(fh, "end probe")


def up(name):
    assert name.startswith(PREFIX), name
    problem = vm_tart.golden_problem(
        vm_tart.parse_list(vm_tart.tart("list", "--format", "json").stdout)
    )
    if problem:
        raise SystemExit(problem)
    if vm_tart.tart("clone", vm_tart.GOLDEN, name, timeout=600).returncode != 0:
        raise SystemExit("clone failed")
    try:
        dest = vm_tart.start(name, SHARE)
    except BaseException:
        down(name)
        raise
    (HERE / "dest.txt").write_text(dest)
    print("up ok")


def down(name):
    assert name.startswith(PREFIX), name
    vm_tart.tart("stop", name, "--timeout", "30", timeout=90)
    vm_tart.tart("delete", name)
    print("down ok")


if __name__ == "__main__":
    cmd, arg = sys.argv[1], sys.argv[2]
    {"up": up, "down": down, "main": main_run, "probe": probe_run}[cmd](arg)
