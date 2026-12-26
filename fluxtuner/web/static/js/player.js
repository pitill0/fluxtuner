/*
 * SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
 */

const PLAYBACK_START_TIMEOUT_MS = 12000;
const BUFFERING_NOTICE_TIMEOUT_MS = 8000;
export const NETWORK_RECOVERY_DELAYS_MS = Object.freeze([0, 2000, 5000, 10000, 20000, 30000]);

export const PLAYER_STATES = Object.freeze([
  "idle",
  "loading",
  "playing",
  "paused",
  "error",
]);

export const PLAYER_STATE_TRANSITIONS = Object.freeze({
  idle: Object.freeze(["idle", "loading", "error"]),
  loading: Object.freeze(["loading", "playing", "paused", "error", "idle"]),
  playing: Object.freeze(["playing", "loading", "paused", "error", "idle"]),
  paused: Object.freeze(["paused", "loading", "playing", "error", "idle"]),
  error: Object.freeze(["error", "loading", "playing", "paused", "idle"]),
});

// iOS WebKit may choose an unsuitable audio category with its default "auto".
// Best-effort document-level preference; not a Media Session or pause keep-alive.
export function configureBrowserAudioSession(navigatorRef = globalThis.navigator) {
  if (!navigatorRef || !("audioSession" in navigatorRef)) return "unsupported";
  try {
    navigatorRef.audioSession.type = "playback";
    return navigatorRef.audioSession.type === "playback" ? "configured" : "ignored";
  } catch {
    return "error";
  }
}

export function createPlayerStateModel(initialState = "idle") {
  if (!PLAYER_STATES.includes(initialState)) {
    throw new TypeError(`Unknown player state: ${initialState}`);
  }

  let currentState = initialState;

  function transition(nextState) {
    if (!PLAYER_STATES.includes(nextState)) {
      throw new TypeError(`Unknown player state: ${nextState}`);
    }

    const allowedStates = PLAYER_STATE_TRANSITIONS[currentState];
    if (!allowedStates.includes(nextState)) {
      throw new Error(`Invalid player state transition: ${currentState} -> ${nextState}`);
    }

    const previousState = currentState;
    currentState = nextState;
    return { previousState, state: currentState };
  }

  return {
    get current() {
      return currentState;
    },
    transition,
  };
}


