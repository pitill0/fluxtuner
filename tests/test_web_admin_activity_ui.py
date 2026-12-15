# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC

import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "fluxtuner/web/static"


def test_admin_activity_ui(tmp_path: Path) -> None:
    node = shutil.which("node")
    assert node is not None
    shutil.copytree(STATIC / "js", tmp_path / "js")
    (tmp_path / "package.json").write_text('{"type":"module"}', encoding="utf-8")
    shutil.copy(ROOT / "tests/web_admin_activity.mjs", tmp_path)
    result = subprocess.run(
        [node, str(tmp_path / "web_admin_activity.mjs")],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ADMIN_ACTIVITY_GATE=PASS" in result.stdout


def test_admin_activity_catalogs() -> None:
    paths = sorted((STATIC / "locales").glob("*.json"))
    assert len(paths) == 14
    expected = {
        f"admin.activity_{key}"
        for key in (
            "title",
            "help",
            "disabled",
            "unavailable",
            "unknown",
            "sort",
            "recent",
            "login",
            "seen",
            "asof",
            "registered",
            "active_15m",
            "active_24h",
            "active_7d",
            "active_30d",
            "new_24h",
            "new_7d",
            "new_30d",
            "datetime",
        )
    }
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8"))
        assert expected <= data.keys(), path
        assert all(isinstance(data[key], str) and data[key] for key in expected), path
        assert data["admin.activity_datetime"] == "{date}"
