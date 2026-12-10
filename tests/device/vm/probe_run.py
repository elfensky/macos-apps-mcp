"""Run the probe AS the installed bundle in the guest (D-39), and the precondition of
every open check: no probe process runs (Pitfall 4, a live probe of the app under test
would turn the open into a reopen).

    open -g -n -W --stdout <out> --stderr <err> \
        -a /Applications/macos-apps-mcp.app --args -E -s -P <guest copy> <sub> ...
"""

from __future__ import annotations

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
    """One probe subcommand as the bundle. An `error:` line, a failed open or an
    expired bound is a HarnessError (the probe is a tool of the harness)."""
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
    except HarnessError:
        vm.sh("pkill", "-f", "vm_probe[.]py", timeout=30)  # never leave a probe behind
        raise HarnessError(f"probe {sub} did not finish in {timeout} s") from None
    if done.returncode != 0:
        raise HarnessError(f"probe {sub}: open exited {done.returncode}")
    text = vm.sh("cat", f"{stem}.txt", timeout=30).stdout or ""
    for line in text.splitlines():
        if line.startswith("error:"):
            raise HarnessError(f"probe {sub}: {public_line(line)}")
    return parse(text)


def no_probe_running(vm) -> None:
    """Before an open check: no process holds the probe file in its arguments."""
    # the bracket keeps the pattern from matching the remote shell's own argv
    if vm.sh("pgrep", "-f", "vm_probe[.]py", timeout=30).returncode == 0:
        raise HarnessError("a probe process of the app runs before an open check")
