"""The public hook of the private checks; their steps live in the private folder."""

from __future__ import annotations

import os

import pytest

from scripts.vm_acceptance import private_result, private_runner
from tests.device.vm.session import ensure_installed

pytestmark = [pytest.mark.device, pytest.mark.vm]


def test_m19_private_checks(vm):
    # no local holds the runner path: a traceback must not show it
    if private_runner(os.environ) is None:
        pytest.skip("the private runner is not set")
    ensure_installed(vm, ("build2",))
    word = private_result(private_runner(os.environ), vm.dest)
    if word == "not run":
        pytest.skip("the private runner did not run its checks")
    assert word != "failed", "the private checks failed"
