# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
"""Local music navigation and authenticated lifecycle contracts."""

import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_local_music_view_behavior() -> None:
    node = shutil.which("node")
    if node is None:
        import pytest

        pytest.skip("Node.js is not installed")
    result = subprocess.run(
        [node, "tests/web_local_music_view.mjs"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "LOCAL_MUSIC_SESSION_NAVIGATION=PASS" in result.stdout
    assert "LOCAL_MUSIC_LIVE_I18N=PASS" in result.stdout


if __name__ == "__main__":
    if shutil.which("node") is None:
        raise RuntimeError("Node.js is required for the engineering gate")
    test_local_music_view_behavior()
    print("LOCAL_MUSIC_VIEW_BRIDGE=PASS")
