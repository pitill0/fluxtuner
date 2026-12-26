# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
"""Local browser file selection and view contracts."""

import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_local_library_behavior() -> None:
    node = shutil.which("node")
    if node is None:
        import pytest

        pytest.skip("Node.js is not installed")
    result = subprocess.run(
        [node, "tests/web_local_library.mjs"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "LIBRARY_SNAPSHOT=PASS" in result.stdout
    assert "LIBRARY_UI_CONTRACT=PASS" in result.stdout
    assert "LOCAL_LIBRARY_ACTIVE_IDENTITY=PASS" in result.stdout


if __name__ == "__main__":
    if shutil.which("node") is None:
        raise RuntimeError("Node.js is required for the engineering gate")
    test_local_library_behavior()
    print("LOCAL_LIBRARY_BRIDGE=PASS")
