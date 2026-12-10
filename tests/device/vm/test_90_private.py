"""The public hook of the private checks; their steps live in the private folder."""

from __future__ import annotations

import os
import subprocess

import pytest

from scripts.vm_acceptance import NO_WORD, private_runner, private_word
from scripts.vm_tart import HarnessError
from tests.device.vm.session import ensure_installed

pytestmark = [pytest.mark.device, pytest.mark.vm]


def test_m19_private_checks(vm):
    runner = private_runner(os.environ)
    if runner is None:
        pytest.skip("the private runner is not set")
    ensure_installed(vm, ("build2",))
    try:
        done = subprocess.run(
            [runner, vm.dest],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,  # it may hold private text: never read
            text=True,
            errors="replace",
            timeout=1800,
        )
    except (OSError, subprocess.TimeoutExpired):  # their text names the runner path
        raise HarnessError(NO_WORD) from None
    word = private_word(done.stdout)
    if word == "not run":
        pytest.skip("the private runner did not run its checks")
    assert word != "failed", "the private checks failed"
