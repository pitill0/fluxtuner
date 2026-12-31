# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
"""Visible podcast library, transport and authenticated browser lifecycle."""

import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "fluxtuner/web/static"


def test_podcast_view_behavior() -> None:
    node = shutil.which("node")
    assert node is not None, "Node.js is required by the Web JavaScript test suite."
    result = subprocess.run(
        [node, "--test", "--test-reporter=tap", "tests/web_podcast_view.mjs"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "# pass 27" in result.stdout.splitlines()
    assert "# fail 0" in result.stdout.splitlines()
    assert "# skipped 0" in result.stdout.splitlines()
    print(result.stdout, end="")


def test_podcast_visible_wiring() -> None:
    template = (ROOT / "fluxtuner/web/templates/index.html").read_text()
    app = (STATIC / "app.js").read_text()
    assert template.count("data-nav-podcasts") == 1
    assert template.count("data-podcasts-panel") == 1
    assert template.count("<audio") == 1
    assert "createPodcastView({ appState, searchPanel" in app
    assert "mountPodcastTransport(playerBar" in app
    assert "podcastView?.updateTransport(state);" in app
    assert "onPodcastProgress(update) { podcastView?.updateProgress(update); }" in app
    assert "beforeLogout: () => playerController.preparePodcastLogout()" in app
    assert "playPodcast: playerRuntime.playPodcast" in app
    assert "[data-podcasts-panel][hidden]" in (STATIC / "local-library.css").read_text()


def test_podcast_catalog_labels() -> None:
    catalogs = list((STATIC / "locales").glob("*.json"))
    assert len(catalogs) == 14
    expected = {
        "title",
        "add",
        "actions",
        "reload",
        "already_followed",
        "rss",
        "preview",
        "episode_count",
        "follow",
        "back",
        "unfollow",
        "confirm_unfollow",
        "no_episodes",
        "empty",
        "listened",
        "unavailable",
        "play",
        "restart",
        "mark_unlistened",
        "mark_listened",
        "stale",
        "episodes",
        "busy",
        "loading",
        "play_failed",
        "search",
        "country",
        "no_results",
    }
    for path in catalogs:
        data = json.loads(path.read_text())
        assert {k.removeprefix("podcasts.") for k in data if k.startswith("podcasts.")} == expected
        assert all(isinstance(data[f"podcasts.{key}"], str) for key in expected)
        assert "{count}" in data["podcasts.episode_count"]
        assert "{unsupported}" in data["podcasts.episode_count"]


def test_podcast_discovery_modules_served() -> None:
    from fastapi.testclient import TestClient

    from fluxtuner.web.app import create_app

    client = TestClient(create_app())
    for name, marker in (
        ("podcast-api.js", '"/discovery/search"'),
        ("podcast-view.js", "scope.api.discoveryProviders()"),
    ):
        response = client.get(f"/static/js/{name}")
        assert response.status_code == 200
        assert marker in response.text
        assert response.headers["cache-control"] == "no-cache"
