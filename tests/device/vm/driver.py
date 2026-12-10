"""The driver of the VM checks: the actor that sends Apple events and keys in the guest
(D-49 as amended: the driver, not the probe, sends the Finder, Dock and Spotlight
actions, so no probe process of the app runs during an open check).

Route `ssh` (the image manifest of plan 01): `osascript` over the ssh session;
`sshd-keygen-wrapper` holds Accessibility and Automation for System Events, Finder,
Safari, Mail and TextEdit only. Never send an Apple event from the driver to another
app: it makes a prompt in the clone that nobody answers.
Route `terminal`: a `.command` job in `~/acceptance/jobs/`, opened in Terminal, with a
done file polled for at most the bound (RESEARCH Q2).
"""

from __future__ import annotations

import re
import shlex
import time

from scripts.vm_tart import HarnessError


def _osa_error(stderr: str) -> str:
    """The AppleScript error number of a failed script, never its text."""
    num = re.search(r"\((-\d{1,6})\)", stderr or "")
    return num[1] if num else "unknown"


class Driver:
    def __init__(self, vm) -> None:
        self.vm = vm
        self.route = vm.manifest.get("driver", "ssh")

    def osascript(self, script: str, timeout: int = 60) -> str:
        """Run one AppleScript as the driver. A failure is a HarnessError that names
        the AppleScript error number only."""
        if self.route == "terminal":
            return self._job(script, timeout)
        done = self.vm.sh("osascript", "-e", script, timeout=timeout)
        if done.returncode != 0:
            raise HarnessError(f"a driver script failed ({_osa_error(done.stderr)})")
        return (done.stdout or "").strip()

    def _job(self, script: str, timeout: int) -> str:
        jobs = f"{self.vm.guest_dir}/jobs"
        job = f"{jobs}/job-{time.time_ns()}"
        body = (
            "#!/bin/sh\n"
            f"osascript -e {shlex.quote(script)} > {job}.out 2> {job}.err\n"
            f"echo $? > {job}.done\n"
        )
        self.vm.must(
            "sh",
            "-c",
            f"mkdir -p {jobs} && printf %s {shlex.quote(body)} > {job}.command"
            f" && chmod +x {job}.command",
        )
        self.vm.must("open", "-a", "Terminal", f"{job}.command")
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            done = self.vm.sh("cat", f"{job}.done", timeout=30)
            if done.returncode == 0 and done.stdout.strip():
                if done.stdout.strip() != "0":
                    err = self.vm.sh("cat", f"{job}.err", timeout=30).stdout
                    raise HarnessError(f"a driver job failed ({_osa_error(err)})")
                return self.vm.must("cat", f"{job}.out", timeout=30)
            time.sleep(1)
        raise HarnessError(f"a driver job did not finish in {timeout} s")
