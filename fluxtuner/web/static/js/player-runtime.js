/*
 * SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
 */

export function createPlayerRuntime() {
  let controller = null;

  function attach(nextController) {
    if (!nextController || typeof nextController !== "object") {
      throw new TypeError("Player runtime requires a controller object.");
    }

    if (controller) {
      throw new Error("Player runtime controller is already attached.");
    }

    controller = nextController;
    return controller;
  }

  function requireController() {
    if (!controller) {
      throw new Error("Player runtime controller is not attached.");
    }

    return controller;
  }

  function debugSnapshot(details = {}) {
    return controller?.debugSnapshot(details) || { details };
  }

  function getCurrentStation() {
    return controller?.getCurrentStation() || null;
  }

  function getPodcast() { return controller?.getPodcast?.() || null; }
  function playPodcast(api, episodeId, restart = false) { return requireController().playPodcast(api, episodeId, restart); }
  function resumePodcastPlayback() { return requireController().resumePodcastPlayback(); }

  function getLocalTrack() { return controller?.getLocalTrack?.() || null; }
  function hasLocalPlayback() { return Boolean(getLocalTrack()); }
  function playLocal(tracks, index) { return requireController().playLocal(tracks, index); }
  function resumeLocalPlayback() { return requireController().resumeLocalPlayback(); }

  function pauseCurrentStationPlayback(message) {
    return requireController().pauseCurrentStationPlayback(message);
  }

  function playStation(station, artworkRef = "") {
    return requireController().playStation(station, artworkRef);
  }

  function previewStation(station) {
    return requireController().previewStation(station);
  }

  function setPlayerState(...args) {
    return requireController().setPlayerState(...args);
  }

  function startCurrentStationPlayback(...args) {
    return requireController().startCurrentStationPlayback(...args);
  }

  function stopPlayback(...args) {
    return requireController().stopPlayback(...args);
  }

  return {
    attach,
    debugSnapshot,
    getCurrentStation,
    getPodcast,
    playPodcast,
    resumePodcastPlayback,
    getLocalTrack,
    hasLocalPlayback,
    playLocal,
    resumeLocalPlayback,
    pauseCurrentStationPlayback,
    playStation,
    previewStation,
    setPlayerState,
    startCurrentStationPlayback,
    stopPlayback,
  };
}
