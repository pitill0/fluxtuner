# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
"""Exercise the bulk recovery controller without a browser dependency."""

import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_description_recovery_ui():
    node = shutil.which("node")
    assert node is not None
    result = subprocess.run(
        [node, "tests/web_description_recovery.mjs"],
        cwd=ROOT,
        env={**os.environ, "WORK": str(ROOT)},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "BEHAVIOR_GATE=PASS" in result.stdout
