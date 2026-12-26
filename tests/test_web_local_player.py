# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
"""Existing Web player local source integration contracts."""

import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_local_player_integration() -> None:
    node = shutil.which("node")
    if node is None:
        import pytest

        pytest.skip("Node.js is not installed")
    result = subprocess.run(
        [node, "tests/web_local_player.mjs"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    for marker in (
        "LOCAL_PLAYER_ISOLATION_PAUSE",
        "LOCAL_PLAYER_EOF",
        "LOCAL_TRANSPORT_CONTROLS",
        "LOCAL_PLAYER_SOURCE_SWITCH",
        "LOCAL_PLAYER_STALE_AND_ERRORS",
        "LOCAL_PLAYER_RECOVERABLE_REJECTION",
    ):
        assert f"{marker}=PASS" in result.stdout


if __name__ == "__main__":
    if shutil.which("node") is None:
        raise RuntimeError("Node.js is required for the engineering gate")
    test_local_player_integration()
    print("LOCAL_PLAYER_BRIDGE=PASS")
