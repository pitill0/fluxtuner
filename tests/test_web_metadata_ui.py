# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC

from fastapi.testclient import TestClient

from fluxtuner.web.app import create_app


def test_web_player_loads_metadata_controller() -> None:
    client = TestClient(create_app())

    page = client.get("/")
    app = client.get("/static/app.js")
    module = client.get("/static/js/metadata.js")
    elements = client.get("/static/js/app-elements.js")
    player = client.get("/static/js/player.js")
    styles = client.get("/static/player.css")

    assert page.status_code == 200
    assert app.status_code == 200
    assert module.status_code == 200
    assert elements.status_code == 200
    assert player.status_code == 200
    assert styles.status_code == 200

    assert "data-player-station" in page.text
    assert 'root.querySelector("[data-player-station]")' in elements.text
    assert 'root.querySelector("[data-player-copy]")' in elements.text
    assert 'import { createMetadataController } from "./js/metadata.js";' in app.text
    assert "const metadataController = createMetadataController({" in app.text
    assert "metadataController," in app.text
    assert "export function createMetadataController" in module.text
    assert "/api/metadata?url=${encodeURIComponent(requestedUrl)}" in module.text
    assert "apiFetch(" in module.text
    assert 'state !== "playing"' in module.text
    assert "requestGeneration" in module.text
    assert "metadataController?.updatePlaybackState" in player.text
    assert "metadataController?.setStation" in player.text
    assert "metadataController?.clear" in player.text
    assert "onMetadataChange:" in app.text
    assert "updateNowPlayingMetadata" in app.text
    assert "updateNowPlayingMetadata" in client.get("/static/js/media-session.js").text
    assert ".player-station" in styles.text
    assert "data-player-control-icon" in page.text
    assert 'role="group" aria-label="Playback controls"' in page.text
    assert "setPlayerControl(toggleButton" in player.text
    assert ".player-control" in styles.text
    assert "grid-template-columns: minmax(0, 1fr) !important;" in styles.text
    assert "width: 100% !important;" in styles.text
    assert "flex-direction: column !important;" in styles.text
    assert "justify-content: center !important;" in styles.text


def test_web_unauthorized_api_response_stops_active_playback() -> None:
    client = TestClient(create_app())

    app = client.get("/static/app.js")

    assert app.status_code == 200
    unauthorized_block = app.text.split("onUnauthorized: () => {", 1)[1].split(
        "  },",
        1,
    )[0]
    assert "sessionSync.reloadSession();" in unauthorized_block
    invalidate_block = app.text.split("const sessionSync = createSessionSynchronizer({", 1)[1]
    invalidate_block = invalidate_block.split("const mediaSessionController", 1)[0]
    assert "playerRuntime.getCurrentStation()" in invalidate_block
    assert "playerRuntime.stopPlayback()" in invalidate_block
    assert "playerRuntime.stopPlayback();" in unauthorized_block


def test_metadata_ui_uses_safe_text_rendering_and_bounded_polling() -> None:
    client = TestClient(create_app())
    module = client.get("/static/js/metadata.js").text

    assert "textContent =" in module
    assert "innerHTML" not in module
    assert "DEFAULT_POLL_INTERVAL_MS = 15000" in module
    assert "windowRef.setTimeout" in module
    assert "windowRef.clearTimeout" in module
    assert 'payload?.status === "fresh"' in module
    assert '{ cache: "no-store" }' in module
    schedule_next = module.split("function scheduleNext", 1)[1].split("async function poll", 1)[0]
    assert "generation !== requestGeneration" in schedule_next
    assert schedule_next.index("generation !== requestGeneration") < schedule_next.index(
        "clearTimer();"
    )
    assert "!documentVisible" in schedule_next
    assert 'documentRef.addEventListener?.("visibilitychange"' in module
    assert 'documentRef.visibilityState !== "hidden"' in module
    assert "if (requestInFlight) {" in module
    assert "scheduleNext(requestGeneration);" in module
    assert "scheduleNext(generation);" not in module
    assert "requestInFlight = false;" in module
    assert module.count("requestInFlight = false;") == 2
    assert "onMetadataChange(metadata, fallbackTitle, streamUrl);" in module
    assert "onMetadataChange(null, fallbackTitle, streamUrl);" in module
    assert (
        'const label = fallbackTitle ? "Waiting for track info…" : "Nothing playing yet";' in module
    )
    assert (
        'presentation.present(titleNode, fallbackTitle ? "player.waiting" : "player.empty", label)'
        in module
    )
    assert "stationNode.textContent = fallbackTitle;" in module
    assert "copyTextToClipboard" in module
    assert "dataOverflow" not in module
    assert 'copyButton.dataset.overflow = "true";' in module
    styles = client.get("/static/player.css").text
    assert "prefers-reduced-motion" in styles
    assert "Bound station labels inside the fixed player on every viewport." in styles
    assert "overflow: hidden !important;" in styles
