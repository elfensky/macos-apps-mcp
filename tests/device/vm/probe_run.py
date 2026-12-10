"""Run the probe AS the installed bundle in the guest (D-39), and the precondition of
every open check: no probe process runs (Pitfall 4, a live probe of the app under test
would turn the open into a reopen).

    open -g -n -W --stdout <out> --stderr <err> \
        -a /Applications/macos-apps-mcp.app --args -E -s -P <guest copy> <sub> ...
"""

from __future__ import annotations

import contextlib
import time

from scripts import vm_tart
from scripts.vm_tart import HarnessError, public_line


def parse(text: str) -> dict[str, str]:
    """`<name>: <rest>` per line, plus every `k=v` token (a later line wins)."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        if ": " in line:
            name, rest = line.split(": ", 1)
            out[name.strip()] = rest.strip()
        out.update(t.split("=", 1) for t in line.split() if "=" in t)
    return out


def probe(vm, sub: str, *args: str, timeout: int = 120) -> dict[str, str]:
    """One probe subcommand as the bundle. The probe is a tool of the harness, so a
    HarnessError comes from: an `error:` or `refused:` line, a `FAIL` line, an empty
    output (a crash: `open -W` exits 0 whatever the app does), anything on stderr, a
    failed open, or an expired bound."""
    out_dir = f"{vm.guest_dir}/probe-out"
    stem = f"{out_dir}/{sub}-{time.time_ns()}"
    vm.must("mkdir", "-p", out_dir)
    try:
        done = vm.sh(
            *("open", "-g", "-n", "-W"),
            *("--stdout", f"{stem}.txt", "--stderr", f"{stem}.err"),
            *("-a", vm_tart.APP, "--args", "-E", "-s", "-P", vm.probe_path),
            sub,
            *args,
            timeout=timeout,
        )
    except HarnessError as exc:
        if "did not finish" not in str(exc):
            raise  # an ssh failure (the host key, say) keeps its own reason
        with contextlib.suppress(HarnessError):
            vm.sh("pkill", "-f", "vm_probe[.]py", timeout=30)  # leave no probe behind
        raise HarnessError(f"probe {sub} did not finish in {timeout} s") from None
    if done.returncode != 0:
        raise HarnessError(f"probe {sub}: open exited {done.returncode}")
    text = vm.sh("cat", f"{stem}.txt", timeout=30).stdout or ""
    err = vm.sh("cat", f"{stem}.err", timeout=30).stdout or ""
    for line in text.splitlines():
        if line.startswith(("error:", "refused:")) or ": FAIL" in line:
            raise HarnessError(f"probe {sub}: {public_line(line)}")
    if not text.strip():
        raise HarnessError(f"probe {sub} printed nothing")
    if err.strip():  # a traceback: its text stays in the guest
        raise HarnessError(f"probe {sub} wrote to stderr")
    return parse(text)


def no_probe_running(vm) -> None:
    """Before an open check: no process holds the probe file in its arguments."""
    # the bracket keeps the pattern from matching the remote shell's own argv
    if vm.sh("pgrep", "-f", "vm_probe[.]py", timeout=30).returncode == 0:
        raise HarnessError("a probe process of the app runs before an open check")
