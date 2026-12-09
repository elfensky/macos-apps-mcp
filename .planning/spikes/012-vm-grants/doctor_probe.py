"""Spike 012: read ``doctor()`` of the daemon inside a Tart VM, over a forwarded socket.

Usage::

    uv run python .planning/spikes/012-vm-grants/doctor_probe.py admin@<vm ip> <label>

Writes ``results-<label>.json`` beside this file: version, build, the responsible
process and the state of each surface. A VM holds no personal data, so nothing here
needs masking.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from fastmcp import Client

from macos_apps_mcp import daemon

SSH = ("ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10")
REMOTE_SOCKET = ".local/state/macos-apps-mcp/daemon/mcp.sock"  # under the VM's home


async def _doctor(sock: Path, request: bool) -> dict:
    async with Client(daemon.build_shim(sock)) as client:
        r = await client.call_tool("doctor", {"request": request}, raise_on_error=False)
    data = r.structured_content or {}
    return data.get("result", data) if set(data) == {"result"} else data


def main(host: str, label: str, request: bool = False) -> None:
    home = subprocess.run(
        [*SSH, host, "pwd"], capture_output=True, text=True, check=True
    )
    there = f"{home.stdout.strip()}/{REMOTE_SOCKET}"
    # /tmp: a unix socket path has a 104-byte limit
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        here = Path(tmp) / "mcp.sock"
        fwd = ["-o", "ExitOnForwardFailure=yes", "-N", "-L", f"{here}:{there}"]
        tunnel = subprocess.Popen([*SSH, *fwd, host])
        try:
            for _ in range(75):  # at most 15 s
                if here.exists() or tunnel.poll() is not None:
                    break
                time.sleep(0.2)
            assert here.exists(), f"no socket forwarded from {host}:{there}"
            report = asyncio.run(_doctor(here, request))
        finally:
            tunnel.terminate()
            tunnel.wait()
    surfaces = {s["surface"]: s["status"] for s in report.get("surfaces") or []}
    out = {
        "label": label,
        "request": request,
        "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "version": report.get("version"),
        "build": report.get("build"),
        "responsible_process": report.get("responsible_process"),
        "summary": report.get("summary"),
        "surfaces": dict(sorted(surfaces.items())),
    }
    path = Path(__file__).with_name(f"results-{label}.json")
    path.write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    print(json.dumps(out, indent=2, sort_keys=True))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3:] == ["request"])
