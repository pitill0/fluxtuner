# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
"""Local source ownership and Blob URL lifecycle contracts."""

import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_local_source_lifetime() -> None:
    node = shutil.which("node")
    if node is None:
        import pytest

        pytest.skip("Node.js is not installed")
    result = subprocess.run(
        [node, "tests/web_local_source.mjs"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "LOCAL_SOURCE_LIFETIME=PASS CHURN=1000" in result.stdout
    assert "LOCAL_SOURCE_REAL_BLOB=PASS" in result.stdout


if __name__ == "__main__":
    if shutil.which("node") is None:
        raise RuntimeError("Node.js is required for the engineering gate")
    test_local_source_lifetime()
    print("LOCAL_SOURCE_BRIDGE=PASS")
