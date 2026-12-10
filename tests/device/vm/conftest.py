"""Fixtures of the VM checks (Phase 05.13): the gate, the session, the Guard.

Every vm test file carries both markers, `device` and `vm` (D-38), so the default
run and CI deselect it through `device` (D-07). The runner selects them with
`pytest -m vm`. A vm test skips unless `MACOS_APPS_VM=1`.

The environment contract (set by `scripts/vm_acceptance.py`, or by hand in the dev
loop of plan 04):
  MACOS_APPS_VM=1                 the gate
  MACOS_APPS_DEVICE_SSH           the ssh destination of the clone (never this Mac)
  MACOS_APPS_VM_NAME              the clone name (never `mcp-golden`, D-13)
  MACOS_APPS_VM_EVIDENCE          the evidence folder on the host
  MACOS_APPS_VM_BUILD1, _BUILD2   guest paths of the builds (optional: a test that
                                  needs one raises HarnessError when it is not set)

The sheet order is the file order (`session.SHEET_ORDER`): 05 the harness smoke (no
key); 10 m10, open-finder, m12; 20 open-dock, open-spotlight; 30 m13; 32 m14; 34 m15;
36 m16; 50 m17; 60 m11; 70 open-first, open-again; 80 m17; 90 m19.
"""

from __future__ import annotations

import os

import pytest

from scripts import vm_golden, vm_tart
from scripts.vm_tart import HarnessError
from tests.device.conftest import HOST, MARKER
from tests.device.guard import Guard
from tests.device.vm.session import VmSession


@pytest.fixture(scope="session", autouse=True)
def _vm_gate() -> None:
    """Session scope, so it runs before the session fixtures that touch the guest."""
    if os.environ.get("MACOS_APPS_VM") != "1":
        pytest.skip("vm tests skip unless the runner sets MACOS_APPS_VM=1")
    if not os.environ.get("MACOS_APPS_DEVICE_SSH"):
        raise HarnessError(
            "MACOS_APPS_VM=1 needs MACOS_APPS_DEVICE_SSH: a vm test never acts on "
            "the Mac that runs pytest"
        )
    if os.environ.get("MACOS_APPS_VM_NAME") in (vm_tart.GOLDEN, vm_tart.PRE_SITTING):
        raise HarnessError("a vm test never runs against the golden image (D-13)")


@pytest.fixture(scope="session")
def vm(_vm_gate) -> VmSession:
    return VmSession.from_env().start()


@pytest.fixture(scope="session")
def guard(_vm_gate, device_socket, vm) -> Guard:
    """The parent Guard with the VM's own test address; the socket is forwarded from
    MACOS_APPS_DEVICE_SSH. A missing socket is a harness error, never a skip."""
    if not device_socket.exists():
        raise HarnessError("no daemon socket was forwarded from the VM")
    g = Guard(device_socket, MARKER, vm_golden.TEST_ADDRESS, HOST)
    g.owned.vm = True  # the vm profile of `refusal`: only here, never on a real Mac
    return g