export function createPlayerController({
  presentation,
  audioNode,
  playerBar,
  titleNode,
  statusNode,
  toggleButton,
  stopButton,
  openLink,
  stationUrl,
  logPlayerEvent,
  mediaSessionController,
  metadataController,
  artworkController,
  recordHistory,
  resetRecordedHistory,
  windowRef = window,
  documentRef = document,
  networkRecoveryDelaysMs = NETWORK_RECOVERY_DELAYS_MS,
  createLocalSourceState,
  onLocalTransportChange = () => {},
}) {
  let currentStation = null;
  // Identification playback is read-only for its entire lifetime, including resumes.
  let identificationPreview = false;
  let lastStatusMessage = "";
  let lastStatusKey;
  let lastStatusParams = {};
  // User/system intent is independent of transient HTMLAudioElement events.
  // The existing playbackRunId and networkRecoveryGeneration remain the only
  // cancellation generations. Local start has a cancellable deadline, not
  // a recovery scheduler.
  let playbackIntent = "stopped";
  const playerState = createPlayerStateModel();
  let startingPlayback = false;
  let softPausingPlayback = false;
  let stoppingPlayback = false;
  let initialized = false;
  let playbackRunId = 0;
  let bufferingNoticeTimeoutId = 0;
  let lastMetadataTimeupdateRunId = 0;
  let networkInterruptedPlayback = false;
  let networkRecoveryActive = false;
  let networkRecoveryGeneration = 0;
  let networkRecoveryWait = null;
  let localStartWait = null;
  let localShuffle = false;
  let localRepeat = "off";
  const localSource = createLocalSourceState?.({ detachSource() {
    clearAudioSource();
    audioNode.removeAttribute("title");
    audioNode.removeAttribute("aria-label");
  } });

  function getLocalTrack() { return localSource?.getSession()?.track || null; }
  function hasLocalPlayback() { return Boolean(getLocalTrack()); }
  function localMediaMatches(session = localSource?.getSession()) {
    return Boolean(session && localSource.matches(session) && audioNode &&
      audioNode.currentSrc === session.url && audioNode.getAttribute("src") === session.url);
  }
  function cancelLocalStart() {
    if (!localStartWait) return;
    const pending = localStartWait;
    localStartWait = null;
    windowRef.clearTimeout(pending.timer);
    pending.reject(new Error("Local playback request replaced"));
  }
  function localPlayPromise() {
    const promise = audioNode.play();
    const deadline = new Promise((_, reject) => {
      const timer = windowRef.setTimeout(() => reject(new Error("Local playback start timeout")), PLAYBACK_START_TIMEOUT_MS);
      localStartWait = { timer, reject };
    });
    const pending = localStartWait;
    return Promise.race([promise, deadline]).finally(() => {
      windowRef.clearTimeout(pending.timer);
      if (localStartWait === pending) localStartWait = null;
    });
  }
  function failLocal(session, reason) {
    if (!localSource?.matches(session)) return;
    stopPlayback();
    setPlayerState("error", "Local audio playback failed. Select a track to try again.", reason, "local_music.failed");
    updatePlayerControls();
  }
  async function startLocalSession(session, { resume = false } = {}) {
    const runId = nextPlaybackRun();
    playbackIntent = "playing";
    startingPlayback = true;
    softPausingPlayback = false;
    stoppingPlayback = false;
    try {
      if (!resume) {
        audioNode.removeAttribute("crossorigin");
        audioNode.title = session.track.name;
        audioNode.setAttribute("aria-label", session.track.name);
        presentation?.clear(titleNode);
        titleNode.textContent = session.track.name;
        audioNode.src = session.url;
        audioNode.load();
      }
      setPlayerState("loading", "Loading local audio...", "local-start", "local_music.loading");
      updatePlayerControls();
      configureBrowserAudioSession();
      await localPlayPromise();
      if (!isCurrentPlaybackRun(runId) || !localSource.matches(session)) return false;
      if (!localMediaMatches(session) || audioNode.error) throw new Error("Local audio source mismatch");
      setPlayerState(audioNode.paused ? "paused" : "playing", audioNode.paused ? "Paused." : "Playing in browser.", "local-started", audioNode.paused ? "player.paused" : "player.playing");
      playbackIntent = audioNode.paused ? "paused" : "playing";
      return true;
    } catch (error) {
      if (!isCurrentPlaybackRun(runId) || !localSource.matches(session)) return false;
      // A policy refusal or an interrupted play request is not a media error.
      // currentSrc can be empty or still name the detached resource until selection.
      // The current run/session and assigned src establish ownership for retention;
      // actual playback and media events still require localMediaMatches().
      // Keep the owned source, queue and position; only an explicit retry plays.
      const retryable = error?.name === "NotAllowedError" || error?.name === "AbortError";
      if (retryable && !audioNode.error && audioNode.getAttribute("src") === session.url) {
        playbackIntent = "paused";
        audioNode.pause();
        setPlayerState("paused", "Press Play to continue.", "local-play-interrupted", "local_music.resume_required");
      } else {
        failLocal(session, "local-start-failed");
      }
      return false;
    } finally {
      if (isCurrentPlaybackRun(runId)) {
        startingPlayback = false;
        updatePlayerControls();
      }
    }
  }
  function playLocal(tracks, index) {
    if (!localSource || !audioNode || !titleNode || !openLink) return false;
    let session;
    try { session = localSource.start(tracks, index, { shuffle: localShuffle, repeat: localRepeat }); }
    catch { return false; } // Invalid selection never replaces the existing source.
    nextPlaybackRun();
    cancelNetworkRecovery("local-source");
    clearBufferingNotice();
    currentStation = null;
    identificationPreview = false;
    clearAudioSource();
    metadataController?.clear();
    artworkController?.clear();
    resetRecordedHistory();
    mediaSessionController.clearMediaSessionMetadata();
    return startLocalSession(session);
  }
  function pauseLocalPlayback() {
    if (!hasLocalPlayback()) return;
    nextPlaybackRun();
    startingPlayback = false;
    playbackIntent = "paused";
    audioNode.pause();
    setPlayerState("paused", "Paused.", "local-pause", "player.paused");
    updatePlayerControls();
  }
  function resumeLocalPlayback() {
    const session = localSource?.getSession();
    if (!session || startingPlayback) return false;
    if (!audioNode.paused) return true;
    return startLocalSession(session, { resume: true });
  }
  function getLocalTransport() {
    const session = localSource?.getSession();
    if (!session) return null;
    const queue = localSource.getQueue();
    const ready = !startingPlayback && localMediaMatches(session) && !audioNode.error;
    const duration = ready && Number.isFinite(audioNode.duration) && audioNode.duration > 0 ? audioNode.duration : null;
    const position = duration !== null && Number.isFinite(audioNode.currentTime)
      ? Math.min(duration, Math.max(0, audioNode.currentTime)) : null;
    return { session, track: session.track, position, duration, ready,
      shuffle: queue.shuffle, repeat: queue.repeat,
      canNext: queue.cursor + 1 < queue.order.length || queue.repeat === "all" };
  }
  function notifyLocalTransport() { onLocalTransportChange(getLocalTransport()); }
  function seekLocal(expected, seconds) {
    const state = getLocalTransport();
    if (!state?.ready || state.session !== expected || state.position === null || !Number.isFinite(seconds)) return false;
    try { audioNode.currentTime = Math.max(0, Math.min(state.duration, seconds)); }
    catch { return false; }
    notifyLocalTransport();
    return true;
  }
  function navigateLocal(expected, direction) {
    const state = getLocalTransport();
    if (!state?.ready || state.session !== expected || !["next", "previous"].includes(direction)) return false;
    if (direction === "previous" && (state.position >= 3 || localSource.getQueue().cursor === 0)) {
      return seekLocal(expected, 0);
    }
    if (direction === "next" && !state.canNext) return false;
    try {
      const result = direction === "next" ? localSource.advance(expected) : localSource.previous(expected);
      if (result.outcome !== "advanced") return false;
      return startLocalSession(result.session);
    } catch { failLocal(expected, "local-navigation-failed"); return false; }
  }
  function setLocalModes(expected, shuffle, repeat) {
    if (!localSource?.matches(expected) || typeof shuffle !== "boolean" || !["off", "all", "one"].includes(repeat)) return false;
    if (!localSource.setModes(expected, shuffle, repeat)) return false;
    localShuffle = shuffle;
    localRepeat = repeat;
    notifyLocalTransport();
    return true;
  }
  function resetLocalPlayback() {
    if (hasLocalPlayback()) stopPlayback();
    localShuffle = false;
    localRepeat = "off";
  }
  function localEnded() {
    const session = localSource?.getSession();
    if (!localMediaMatches(session) || !audioNode.ended || audioNode.error) return;
    try {
      const result = localSource.advance(session, { automatic: true });
      if (result.outcome === "advanced") void startLocalSession(result.session);
      else if (result.outcome === "ended") {
        mediaSessionController.clearMediaSessionMetadata();
        stopPlayback();
      }
    } catch { failLocal(session, "local-advance-failed"); }
  }



  function audioDebugSnapshot() {
    if (!audioNode) return null;
    if (hasLocalPlayback()) return { local: true, paused: audioNode.paused, ended: audioNode.ended, errorCode: audioNode.error?.code || null };

    return {
      paused: audioNode.paused,
      ended: audioNode.ended,
      readyState: audioNode.readyState,
      networkState: audioNode.networkState,
      currentSrc: audioNode["currentSrc"] || "",
      src: audioNode.getAttribute("src") || "",
      crossOrigin: audioNode.crossOrigin || audioNode.getAttribute("crossorigin") || "",
      title: audioNode.title || "",
      controls: Boolean(audioNode.controls),
      preload: audioNode.preload || "",
      errorCode: audioNode.error?.code || null,
      errorMessage: audioNode.error?.message || "",
    };
  }

  function mediaSessionDebugSnapshot() {
    if (hasLocalPlayback()) return { local: true };
    if (mediaSessionController?.debugSnapshot) {
      return mediaSessionController.debugSnapshot();
    }

    return null;
  }

  function debugSnapshot(details = {}) {
    return {
      state: playerState.current,
      playbackIntent,
      station: currentStation
        ? {
            name: currentStation.name || currentStation.custom_name || "",
            url: stationUrl(currentStation),
          }
        : null,
      flags: {
        startingPlayback,
        softPausingPlayback,
        stoppingPlayback,
        networkInterruptedPlayback,
        networkRecoveryActive,
      },
      networkRecoveryGeneration,
      playbackRunId,
      audio: audioDebugSnapshot(),
      mediaSession: mediaSessionDebugSnapshot(),
      visibilityState: documentRef.visibilityState || "",
      details,
    };
  }

  function getCurrentStation() {
    return currentStation;
  }

  function currentStationTitle() {
    if (!currentStation) return "Unknown station";

    return (
      currentStation.name ||
      currentStation.custom_name ||
      currentStation.title ||
      stationUrl(currentStation) ||
      "Unknown station"
    );
  }

  function currentStreamUrl() {
    return currentStation ? stationUrl(currentStation) : "";
  }

  function prepareAudioElementForMediaHandoff() {
    if (!audioNode || !currentStation) return;

    const title = currentStationTitle();
    audioNode.title = title;
    audioNode.setAttribute("aria-label", title);
    audioNode.removeAttribute("crossorigin");
  }

  function nextPlaybackRun() {
    cancelLocalStart();
    playbackRunId += 1;
    return playbackRunId;
  }

  function isCurrentPlaybackRun(runId) {
    return runId === playbackRunId;
  }

  function cancelNetworkRecovery(reason, { clearIntent = true } = {}) {
    const hadRecovery = networkInterruptedPlayback || networkRecoveryActive || networkRecoveryWait;
    networkRecoveryGeneration += 1;
    networkRecoveryActive = false;

    if (networkRecoveryWait) {
      windowRef.clearTimeout(networkRecoveryWait.timeoutId);
      networkRecoveryWait.resolve(false);
      networkRecoveryWait = null;
    }

    if (clearIntent) {
      networkInterruptedPlayback = false;
    }

    if (hadRecovery) {
      logPlayerEvent("network-recovery-cancelled", { reason, clearIntent });
    }
  }

  function waitForNetworkRecoveryDelay(delayMs, generation) {
    if (delayMs <= 0) return Promise.resolve(generation === networkRecoveryGeneration);

    return new Promise((resolve) => {
      const timeoutId = windowRef.setTimeout(() => {
        if (networkRecoveryWait?.timeoutId === timeoutId) {
          networkRecoveryWait = null;
        }
        resolve(generation === networkRecoveryGeneration);
      }, delayMs);
      networkRecoveryWait = { timeoutId, resolve };
    });
  }

  function clearBufferingNotice() {
    if (!bufferingNoticeTimeoutId) return;

    windowRef.clearTimeout(bufferingNoticeTimeoutId);
    bufferingNoticeTimeoutId = 0;
  }

  function scheduleBufferingNotice(runId, message = "Still buffering stream...", messageKey = "player.still_buffering") {
    clearBufferingNotice();
    bufferingNoticeTimeoutId = windowRef.setTimeout(() => {
      bufferingNoticeTimeoutId = 0;
      if (!currentStation || !isCurrentPlaybackRun(runId) || playerState.current !== "loading") {
        return;
      }

      setPlayerState("loading", message, "buffering-notice", messageKey);
      updatePlayerControls();
    }, BUFFERING_NOTICE_TIMEOUT_MS);
  }

  function reapplyMediaSessionMetadata(reason) {
    if (!currentStation && !hasLocalPlayback()) return;
    mediaSessionController.reapplyCurrentMetadata(reason);
  }

  function setPlayerState(state, message, reason = "player-state", messageKey, params = {}) {
    const transition = playerState.transition(state);
    lastStatusMessage = message;
    lastStatusKey = messageKey;
    lastStatusParams = params;
    logPlayerEvent("player-state", {
      ...transition,
      message,
      reason,
    });

    if (playerBar) {
      playerBar.dataset.state = transition.state;
    }

    if (statusNode) {
      if (presentation && messageKey) presentation.present(statusNode, messageKey, message, "textContent", params);
      else {
        presentation?.clear(statusNode);
        statusNode.textContent = message;
      }
    }

    mediaSessionController.updateMediaSessionState(transition.state, reason);
    if (!hasLocalPlayback()) metadataController?.updatePlaybackState(transition.state, {
      url: currentStreamUrl(),
      title: currentStationTitle(),
    });
    return transition;
  }

  function setPlayerControl(button, label, icon, mode, fallbackText = label) {
    const iconNode = button.querySelector?.("[data-player-control-icon]");
    const labelNode = button.querySelector?.("[data-player-control-label]");

    if (iconNode) {
      iconNode.textContent = icon;
    }
    if (presentation) {
      if (labelNode) presentation.present(labelNode, `player.control.${mode}`, label);
      else if (!iconNode) presentation.present(button, `player.control_short.${mode}`, fallbackText);
      if (button.setAttribute) {
        presentation.present(button, `player.control.${mode}`, label, "aria-label");
        presentation.present(button, `player.control.${mode}`, label, "title");
      }
    } else {
      if (labelNode) labelNode.textContent = label;
      else if (!iconNode) button.textContent = fallbackText;
      button.setAttribute?.("aria-label", label);
      button.setAttribute?.("title", label);
    }
    if (button.dataset) {
      button.dataset.playerMode = mode;
    }
  }

  function updatePlayerControls() {
    if (!audioNode || !toggleButton || !stopButton) return;

    const hasStream = Boolean(currentStation && stationUrl(currentStation));
    const state = playerState.current;
    const isLoading = state === "loading" || startingPlayback;

    const hasSource = hasStream || hasLocalPlayback();
    toggleButton.disabled = !hasSource || isLoading;
    stopButton.disabled = !hasSource;

    if (isLoading) {
      setPlayerControl(toggleButton, "Loading stream", "…", "loading", "Loading...");
    } else if (state === "error") {
      setPlayerControl(toggleButton, "Retry playback", "↻", "retry", "Retry");
    } else if (audioNode.paused) {
      setPlayerControl(toggleButton, "Resume playback", "▶", "play", "Resume");
    } else {
      setPlayerControl(toggleButton, "Pause playback", "", "pause", "Pause");
    }

    notifyLocalTransport();
    if (openLink) {
      openLink.hidden = !hasStream;

      if (hasStream) {
        openLink.href = stationUrl(currentStation);
      } else {
        openLink.removeAttribute("href");
      }
    }
  }

  function clearAudioSource() {
    if (!audioNode) return;

    audioNode.pause();
    audioNode.removeAttribute("src");
    audioNode.load();
  }

  function waitForAudioPlaybackStart(runId, timeoutMs = PLAYBACK_START_TIMEOUT_MS) {
    if (!audioNode) return Promise.reject(new Error("Audio element is unavailable."));

    return new Promise((resolve, reject) => {
      let timeoutId = 0;

      const cleanup = () => {
        windowRef.clearTimeout(timeoutId);
        audioNode.removeEventListener("playing", handleStarted);
        audioNode.removeEventListener("timeupdate", handleStarted);
        audioNode.removeEventListener("error", handleError);
        audioNode.removeEventListener("stalled", handleStalled);
      };

      const resolveIfCurrent = () => {
        if (!isCurrentPlaybackRun(runId)) {
          cleanup();
          reject(new Error("playback request was replaced"));
          return false;
        }

        cleanup();
        resolve();
        return true;
      };

      const handleStarted = () => {
        resolveIfCurrent();
      };

      const handleError = () => {
        cleanup();
        reject(new Error("stream failed to start after reload"));
      };

      const handleStalled = () => {
        if (isCurrentPlaybackRun(runId)) {
          scheduleBufferingNotice(runId, "Still waiting for stream data...", "player.still_waiting");
        }
      };

      timeoutId = windowRef.setTimeout(() => {
        cleanup();
        reject(new Error("stream did not start in time"));
      }, timeoutMs);

      audioNode.addEventListener("playing", handleStarted, { once: true });
      audioNode.addEventListener("timeupdate", handleStarted, { once: true });
      audioNode.addEventListener("error", handleError, { once: true });
      audioNode.addEventListener("stalled", handleStalled, { once: true });
    });
  }

  async function attemptCurrentStationPlayback(streamUrl, runId) {
    if (!audioNode) return;

    logPlayerEvent("playback-attempt", { streamUrl, runId });
    clearAudioSource();
    prepareAudioElementForMediaHandoff();

    if (!isCurrentPlaybackRun(runId)) {
      throw new Error("playback request was replaced");
    }

    audioNode.src = streamUrl;
    audioNode.load();
    scheduleBufferingNotice(runId, "Still loading stream...", "player.still_loading");

    const playbackStarted = waitForAudioPlaybackStart(runId);
    // Observe rejection immediately, even if play() rejects before this is awaited.
    playbackStarted.catch(() => {});
    logPlayerEvent("browser-audio-session", { result: configureBrowserAudioSession() });
    await audioNode.play();
    reapplyMediaSessionMetadata("audio-play-promise-resolved");
    await playbackStarted;

    if (!isCurrentPlaybackRun(runId)) {
      throw new Error("playback request was replaced");
    }

    clearBufferingNotice();
    logPlayerEvent("playback-attempt-started", { streamUrl, runId });
  }

  async function startCurrentStationPlayback(
    message,
    {
      preserveNetworkRecovery = false,
      recordHistoryEntry = true,
      retryOnce = true,
      messageKey,
    } = {},
  ) {
    if (message === undefined) { message = "Loading stream..."; messageKey = "player.loading"; }
    if (!audioNode || !currentStation) return false;

    playbackIntent = "playing";
    const resumesInterruptedNetworkPlayback =
      networkInterruptedPlayback && !preserveNetworkRecovery;
    if (!preserveNetworkRecovery) {
      cancelNetworkRecovery("playback-start");
    }

    const runId = nextPlaybackRun();
    logPlayerEvent("playback-start-request", { message, runId });

    const streamUrl = stationUrl(currentStation);
    if (!streamUrl) {
      setPlayerState("error", "This station has no playable stream URL.", "missing-stream-url", "player.missing");
      updatePlayerControls();
      return false;
    }

    startingPlayback = true;
    prepareAudioElementForMediaHandoff();
    mediaSessionController.setMediaSessionMetadata(currentStation, "playback-start-request");
    setPlayerState("loading", message, "playback-start-loading", messageKey);
    updatePlayerControls();

    try {
      try {
        await attemptCurrentStationPlayback(streamUrl, runId);
      } catch (firstError) {
        if (!isCurrentPlaybackRun(runId)) return false;
        if (!retryOnce) throw firstError;
        logPlayerEvent("playback-retry", { error: String(firstError), runId });
        setPlayerState("loading", "Retrying stream...", "playback-retry-loading", "player.retry");
        updatePlayerControls();
        await attemptCurrentStationPlayback(streamUrl, runId);
      }

      if (!isCurrentPlaybackRun(runId)) return false;
      setPlayerState("playing", "Playing in browser.", "playback-started", "player.playing");
      if (recordHistoryEntry && !identificationPreview && !resumesInterruptedNetworkPlayback) {
        await recordHistory(currentStation);
      }
      return true;
    } catch (error) {
      if (!isCurrentPlaybackRun(runId)) return false;
      logPlayerEvent("playback-start-failed", { error: String(error), runId });
      clearBufferingNotice();
      audioNode.pause();
      setPlayerState(
        "error",
        `Could not start this stream. Try Retry, Stop, or Open externally. ${error}`,
        "playback-start-error",
        "player.start_failed", { error: String(error) },
      );
      return false;
    } finally {
      if (isCurrentPlaybackRun(runId)) {
        startingPlayback = false;
        clearBufferingNotice();
        updatePlayerControls();
      }
    }
  }

  function pauseCurrentStationPlayback(message, messageKey) {
    if (message === undefined) { message = "Paused."; messageKey = "player.paused"; }
    if (hasLocalPlayback()) return pauseLocalPlayback();
    if (!audioNode || !currentStation) return;

    playbackIntent = "paused";
    cancelNetworkRecovery("pause");
    const runId = nextPlaybackRun();
    logPlayerEvent("playback-pause-request", { message, runId });
    startingPlayback = false;
    clearBufferingNotice();
    softPausingPlayback = true;
    clearAudioSource();
    mediaSessionController.setMediaSessionMetadata(currentStation, "playback-pause-request");
    setPlayerState("paused", message, "playback-paused", messageKey);
    updatePlayerControls();
    windowRef.setTimeout(() => {
      softPausingPlayback = false;
    }, 0);
  }

  function playStation(station, artworkRef = "") {
    return selectStation(station, artworkRef, false);
  }

  function previewStation(station) {
    return selectStation(station, "", true);
  }

  async function selectStation(station, artworkRef, preview) {
    if (!audioNode || !titleNode || !openLink) return;

    cancelNetworkRecovery("station-change");
    const streamUrl = stationUrl(station);
    if (!streamUrl) {
      if (!hasLocalPlayback()) setPlayerState("error", "This station has no playable stream URL.", "missing-stream-url", "player.missing");
      return;
    }

    if (hasLocalPlayback()) {
      nextPlaybackRun();
      localSource.clear();
      mediaSessionController.clearMediaSessionMetadata();
    }
    identificationPreview = preview;
    currentStation = station;
    artworkController?.show(currentStationTitle(), artworkRef);
    lastMetadataTimeupdateRunId = 0;
    prepareAudioElementForMediaHandoff();
    resetRecordedHistory();
    presentation?.clear(titleNode);
    titleNode.textContent = currentStationTitle();
    metadataController?.setStation(streamUrl, currentStationTitle());
    openLink.href = streamUrl;
    openLink.hidden = false;

    await startCurrentStationPlayback("Loading stream...", { messageKey: "player.loading" });
  }

  function stopPlayback() {
    if (!audioNode || !titleNode || !openLink) return;

    logPlayerEvent("playback-stop-request");
    playbackIntent = "stopped";
    cancelNetworkRecovery("stop");
    const runId = nextPlaybackRun();
    startingPlayback = false;
    stoppingPlayback = true;
    clearBufferingNotice();
    if (hasLocalPlayback()) localSource.clear();
    else clearAudioSource();

    currentStation = null;
    identificationPreview = false;
    artworkController?.clear();
    resetRecordedHistory();
    metadataController?.clear();
    if (presentation) presentation.present(titleNode, "player.empty", "Nothing playing yet");
    else titleNode.textContent = "Nothing playing yet";
    openLink.hidden = true;
    openLink.removeAttribute("href");

    mediaSessionController.clearMediaSessionMetadata();
    setPlayerState("idle", "Idle", "playback-stopped", "player.idle");
    updatePlayerControls();
    logPlayerEvent("playback-stopped", { runId });

    windowRef.setTimeout(() => {
      stoppingPlayback = false;
    }, 0);
  }

  async function togglePlayback() {
    if (hasLocalPlayback()) {
      if (startingPlayback) return;
      if (audioNode.paused) return resumeLocalPlayback();
      return pauseLocalPlayback();
    }
    if (!audioNode || !currentStation) return;

    logPlayerEvent("playback-toggle");

    if (playerState.current === "loading" || startingPlayback) {
      return;
    }

    if (playbackIntent === "paused" || audioNode.paused || playerState.current === "error") {
      await startCurrentStationPlayback(
        playerState.current === "error" ? "Retrying stream..." : "Resuming stream...",
        { messageKey: playerState.current === "error" ? "player.retry" : "player.resuming" },
      );
    } else {
      pauseCurrentStationPlayback("Paused.", "player.paused");
    }
  }

  function bindAudioEvents() {
    if (!audioNode) return;

    audioNode.addEventListener("play", () => {
      if (hasLocalPlayback()) {
        if (localMediaMatches() && !startingPlayback && !audioNode.paused) {
          playbackIntent = "playing";
          setPlayerState("playing", "Playing in browser.", "local-external-resume", "player.playing");
          updatePlayerControls();
        }
        return;
      }
      logPlayerEvent("audio-play");
      reapplyMediaSessionMetadata("audio-play-event");
      const hasActiveSource = Boolean(
        audioNode["currentSrc"] || audioNode.getAttribute("src"),
      );
      if (
        playbackIntent === "paused" &&
        currentStation && hasActiveSource && !audioNode.paused &&
        !startingPlayback && !softPausingPlayback && !stoppingPlayback &&
        playerState.current !== "error"
      ) {
        // The platform resumed an externally paused source. Reconcile the intent
        // without reconnecting or overriding explicit Pause/Stop teardown.
        playbackIntent = "playing";
        setPlayerState("playing", "Playing in browser.", "audio-external-resume", "player.playing");
        updatePlayerControls();
      } else if (
        playbackIntent === "playing" &&
        currentStation && !startingPlayback && !softPausingPlayback && !stoppingPlayback
      ) {
        void startCurrentStationPlayback("Restarting live stream...", { messageKey: "player.restarting" });
      }
    });

    audioNode.addEventListener("playing", () => {
      if (hasLocalPlayback()) {
        updatePlayerControls();
        return;
      }
      logPlayerEvent("audio-playing");
      reapplyMediaSessionMetadata("audio-playing-event");
      clearBufferingNotice();
      updatePlayerControls();
    });

    audioNode.addEventListener("timeupdate", () => {
      if (hasLocalPlayback()) { notifyLocalTransport(); return; }
      if (!currentStation || lastMetadataTimeupdateRunId === playbackRunId) return;
      lastMetadataTimeupdateRunId = playbackRunId;
      logPlayerEvent("audio-timeupdate-first");
      reapplyMediaSessionMetadata("audio-timeupdate-first");
    });

    audioNode.addEventListener("pause", () => {
      if (hasLocalPlayback()) {
        if (localMediaMatches() && !startingPlayback && audioNode.paused && !audioNode.ended && playbackIntent !== "paused") {
          playbackIntent = "paused";
          setPlayerState("paused", "Paused.", "local-external-pause", "player.paused");
          updatePlayerControls();
        }
        return;
      }
      logPlayerEvent("audio-pause");
      if (
        playbackIntent === "playing" &&
        currentStation &&
        !startingPlayback &&
        !softPausingPlayback &&
        !stoppingPlayback &&
        playerState.current !== "error"
      ) {
        // An external audio pause (not initiated by our controls) becomes
        // an intentional pause, so online/lifecycle callbacks cannot restart it.
        playbackIntent = "paused";
        cancelNetworkRecovery("audio-pause");
        clearBufferingNotice();
        mediaSessionController.setMediaSessionMetadata(currentStation, "playback-pause-request");
        setPlayerState("paused", "Paused.", "audio-pause", "player.paused");
      }
      updatePlayerControls();
    });

    audioNode.addEventListener("waiting", () => {
      if (hasLocalPlayback()) return;
      logPlayerEvent("audio-waiting");
      const hasActiveSource = Boolean(
        audioNode["currentSrc"] || audioNode.getAttribute("src"),
      );
      if (
        playbackIntent === "playing" &&
        currentStation &&
        hasActiveSource &&
        !stoppingPlayback &&
        playerState.current !== "error"
      ) {
        setPlayerState("loading", "Buffering stream...", "audio-waiting", "player.buffering");
        scheduleBufferingNotice(playbackRunId);
      }
      updatePlayerControls();
    });

    audioNode.addEventListener("error", () => {
      if (hasLocalPlayback()) {
        if (localMediaMatches() && audioNode.error) failLocal(localSource.getSession(), "local-audio-error");
        return;
      }
      logPlayerEvent("audio-error");
      clearBufferingNotice();
      const hasActiveSource = Boolean(
        audioNode["currentSrc"] || audioNode.getAttribute("src"),
      );
      if (
        playbackIntent === "playing" &&
        currentStation &&
        hasActiveSource &&
        !startingPlayback &&
        !stoppingPlayback
      ) {
        setPlayerState(
          "error",
          "Stream playback failed. Try Retry, Stop, or Open externally.",
          "audio-error",
          "player.failed",
        );
      }
      updatePlayerControls();
    });

    for (const eventName of ["durationchange", "seeked"]) {
      audioNode.addEventListener(eventName, () => { if (hasLocalPlayback()) notifyLocalTransport(); });
    }
    [
      "abort",
      "canplay",
      "emptied",
      "ended",
      "loadedmetadata",
      "loadstart",
      "stalled",
      "suspend",
    ].forEach((eventName) => {
      audioNode.addEventListener(eventName, () => {
        if (hasLocalPlayback()) {
          if (eventName === "ended") localEnded();
          else notifyLocalTransport();
          return;
        }
        logPlayerEvent(`audio-${eventName}`);
        if (["canplay", "loadedmetadata", "loadstart", "stalled"].includes(eventName)) {
          reapplyMediaSessionMetadata(`audio-${eventName}`);
        }
      });
    });
  }

  function lifecycleMessage(state, reason) {
    if (reason === "window-online" && state === "paused") {
      return "Network is back. Resume playback when ready.";
    }

    if (state === "idle") return "Idle";
    if (state === "loading") return "Loading stream...";
    if (state === "playing") return "Playing in browser.";
    if (state === "paused") return "Paused.";
    return (presentation ? lastStatusMessage : statusNode?.textContent) || "Stream playback failed.";
  }

  function reconcileLifecycleState(reason, { recoverFromError = false } = {}) {
    if (hasLocalPlayback()) {
      // Network changes and page visibility never reload a local File.
      reapplyMediaSessionMetadata(reason);
      return;
    }
    reapplyMediaSessionMetadata(reason);

    let state = playerState.current;
    if (!currentStation) {
      state = "idle";
    } else if (playbackIntent === "paused") {
      state = "paused";
    } else if (startingPlayback) {
      state = "loading";
    } else if (playerState.current === "error" && !recoverFromError) {
      state = "error";
    } else if (audioNode?.error) {
      state = "error";
    } else if (audioNode?.paused) {
      state = "paused";
    } else {
      state = "playing";
    }

    const messageKey = reason === "window-online" && state === "paused"
      ? "player.network_back"
      : ({ idle: "player.idle", loading: "player.loading", playing: "player.playing", paused: "player.paused" })[state] || lastStatusKey;
    const transition = setPlayerState(state, lifecycleMessage(state, reason), reason, messageKey, state === "error" ? lastStatusParams : {});
    updatePlayerControls();
    return transition;
  }

  async function recoverPlaybackAfterNetworkReturn() {
    if (
      !networkInterruptedPlayback ||
      playbackIntent !== "playing" ||
      networkRecoveryActive ||
      !currentStation ||
      !audioNode
    ) {
      return false;
    }

    networkRecoveryActive = true;
    const generation = networkRecoveryGeneration;
    const recoveryStation = currentStation;
    logPlayerEvent("network-recovery-started", { generation });

    try {
      for (let index = 0; index < networkRecoveryDelaysMs.length; index += 1) {
        const delayMs = networkRecoveryDelaysMs[index];
        if (delayMs > 0) {
          const delaySeconds = Math.ceil(delayMs / 1000);
          setPlayerState(
            "error",
            `Reconnecting stream in ${delaySeconds}s. Use Retry to reconnect now.`,
            "network-recovery-waiting",
            "player.reconnect_wait", { seconds: delaySeconds },
          );
          updatePlayerControls();
        }
        const shouldContinue = await waitForNetworkRecoveryDelay(delayMs, generation);
        if (
          !shouldContinue ||
          playbackIntent !== "playing" ||
          generation !== networkRecoveryGeneration ||
          !networkInterruptedPlayback ||
          currentStation !== recoveryStation
        ) {
          return false;
        }

        logPlayerEvent("network-recovery-attempt", {
          attempt: index + 1,
          delayMs,
          generation,
        });
        const recovered = await startCurrentStationPlayback("Reconnecting stream...", {
          messageKey: "player.reconnecting",
          preserveNetworkRecovery: true,
          recordHistoryEntry: false,
          retryOnce: false,
        });

        if (generation !== networkRecoveryGeneration || currentStation !== recoveryStation) {
          return false;
        }
        if (recovered) {
          networkInterruptedPlayback = false;
          logPlayerEvent("network-recovery-succeeded", {
            attempt: index + 1,
            generation,
          });
          return true;
        }
      }

      if (generation === networkRecoveryGeneration && networkInterruptedPlayback) {
        setPlayerState(
          "error",
          "Could not reconnect to the stream. Try Retry, Stop, or Open externally.",
          "network-recovery-exhausted",
          "player.reconnect_failed",
        );
        updatePlayerControls();
        logPlayerEvent("network-recovery-exhausted", { generation });
      }
      return false;
    } finally {
      if (generation === networkRecoveryGeneration) {
        networkRecoveryActive = false;
        networkRecoveryWait = null;
      }
    }
  }

  function bindLifecycleEvents() {
    if (typeof documentRef !== "undefined") {
      documentRef.addEventListener("visibilitychange", () => {
        const visibilityReason =
          documentRef.visibilityState === "hidden" ? "document-hidden" : "document-visible";
        logPlayerEvent("document-visibilitychange", { visibilityReason });
        reconcileLifecycleState(visibilityReason);
      });
    }

    windowRef.addEventListener("pagehide", () => {
      logPlayerEvent("window-pagehide");
      reconcileLifecycleState("window-pagehide");
    });

    windowRef.addEventListener("pageshow", () => {
      logPlayerEvent("window-pageshow");
      reconcileLifecycleState("window-pageshow");
    });

    windowRef.addEventListener("online", () => {
      logPlayerEvent("window-online");
      if (networkInterruptedPlayback) {
        void recoverPlaybackAfterNetworkReturn();
      } else {
        reconcileLifecycleState("window-online", { recoverFromError: true });
      }
    });

    windowRef.addEventListener("offline", () => {
      logPlayerEvent("window-offline");
      if (!currentStation) return;

      const shouldRecover =
        playbackIntent === "playing" && (
          networkInterruptedPlayback ||
        startingPlayback ||
        !audioNode.paused ||
          playerState.current === "loading" ||
          playerState.current === "playing"
        );
      cancelNetworkRecovery("window-offline", { clearIntent: false });

      if (!shouldRecover) {
        logPlayerEvent("network-recovery-skipped", { reason: "playback-not-active" });
        reconcileLifecycleState("window-offline");
        return;
      }

      const runId = nextPlaybackRun();
      networkInterruptedPlayback = true;
      startingPlayback = false;
      clearBufferingNotice();
      softPausingPlayback = true;
      audioNode.pause();
      setPlayerState(
        "error",
        "Browser is offline. Playback will reconnect when network returns.",
        "window-offline",
        "player.offline",
      );
      updatePlayerControls();
      logPlayerEvent("playback-invalidated", { reason: "window-offline", runId });
      windowRef.setTimeout(() => {
        softPausingPlayback = false;
      }, 0);
    });
  }

  function initialize() {
    if (initialized) return;
    initialized = true;

    if (toggleButton) {
      toggleButton.addEventListener("click", togglePlayback);
    }

    if (stopButton) {
      stopButton.addEventListener("click", stopPlayback);
    }

    bindAudioEvents();
    bindLifecycleEvents();
    updatePlayerControls();
  }

  return {
    debugSnapshot,
    getCurrentStation,
    getLocalTrack,
    getLocalTransport,
    seekLocal,
    navigateLocal,
    setLocalModes,
    resetLocalPlayback,
    hasLocalPlayback,
    playLocal,
    resumeLocalPlayback,
    initialize,
    pauseCurrentStationPlayback,
    playStation,
    previewStation,
    setPlayerState,
    startCurrentStationPlayback,
    stopPlayback,
    togglePlayback,
    updatePlayerControls,
  };
}
