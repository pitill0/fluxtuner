# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
"""Browser podcast protocol tests, without a media element or external network."""

import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_podcast_browser_protocol() -> None:
    node = shutil.which("node")
    assert node is not None, "Node.js is required by the Web JavaScript test suite."
    result = subprocess.run(
        [node, "--test", "--test-reporter=tap", "tests/web_podcast_api.mjs"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    lines = result.stdout.splitlines()
    assert "# pass 24" in lines, result.stdout
    assert "# fail 0" in lines, result.stdout
    assert "# skipped 0" in lines, result.stdout
    print(result.stdout, end="")
