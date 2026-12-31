# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
"""Podcast integration with the existing browser player and Media Session."""

import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_podcast_player_integration() -> None:
    node = shutil.which("node")
    assert node is not None, "Node.js is required by the Web JavaScript test suite."
    result = subprocess.run(
        [node, "--test", "--test-reporter=tap", "tests/web_podcast_player.mjs"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    lines = result.stdout.splitlines()
    assert "# pass 15" in lines, result.stdout
    assert "# fail 0" in lines, result.stdout
    assert "# skipped 0" in lines, result.stdout
    print(result.stdout, end="")
