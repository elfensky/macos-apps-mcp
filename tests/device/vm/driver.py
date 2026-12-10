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

SYSTEM_EVENTS = "com.apple.systemevents"
FINDER = "com.apple.finder"
SAFARI = "com.apple.Safari"
TEXTEDIT = "com.apple.TextEdit"
# The apps the driver holds an Automation grant for (plan 01): no other app gets an
# Apple event from the driver.
DRIVEN = (SYSTEM_EVENTS, FINDER, SAFARI, "com.apple.mail", TEXTEDIT)


def _as(text: str) -> str:
    """An AppleScript string literal."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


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

    # --- the actions of the checks (D-41, D-49, D-50) ---------------------------------

    def finder_open(self, app_path: str) -> None:
        """Open the app the way a person does from a Finder window."""
        self.osascript(
            f'tell application id "{FINDER}" to open POSIX file {_as(app_path)}'
        )

    def dock_add(self, app_path: str) -> None:
        """Put the app in the Dock (a script step in place of a drag)."""
        tile = (
            "<dict><key>tile-data</key><dict><key>file-data</key><dict>"
            f"<key>_CFURLString</key><string>{app_path.rstrip('/')}/</string>"
            "<key>_CFURLStringType</key><integer>0</integer>"
            "</dict></dict></dict>"
        )
        self.vm.must(
            *("defaults", "write", "com.apple.dock", "persistent-apps"),
            *("-array-add", tile),
        )
        self.vm.must("killall", "Dock")

    def dock_click(self, name: str) -> None:
        self.osascript(
            f'tell application id "{SYSTEM_EVENTS}" to tell process "Dock" '
            f"to click UI element {_as(name)} of list 1"
        )

    def spotlight_open(self, query: str) -> None:
        """Cmd-Space, the query, Return: the keys come from the driver (D-49)."""
        self.osascript(
            f'tell application id "{SYSTEM_EVENTS}"\n'
            "  key code 49 using command down\n  delay 1\n"
            f"  keystroke {_as(query)}\n  delay 2\n  key code 36\nend tell"
        )

    def focus(self, bundle_id: str) -> None:
        """Bring an app to the front through System Events (no event to the app)."""
        self.osascript(
            f'tell application id "{SYSTEM_EVENTS}" to set frontmost of '
            f"(first process whose bundle identifier is {_as(bundle_id)}) to true"
        )

    def quit(self, bundle_id: str) -> None:
        """A quit event to an app the driver may script; else Cmd-Q to the front."""
        if bundle_id in DRIVEN:
            self.osascript(f"tell application id {_as(bundle_id)} to quit")
            return
        self.focus(bundle_id)
        self.osascript(
            f'tell application id "{SYSTEM_EVENTS}" to keystroke "q" using command down'
        )

    def safari_url(self) -> str | None:
        """The front Safari tab URL; None when Safari shows no window (nothing to
        hide); "" on any error, which `has_query` reads as a query (fail closed)."""
        script = (
            f'if application id "{SAFARI}" is not running then return "-"\n'
            f'tell application id "{SAFARI}"\n'
            '  if (count of windows) is 0 then return "-"\n'
            "  return URL of current tab of front window\nend tell"
        )
        try:
            url = self.osascript(script, timeout=30)
        except HarnessError:
            return ""
        return None if url == "-" else url

    def textedit_new(self, text: str) -> None:
        self.osascript(
            f'tell application id "{TEXTEDIT}"\n'
            f"  make new document with properties {{text:{_as(text)}}}\n"
            "  activate\nend tell"
        )

    def frontmost(self) -> str:
        """The bundle id of the frontmost app, read through System Events."""
        return self.osascript(
            f'tell application id "{SYSTEM_EVENTS}" to get bundle identifier of '
            "(first process whose frontmost is true)",
            timeout=30,
        )

    def textedit_close(self) -> None:
        """Close every TextEdit document unsaved (the clone holds only ours), read
        back to 0."""
        left = self.osascript(
            f'tell application id "{TEXTEDIT}"\n'
            "  close every document saving no\n"
            "  return count of documents\nend tell"
        )
        if left != "0":
            raise HarnessError(f"{left} TextEdit documents stay open")
