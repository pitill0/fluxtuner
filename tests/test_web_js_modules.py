from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
STATIC_JS_ROOT = REPOSITORY_ROOT / "fluxtuner" / "web" / "static" / "js"


def _run_es_module(tmp_path: Path, module_name: str, script: str) -> dict[str, object]:
    node = shutil.which("node")
    if node is None:
        pytest.fail("Node.js is required by the Web JavaScript test suite.")

    source_path = STATIC_JS_ROOT / module_name
    module_path = tmp_path / source_path.with_suffix(".mjs").name
    module_path.write_text(source_path.read_text(encoding="utf-8"), encoding="utf-8")

    completed = subprocess.run(
        [node, "--input-type=module", "--eval", script, str(module_path)],
        cwd=REPOSITORY_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )

    return json.loads(completed.stdout)


def test_player_runtime_delegates_after_single_attachment(tmp_path: Path) -> None:
    result = _run_es_module(
        tmp_path,
        "player-runtime.js",
        r"""
const { createPlayerRuntime } = await import(process.argv[1]);
const runtime = createPlayerRuntime();
const calls = [];

const controller = {
  debugSnapshot(details) {
    calls.push(["debugSnapshot", details]);
    return { attached: true, details };
  },
  getCurrentStation() {
    calls.push(["getCurrentStation"]);
    return { name: "Flux FM" };
  },
  pauseCurrentStationPlayback(message) {
    calls.push(["pause", message]);
    return "paused";
  },
  playStation(station) {
    calls.push(["play", station]);
    return "playing";
  },
  previewStation(station) {
    calls.push(["preview", station]);
    return "previewing";
  },
  setPlayerState(...args) {
    calls.push(["state", ...args]);
    return "updated";
  },
  startCurrentStationPlayback(message) {
    calls.push(["start", message]);
    return "started";
  },
  stopPlayback(...args) {
    calls.push(["stop", ...args]);
    return "stopped";
  },
};

const attached = runtime.attach(controller);
console.log(JSON.stringify({
  attachedIdentity: attached === controller,
  snapshot: runtime.debugSnapshot({ source: "test" }),
  station: runtime.getCurrentStation(),
  pause: runtime.pauseCurrentStationPlayback("pause message"),
  play: runtime.playStation({ name: "Station" }),
  preview: runtime.previewStation({ name: "Preview" }),
  state: runtime.setPlayerState("playing", "Ready"),
  start: runtime.startCurrentStationPlayback("start message"),
  stop: runtime.stopPlayback("logout"),
  calls,
}));
""",
    )

    assert result["attachedIdentity"] is True
    assert result["snapshot"] == {"attached": True, "details": {"source": "test"}}
    assert result["station"] == {"name": "Flux FM"}
    assert result["pause"] == "paused"
    assert result["play"] == "playing"
    assert result["preview"] == "previewing"
    assert result["state"] == "updated"
    assert result["start"] == "started"
    assert result["stop"] == "stopped"
    assert result["calls"] == [
        ["debugSnapshot", {"source": "test"}],
        ["getCurrentStation"],
        ["pause", "pause message"],
        ["play", {"name": "Station"}],
        ["preview", {"name": "Preview"}],
        ["state", "playing", "Ready"],
        ["start", "start message"],
        ["stop", "logout"],
    ]


def test_player_runtime_rejects_invalid_or_repeated_attachment(tmp_path: Path) -> None:
    result = _run_es_module(
        tmp_path,
        "player-runtime.js",
        r"""
const { createPlayerRuntime } = await import(process.argv[1]);

function capture(action) {
  try {
    action();
    return null;
  } catch (error) {
    return { name: error.name, message: error.message };
  }
}

const invalidRuntime = createPlayerRuntime();
const invalid = capture(() => invalidRuntime.attach(null));

const repeatedRuntime = createPlayerRuntime();
repeatedRuntime.attach({});
const repeated = capture(() => repeatedRuntime.attach({}));

console.log(JSON.stringify({ invalid, repeated }));
""",
    )

    assert result["invalid"] == {
        "name": "TypeError",
        "message": "Player runtime requires a controller object.",
    }
    assert result["repeated"] == {
        "name": "Error",
        "message": "Player runtime controller is already attached.",
    }


def test_player_runtime_fails_fast_for_operations_before_attachment(tmp_path: Path) -> None:
    result = _run_es_module(
        tmp_path,
        "player-runtime.js",
        r"""
const { createPlayerRuntime } = await import(process.argv[1]);
const runtime = createPlayerRuntime();

function capture(action) {
  try {
    action();
    return null;
  } catch (error) {
    return { name: error.name, message: error.message };
  }
}

console.log(JSON.stringify({
  snapshot: runtime.debugSnapshot({ source: "early-debug" }),
  station: runtime.getCurrentStation(),
  playError: capture(() => runtime.playStation({ name: "Station" })),
  stopError: capture(() => runtime.stopPlayback()),
}));
""",
    )

    assert result["snapshot"] == {"details": {"source": "early-debug"}}
    assert result["station"] is None
    assert result["playError"] == {
        "name": "Error",
        "message": "Player runtime controller is not attached.",
    }
    assert result["stopError"] == {
        "name": "Error",
        "message": "Player runtime controller is not attached.",
    }


@pytest.mark.parametrize("setup_available", [False, True])
def test_application_bootstrap_executes_runtime_contract(
    tmp_path: Path,
    setup_available: bool,
) -> None:
    result = _run_es_module(
        tmp_path,
        "app-bootstrap.js",
        f"""
const {{ bootstrapApplication }} = await import(process.argv[1]);
const calls = [];

await bootstrapApplication({{
  loadSetupState: async () => calls.push("loadSetupState"),
  playerController: {{
    initialize: () => calls.push("playerController.initialize"),
  }},
  setupController: {{
    isSetupAvailable: () => {{
      calls.push("setupController.isSetupAvailable");
      return {str(setup_available).lower()};
    }},
  }},
  setupMediaSessionHandlers: () => calls.push("setupMediaSessionHandlers"),
  updateAuthUi: () => calls.push("updateAuthUi"),
  updateSetupUi: () => calls.push("updateSetupUi"),
}});

console.log(JSON.stringify({{ calls }}));
""",
    )

    expected = [
        "setupMediaSessionHandlers",
        "playerController.initialize",
        "updateSetupUi",
        "updateAuthUi",
        "loadSetupState",
        "setupController.isSetupAvailable",
    ]
    if setup_available:
        expected.extend(["updateSetupUi", "updateAuthUi"])

    assert result["calls"] == expected


def test_web_player_state_model_enforces_explicit_transitions(tmp_path: Path) -> None:
    result = _run_es_module(
        tmp_path,
        "player.js",
        r"""
const {
  PLAYER_STATES,
  PLAYER_STATE_TRANSITIONS,
  createPlayerStateModel,
} = await import(process.argv[1]);

function capture(action) {
  try {
    action();
    return null;
  } catch (error) {
    return { name: error.name, message: error.message };
  }
}

const model = createPlayerStateModel();
const transitions = [
  model.transition("loading"),
  model.transition("playing"),
  model.transition("paused"),
  model.transition("loading"),
  model.transition("error"),
  model.transition("idle"),
];

const invalidState = capture(() => model.transition("buffering"));
const invalidTransitionModel = createPlayerStateModel();
const invalidTransition = capture(() => invalidTransitionModel.transition("paused"));

console.log(JSON.stringify({
  states: PLAYER_STATES,
  transitionKeys: Object.keys(PLAYER_STATE_TRANSITIONS),
  transitions,
  finalState: model.current,
  invalidState,
  invalidTransition,
  invalidTransitionState: invalidTransitionModel.current,
}));
""",
    )

    assert result["states"] == ["idle", "loading", "playing", "paused", "error"]
    assert result["transitionKeys"] == ["idle", "loading", "playing", "paused", "error"]
    assert result["transitions"] == [
        {"previousState": "idle", "state": "loading"},
        {"previousState": "loading", "state": "playing"},
        {"previousState": "playing", "state": "paused"},
        {"previousState": "paused", "state": "loading"},
        {"previousState": "loading", "state": "error"},
        {"previousState": "error", "state": "idle"},
    ]
    assert result["finalState"] == "idle"
    assert result["invalidState"] == {
        "name": "TypeError",
        "message": "Unknown player state: buffering",
    }
    assert result["invalidTransition"] == {
        "name": "Error",
        "message": "Invalid player state transition: idle -> paused",
    }
    assert result["invalidTransitionState"] == "idle"


def test_web_player_controller_projects_internal_state_to_dom(tmp_path: Path) -> None:
    result = _run_es_module(
        tmp_path,
        "player.js",
        r"""
const { createPlayerController } = await import(process.argv[1]);

const playerBar = { dataset: {} };
const statusNode = { textContent: "" };
const mediaUpdates = [];

const controller = createPlayerController({
  audioNode: null,
  playerBar,
  titleNode: null,
  statusNode,
  toggleButton: null,
  stopButton: null,
  openLink: null,
  stationUrl: (station) => {
    if (!station) throw new Error("stationUrl requires a station");
    return station.url || "";
  },
  logPlayerEvent: () => {},
  mediaSessionController: {
    debugSnapshot() {
      return null;
    },
    updateMediaSessionState(state, reason) {
      mediaUpdates.push([state, reason]);
    },
  },
  recordHistory: async () => {},
  resetRecordedHistory: () => {},
  windowRef: {
    addEventListener() {},
    clearTimeout() {},
    setTimeout() {
      return 0;
    },
  },
  documentRef: {
    addEventListener() {},
    visibilityState: "visible",
  },
});

const initial = controller.debugSnapshot();
const loading = controller.setPlayerState("loading", "Loading stream...", "test-loading");
const loadingSnapshot = controller.debugSnapshot();
const error = controller.setPlayerState("error", "Failed.", "test-error");

console.log(JSON.stringify({
  initial,
  loading,
  loadingSnapshot,
  error,
  domState: playerBar.dataset.state,
  status: statusNode.textContent,
  mediaUpdates,
}));
""",
    )

    assert result["initial"]["state"] == "idle"
    assert result["loading"] == {"previousState": "idle", "state": "loading"}
    assert result["loadingSnapshot"]["state"] == "loading"
    assert result["error"] == {"previousState": "loading", "state": "error"}
    assert result["domState"] == "error"
    assert result["status"] == "Failed."
    assert result["mediaUpdates"] == [
        ["loading", "test-loading"],
        ["error", "test-error"],
    ]


def test_web_player_controller_confirms_current_playback_attempt(tmp_path: Path) -> None:
    result = _run_es_module(
        tmp_path,
        "player.js",
        r"""
const { createPlayerController } = await import(process.argv[1]);

class FakeEventTarget {
  constructor() { this.listeners = new Map(); }
  addEventListener(name, callback, options = {}) {
    const entries = this.listeners.get(name) || [];
    entries.push({ callback, once: Boolean(options?.once) });
    this.listeners.set(name, entries);
  }
  removeEventListener(name, callback) {
    const entries = this.listeners.get(name) || [];
    this.listeners.set(name, entries.filter((entry) => entry.callback !== callback));
  }
  dispatch(name) {
    const entries = [...(this.listeners.get(name) || [])];
    for (const entry of entries) {
      entry.callback({ type: name });
      if (entry.once) this.removeEventListener(name, entry.callback);
    }
  }
}

class FakeAudio extends FakeEventTarget {
  constructor() {
    super();
    this.attributes = new Map();
    this.paused = true;
    this.ended = false;
    this.readyState = 0;
    this.networkState = 0;
    this.currentSrc = "";
    this.src = "";
    this.crossOrigin = "";
    this.title = "";
    this.controls = false;
    this.preload = "";
    this.error = null;
  }
  getAttribute(name) { return this.attributes.get(name) || ""; }
  setAttribute(name, value) { this.attributes.set(name, String(value)); }
  removeAttribute(name) {
    this.attributes.delete(name);
    if (name === "src") { this.src = ""; this.currentSrc = ""; }
  }
  load() { this.currentSrc = this.src; }
  pause() { this.paused = true; }
  async play() {
    this.paused = false;
    this.currentSrc = this.src;
    queueMicrotask(() => this.dispatch("playing"));
  }
}

const audioNode = new FakeAudio();
const playerBar = { dataset: {} };
const titleNode = { textContent: "" };
const statusNode = { textContent: "" };
const toggleButton = { disabled: false, textContent: "" };
const stopButton = { disabled: false };
const openLink = {
  hidden: true,
  href: "",
  removeAttribute(name) { if (name === "href") this.href = ""; },
};
const history = [];
const mediaUpdates = [];

const controller = createPlayerController({
  audioNode,
  playerBar,
  titleNode,
  statusNode,
  toggleButton,
  stopButton,
  openLink,
  stationUrl: (station) => station.url,
  logPlayerEvent: () => {},
  mediaSessionController: {
    clearMediaSessionMetadata() {},
    debugSnapshot() { return null; },
    reapplyCurrentMetadata() {},
    setMediaSessionMetadata() {},
    updateMediaSessionState(state, reason) { mediaUpdates.push([state, reason]); },
  },
  async recordHistory(station) { history.push(station.name); },
  resetRecordedHistory() {},
  windowRef: { addEventListener() {}, clearTimeout, setTimeout },
  documentRef: { addEventListener() {}, visibilityState: "visible" },
});

await controller.playStation({ name: "Flux FM", url: "https://radio.example/stream" });

console.log(JSON.stringify({
  state: playerBar.dataset.state,
  status: statusNode.textContent,
  title: titleNode.textContent,
  station: controller.getCurrentStation(),
  src: audioNode.src,
  paused: audioNode.paused,
  history,
  mediaUpdates,
  controls: {
    toggleDisabled: toggleButton.disabled,
    toggleText: toggleButton.textContent,
    stopDisabled: stopButton.disabled,
  },
}));
""",
    )

    assert result["state"] == "playing"
    assert result["status"] == "Playing in browser."
    assert result["title"] == "Flux FM"
    assert result["station"] == {"name": "Flux FM", "url": "https://radio.example/stream"}
    assert result["src"] == "https://radio.example/stream"
    assert result["paused"] is False
    assert result["history"] == ["Flux FM"]
    assert result["mediaUpdates"][-1] == ["playing", "playback-started"]
    assert result["controls"] == {
        "toggleDisabled": False,
        "toggleText": "Pause",
        "stopDisabled": False,
    }


def test_web_player_controller_replaces_or_stops_pending_attempts(tmp_path: Path) -> None:
    result = _run_es_module(
        tmp_path,
        "player.js",
        r"""
const { createPlayerController } = await import(process.argv[1]);

class FakeEventTarget {
  constructor() { this.listeners = new Map(); }
  addEventListener(name, callback, options = {}) {
    const entries = this.listeners.get(name) || [];
    entries.push({ callback, once: Boolean(options?.once) });
    this.listeners.set(name, entries);
  }
  removeEventListener(name, callback) {
    const entries = this.listeners.get(name) || [];
    this.listeners.set(name, entries.filter((entry) => entry.callback !== callback));
  }
  dispatch(name) {
    const entries = [...(this.listeners.get(name) || [])];
    for (const entry of entries) {
      entry.callback({ type: name });
      if (entry.once) this.removeEventListener(name, entry.callback);
    }
  }
}

class ControlledAudio extends FakeEventTarget {
  constructor() {
    super();
    this.attributes = new Map();
    this.paused = true;
    this.ended = false;
    this.readyState = 0;
    this.networkState = 0;
    this.currentSrc = "";
    this.src = "";
    this.crossOrigin = "";
    this.title = "";
    this.controls = false;
    this.preload = "";
    this.error = null;
    this.playResolvers = [];
  }
  getAttribute(name) { return this.attributes.get(name) || ""; }
  setAttribute(name, value) { this.attributes.set(name, String(value)); }
  removeAttribute(name) {
    this.attributes.delete(name);
    if (name === "src") { this.src = ""; this.currentSrc = ""; }
  }
  load() { this.currentSrc = this.src; }
  pause() { this.paused = true; }
  play() {
    this.paused = false;
    this.currentSrc = this.src;
    return Promise.resolve();
  }
  resolveLatestPlay() {
    const resolve = this.playResolvers.at(-1);
    if (resolve) resolve();
  }
}

function createController(audioNode, history) {
  const playerBar = { dataset: {} };
  const titleNode = { textContent: "" };
  const statusNode = { textContent: "" };
  const toggleButton = { disabled: false, textContent: "" };
  const stopButton = { disabled: false };
  const openLink = {
    hidden: true,
    href: "",
    removeAttribute(name) { if (name === "href") this.href = ""; },
  };
  const controller = createPlayerController({
    audioNode,
    playerBar,
    titleNode,
    statusNode,
    toggleButton,
    stopButton,
    openLink,
    stationUrl: (station) => station.url,
    logPlayerEvent: () => {},
    mediaSessionController: {
      clearMediaSessionMetadata() {},
      debugSnapshot() { return null; },
      reapplyCurrentMetadata() {},
      setMediaSessionMetadata() {},
      updateMediaSessionState() {},
    },
    async recordHistory(station) { history.push(station.name); },
    resetRecordedHistory() {},
    windowRef: { addEventListener() {}, clearTimeout, setTimeout },
    documentRef: { addEventListener() {}, visibilityState: "visible" },
  });
  return { controller, playerBar, titleNode, statusNode, openLink };
}

const replacementAudio = new ControlledAudio();
const replacementHistory = [];
const replacement = createController(replacementAudio, replacementHistory);
const first = replacement.controller.playStation({ name: "Station A", url: "https://radio.example/a" });
await Promise.resolve();
const second = replacement.controller.playStation({ name: "Station B", url: "https://radio.example/b" });
await Promise.resolve();
replacementAudio.dispatch("playing");
await Promise.all([first, second]);

const stoppedAudio = new ControlledAudio();
const stoppedHistory = [];
const stopped = createController(stoppedAudio, stoppedHistory);
const pending = stopped.controller.playStation({ name: "Station C", url: "https://radio.example/c" });
await Promise.resolve();
stopped.controller.stopPlayback();
stoppedAudio.dispatch("playing");
await pending;

console.log(JSON.stringify({
  replacement: {
    state: replacement.playerBar.dataset.state,
    station: replacement.controller.getCurrentStation(),
    title: replacement.titleNode.textContent,
    src: replacementAudio.src,
    history: replacementHistory,
  },
  stopped: {
    state: stopped.playerBar.dataset.state,
    station: stopped.controller.getCurrentStation(),
    title: stopped.titleNode.textContent,
    status: stopped.statusNode.textContent,
    src: stoppedAudio.src,
    paused: stoppedAudio.paused,
    openHidden: stopped.openLink.hidden,
    history: stoppedHistory,
  },
}));
""",
    )

    assert result["replacement"] == {
        "state": "playing",
        "station": {"name": "Station B", "url": "https://radio.example/b"},
        "title": "Station B",
        "src": "https://radio.example/b",
        "history": ["Station B"],
    }
    assert result["stopped"] == {
        "state": "idle",
        "station": None,
        "title": "Nothing playing yet",
        "status": "Idle",
        "src": "",
        "paused": True,
        "openHidden": True,
        "history": [],
    }


def test_web_player_pause_invalidates_pending_attempt_and_ignores_late_playing(
    tmp_path: Path,
) -> None:
    result = _run_es_module(
        tmp_path,
        "player.js",
        r"""
const { createPlayerController } = await import(process.argv[1]);

class FakeEventTarget {
  constructor() {
    this.listeners = new Map();
  }

  addEventListener(name, callback, options = {}) {
    const entries = this.listeners.get(name) || [];
    entries.push({ callback, once: Boolean(options?.once) });
    this.listeners.set(name, entries);
  }

  removeEventListener(name, callback) {
    const entries = this.listeners.get(name) || [];
    this.listeners.set(
      name,
      entries.filter((entry) => entry.callback !== callback),
    );
  }

  dispatch(name) {
    const entries = [...(this.listeners.get(name) || [])];
    for (const entry of entries) {
      entry.callback({ type: name });
      if (entry.once) {
        this.removeEventListener(name, entry.callback);
      }
    }
  }
}

const audioNode = new FakeEventTarget();
Object.assign(audioNode, {
  attributes: new Map(),
  paused: true,
  ended: false,
  readyState: 0,
  networkState: 0,
  currentSrc: "",
  src: "",
  crossOrigin: "",
  title: "",
  controls: false,
  preload: "",
  error: null,
  loadCalls: 0,
  getAttribute(name) {
    return this.attributes.get(name) || "";
  },
  setAttribute(name, value) {
    this.attributes.set(name, String(value));
  },
  removeAttribute(name) {
    this.attributes.delete(name);
    if (name === "src") {
      this.src = "";
      this.currentSrc = "";
    }
  },
  load() {
    this.loadCalls += 1;
    this.currentSrc = this.src;
  },
  pause() {
    this.paused = true;
  },
  async play() {
    this.paused = false;
    this.currentSrc = this.src;
  },
});

const playerBar = { dataset: {} };
const titleNode = { textContent: "" };
const statusNode = { textContent: "" };
const history = [];
const events = [];

const controller = createPlayerController({
  audioNode,
  playerBar,
  titleNode,
  statusNode,
  toggleButton: {
    disabled: false,
    textContent: "",
    addEventListener() {},
  },
  stopButton: {
    disabled: false,
    addEventListener() {},
  },
  openLink: {
    hidden: true,
    href: "",
    removeAttribute(name) {
      if (name === "href") {
        this.href = "";
      }
    },
  },
  stationUrl: (station) => station.url,
  logPlayerEvent(eventName, details = {}) {
    events.push([eventName, details]);
  },
  mediaSessionController: {
    clearMediaSessionMetadata() {},
    debugSnapshot() {
      return null;
    },
    reapplyCurrentMetadata() {},
    setMediaSessionMetadata() {},
    updateMediaSessionState() {},
  },
  async recordHistory(station) {
    history.push(station.name);
  },
  resetRecordedHistory() {},
  windowRef: {
    addEventListener() {},
    clearTimeout,
    setTimeout,
  },
  documentRef: {
    addEventListener() {},
    visibilityState: "visible",
  },
});

controller.initialize();

const pending = controller.playStation({
  name: "Flux FM",
  url: "https://radio.example/stream",
});
await Promise.resolve();

const loadingSnapshot = controller.debugSnapshot();
const srcBeforePause = audioNode.src;
const loadCallsBeforePause = audioNode.loadCalls;

controller.pauseCurrentStationPlayback("Paused from system controls.");

const pausedSnapshot = controller.debugSnapshot();
const srcAfterPause = audioNode.src;
const loadCallsAfterPause = audioNode.loadCalls;

audioNode.dispatch("playing");
await pending;
audioNode.dispatch("playing");

const finalSnapshot = controller.debugSnapshot();

console.log(JSON.stringify({
  loadingSnapshot,
  pausedSnapshot,
  finalSnapshot,
  state: playerBar.dataset.state,
  status: statusNode.textContent,
  paused: audioNode.paused,
  srcBeforePause,
  srcAfterPause,
  loadCallsBeforePause,
  loadCallsAfterPause,
  history,
  playerStateEvents: events
    .filter(([name]) => name === "player-state")
    .map(([, details]) => details.state),
}));
""",
    )

    assert result["loadingSnapshot"]["state"] == "loading"
    assert result["loadingSnapshot"]["flags"]["startingPlayback"] is True
    assert result["loadingSnapshot"]["playbackRunId"] == 1

    assert result["pausedSnapshot"]["state"] == "paused"
    assert result["pausedSnapshot"]["flags"]["startingPlayback"] is False
    assert result["pausedSnapshot"]["playbackRunId"] == 2

    assert result["finalSnapshot"]["state"] == "paused"
    assert result["finalSnapshot"]["flags"]["startingPlayback"] is False
    assert result["finalSnapshot"]["playbackRunId"] == 2
    assert result["state"] == "paused"
    assert result["status"] == "Paused from system controls."
    assert result["paused"] is True
    assert result["srcBeforePause"] == "https://radio.example/stream"
    assert result["srcAfterPause"] == ""
    assert result["loadCallsAfterPause"] == result["loadCallsBeforePause"] + 1
    assert result["history"] == []
    assert result["playerStateEvents"] == ["loading", "paused"]


def test_web_player_intentional_pause_ignores_teardown_audio_error(
    tmp_path: Path,
) -> None:
    result = _run_es_module(
        tmp_path,
        "player.js",
        r"""
const { createPlayerController } = await import(process.argv[1]);

class FakeEventTarget {
  constructor() {
    this.listeners = new Map();
  }

  addEventListener(name, callback, options = {}) {
    const entries = this.listeners.get(name) || [];
    entries.push({ callback, once: Boolean(options.once) });
    this.listeners.set(name, entries);
  }

  removeEventListener(name, callback) {
    const entries = this.listeners.get(name) || [];
    this.listeners.set(
      name,
      entries.filter((entry) => entry.callback !== callback),
    );
  }

  dispatch(name) {
    const entries = [...(this.listeners.get(name) || [])];
    for (const entry of entries) {
      entry.callback({ type: name });
      if (entry.once) {
        this.removeEventListener(name, entry.callback);
      }
    }
  }
}

const audioNode = new FakeEventTarget();

Object.assign(audioNode, {
  attributes: new Map(),
  paused: true,
  ended: false,
  readyState: 0,
  networkState: 0,
  currentSrc: "",
  src: "",
  crossOrigin: "",
  title: "",
  controls: false,
  preload: "",
  error: null,
  emitTeardownError: false,

  getAttribute(name) {
    return this.attributes.get(name) || "";
  },

  setAttribute(name, value) {
    this.attributes.set(name, String(value));
  },

  removeAttribute(name) {
    this.attributes.delete(name);
    if (name === "src") {
      this.src = "";
      this.currentSrc = "";
    }
  },

  load() {
    this.currentSrc = this.src;

    if (!this.src) {
      queueMicrotask(() => this.dispatch("emptied"));
      if (this.emitTeardownError) {
        queueMicrotask(() => {
          this.error = {
            code: 4,
            message: "teardown source unavailable",
          };
          this.dispatch("error");
        });
      }
    }
  },

  pause() {
    this.paused = true;
    queueMicrotask(() => this.dispatch("pause"));
  },

  async play() {
    this.paused = false;
    this.error = null;
    this.currentSrc = this.src;
    queueMicrotask(() => this.dispatch("playing"));
  },
});

const playerBar = { dataset: {} };
const titleNode = { textContent: "" };
const statusNode = { textContent: "" };

const toggleButton = {
  disabled: false,
  textContent: "",
  dataset: {},
  addEventListener() {},
  querySelector() {
    return null;
  },
  setAttribute() {},
};

const stopButton = {
  disabled: false,
  dataset: {},
  addEventListener() {},
  querySelector() {
    return null;
  },
  setAttribute() {},
};

const openLink = {
  hidden: true,
  href: "",
  removeAttribute(name) {
    if (name === "href") this.href = "";
  },
};

const events = [];

const controller = createPlayerController({
  audioNode,
  playerBar,
  titleNode,
  statusNode,
  toggleButton,
  stopButton,
  openLink,
  stationUrl: (station) => station.url,
  logPlayerEvent(eventName, details = {}) {
    events.push([eventName, details]);
  },
  mediaSessionController: {
    clearMediaSessionMetadata() {},
    debugSnapshot() {
      return null;
    },
    reapplyCurrentMetadata() {},
    setMediaSessionMetadata() {},
    updateMediaSessionState() {},
  },
  metadataController: {
    clear() {},
    setStation() {},
    updatePlaybackState() {},
  },
  async recordHistory() {},
  resetRecordedHistory() {},
  windowRef: {
    addEventListener() {},
    clearTimeout,
    setTimeout,
  },
  documentRef: {
    addEventListener() {},
    visibilityState: "visible",
  },
});

controller.initialize();

await controller.playStation({
  name: "Flux FM",
  url: "https://radio.example/stream",
});

/*
 * Flush teardown events queued by the source clear performed at playback
 * startup. They happen while startingPlayback is true and are intentionally
 * ignored by the controller.
 */
await Promise.resolve();
await new Promise((resolve) => setImmediate(resolve));

const beforePause = controller.debugSnapshot();

audioNode.emitTeardownError = true;

controller.pauseCurrentStationPlayback("Paused intentionally.");

const immediatelyPaused = controller.debugSnapshot();

/*
 * pause(), removeAttribute("src") and load() can cause media teardown events.
 * Flush microtasks before the zero-delay soft-pause guard is released.
 */
await Promise.resolve();

const afterTeardownEvents = controller.debugSnapshot();

await new Promise((resolve) => setTimeout(resolve, 0));

const afterGuardRelease = controller.debugSnapshot();

/*
 * Teardown events may also arrive after the short soft-pause guard has been
 * released. With no active source they must remain observational only.
 */
audioNode.dispatch("waiting");
audioNode.dispatch("error");

const afterLateTeardownEvents = controller.debugSnapshot();

console.log(JSON.stringify({
  beforePause,
  immediatelyPaused,
  afterTeardownEvents,
  afterGuardRelease,
  afterLateTeardownEvents,
  state: playerBar.dataset.state,
  status: statusNode.textContent,
  src: audioNode.src,
  eventNames: events.map(([name]) => name),
  stateReasons: events
    .filter(([name]) => name === "player-state")
    .map(([, details]) => [details.state, details.reason]),
}));
""",
    )

    assert result["beforePause"]["state"] == "playing"

    assert result["immediatelyPaused"]["state"] == "paused"
    assert result["immediatelyPaused"]["flags"]["softPausingPlayback"] is True
    assert result["immediatelyPaused"]["audio"]["src"] == ""

    assert result["afterTeardownEvents"]["state"] == "paused"
    assert result["afterTeardownEvents"]["flags"]["softPausingPlayback"] is True

    assert result["afterGuardRelease"]["state"] == "paused"
    assert result["afterGuardRelease"]["flags"]["softPausingPlayback"] is False

    assert result["afterLateTeardownEvents"]["state"] == "paused"
    assert result["afterLateTeardownEvents"]["flags"]["softPausingPlayback"] is False

    assert result["state"] == "paused"
    assert result["status"] == "Paused intentionally."
    assert result["src"] == ""

    assert "audio-pause" in result["eventNames"]
    assert "audio-emptied" in result["eventNames"]
    assert "audio-error" in result["eventNames"]

    assert ["paused", "playback-paused"] in result["stateReasons"]
    assert ["error", "audio-error"] not in result["stateReasons"]


def test_web_player_controller_reconciles_lifecycle_state(tmp_path: Path) -> None:
    result = _run_es_module(
        tmp_path,
        "player.js",
        r"""
const { createPlayerController } = await import(process.argv[1]);

class FakeEventTarget {
  constructor() {
    this.listeners = new Map();
  }

  addEventListener(name, callback) {
    const entries = this.listeners.get(name) || [];
    entries.push(callback);
    this.listeners.set(name, entries);
  }

  removeEventListener(name, callback) {
    const entries = this.listeners.get(name) || [];
    this.listeners.set(
      name,
      entries.filter((entry) => entry !== callback),
    );
  }

  dispatch(name) {
    for (const callback of [...(this.listeners.get(name) || [])]) {
      callback({ type: name });
    }
  }
}

const audioNode = new FakeEventTarget();
Object.assign(audioNode, {
  paused: true,
  ended: false,
  readyState: 0,
  networkState: 0,
  currentSrc: "",
  src: "",
  crossOrigin: "",
  title: "",
  controls: false,
  preload: "",
  error: null,
  attributes: new Map(),
  getAttribute(name) {
    return this.attributes.get(name) || "";
  },
  setAttribute(name, value) {
    this.attributes.set(name, String(value));
  },
  removeAttribute(name) {
    this.attributes.delete(name);
    if (name === "src") {
      this.src = "";
      this.currentSrc = "";
    }
  },
  load() {
    this.currentSrc = this.src;
  },
  pause() {
    this.paused = true;
    queueMicrotask(() => this.dispatch("pause"));
  },
  async play() {
    this.paused = false;
    this.currentSrc = this.src;
    queueMicrotask(() => this.dispatch("playing"));
  },
});

const windowRef = new FakeEventTarget();
windowRef.setTimeout = setTimeout;
windowRef.clearTimeout = clearTimeout;

const documentRef = new FakeEventTarget();
documentRef.visibilityState = "visible";

const playerBar = { dataset: {} };
const titleNode = { textContent: "" };
const statusNode = { textContent: "" };
const events = [];
const mediaUpdates = [];
let historyCount = 0;

const controller = createPlayerController({
  audioNode,
  playerBar,
  titleNode,
  statusNode,
  toggleButton: {
    disabled: false,
    textContent: "",
    addEventListener() {},
  },
  stopButton: {
    disabled: false,
    addEventListener() {},
  },
  openLink: {
    hidden: true,
    href: "",
    removeAttribute(name) {
      if (name === "href") {
        this.href = "";
      }
    },
  },
  stationUrl: (station) => station.url,
  logPlayerEvent(eventName, details = {}) {
    events.push([eventName, details]);
  },
  mediaSessionController: {
    clearMediaSessionMetadata() {},
    debugSnapshot() {
      return null;
    },
    reapplyCurrentMetadata(reason) {
      mediaUpdates.push(["metadata", reason]);
    },
    setMediaSessionMetadata() {},
    updateMediaSessionState(state, reason) {
      mediaUpdates.push(["state", state, reason]);
    },
  },
  async recordHistory() {
    historyCount += 1;
  },
  resetRecordedHistory() {},
  windowRef,
  documentRef,
  networkRecoveryDelaysMs: [0],
});

controller.initialize();
await controller.playStation({
  name: "Flux FM",
  url: "https://radio.example/stream",
});

const playing = controller.debugSnapshot();

windowRef.dispatch("offline");
await Promise.resolve();
const offline = {
  snapshot: controller.debugSnapshot(),
  status: statusNode.textContent,
};

windowRef.dispatch("pagehide");
documentRef.visibilityState = "hidden";
documentRef.dispatch("visibilitychange");
const preservedError = controller.debugSnapshot();

windowRef.dispatch("online");
await new Promise((resolve) => setTimeout(resolve, 0));
const online = {
  snapshot: controller.debugSnapshot(),
  status: statusNode.textContent,
};

audioNode.paused = false;
windowRef.dispatch("pageshow");
const resumed = {
  snapshot: controller.debugSnapshot(),
  status: statusNode.textContent,
};

audioNode.paused = true;
documentRef.visibilityState = "visible";
documentRef.dispatch("visibilitychange");
const visiblePaused = {
  snapshot: controller.debugSnapshot(),
  status: statusNode.textContent,
};

console.log(JSON.stringify({
  playing,
  offline,
  preservedError,
  online,
  resumed,
  visiblePaused,
  eventNames: events.map(([name]) => name),
  mediaUpdates,
  historyCount,
}));
""",
    )

    assert result["playing"]["state"] == "playing"
    assert result["playing"]["playbackRunId"] == 1

    assert result["offline"]["snapshot"]["state"] == "error"
    assert result["offline"]["snapshot"]["playbackRunId"] == 2
    assert result["offline"]["snapshot"]["flags"]["startingPlayback"] is False
    assert result["offline"]["snapshot"]["audio"]["paused"] is True
    assert result["offline"]["status"] == (
        "Browser is offline. Playback will reconnect when network returns."
    )

    assert result["preservedError"]["state"] == "error"

    assert result["online"]["snapshot"]["state"] == "playing"
    assert result["online"]["snapshot"]["flags"]["networkInterruptedPlayback"] is False
    assert result["online"]["snapshot"]["flags"]["networkRecoveryActive"] is False
    assert result["online"]["status"] == "Playing in browser."
    assert result["historyCount"] == 1

    assert result["resumed"]["snapshot"]["state"] == "playing"
    assert result["resumed"]["status"] == "Playing in browser."

    assert result["visiblePaused"]["snapshot"]["state"] == "paused"
    assert result["visiblePaused"]["status"] == "Paused."

    for event_name in [
        "window-offline",
        "playback-invalidated",
        "window-pagehide",
        "document-visibilitychange",
        "window-online",
        "window-pageshow",
    ]:
        assert event_name in result["eventNames"]

    assert ["state", "error", "window-pagehide"] in result["mediaUpdates"]
    assert ["state", "error", "document-hidden"] in result["mediaUpdates"]
    assert ["state", "loading", "playback-start-loading"] in result["mediaUpdates"]
    assert ["state", "playing", "playback-started"] in result["mediaUpdates"]
    assert ["state", "playing", "window-pageshow"] in result["mediaUpdates"]
    assert ["state", "paused", "document-visible"] in result["mediaUpdates"]


def test_web_player_network_recovery_is_bounded_and_cancellable(tmp_path: Path) -> None:
    result = _run_es_module(
        tmp_path,
        "player.js",
        r"""
const { createPlayerController, NETWORK_RECOVERY_DELAYS_MS } = await import(process.argv[1]);

class FakeEventTarget {
  constructor() {
    this.listeners = new Map();
  }
  addEventListener(name, callback) {
    const entries = this.listeners.get(name) || [];
    entries.push(callback);
    this.listeners.set(name, entries);
  }
  removeEventListener(name, callback) {
    const entries = this.listeners.get(name) || [];
    this.listeners.set(name, entries.filter((entry) => entry !== callback));
  }
  dispatch(name) {
    for (const callback of [...(this.listeners.get(name) || [])]) {
      callback({ type: name });
    }
  }
}

function createHarness(playModes, recoveryDelays) {
  const audioNode = new FakeEventTarget();
  Object.assign(audioNode, {
    paused: true,
    ended: false,
    readyState: 0,
    networkState: 0,
    currentSrc: "",
    src: "",
    crossOrigin: "",
    title: "",
    controls: false,
    preload: "",
    error: null,
    attributes: new Map(),
    playCalls: 0,
    getAttribute(name) {
      return this.attributes.get(name) || "";
    },
    setAttribute(name, value) {
      this.attributes.set(name, String(value));
    },
    removeAttribute(name) {
      this.attributes.delete(name);
      if (name === "src") {
        this.src = "";
        this.currentSrc = "";
      }
    },
    load() {
      this.currentSrc = this.src;
    },
    pause() {
      this.paused = true;
      queueMicrotask(() => this.dispatch("pause"));
    },
    async play() {
      const mode = playModes[this.playCalls] || "success";
      this.playCalls += 1;
      this.paused = false;
      this.currentSrc = this.src;
      if (mode === "error") {
        queueMicrotask(() => this.dispatch("error"));
      } else {
        queueMicrotask(() => this.dispatch("playing"));
      }
    },
  });

  const windowRef = new FakeEventTarget();
  windowRef.setTimeout = setTimeout;
  windowRef.clearTimeout = clearTimeout;
  const documentRef = new FakeEventTarget();
  documentRef.visibilityState = "visible";
  const statusNode = { textContent: "" };
  const events = [];
  const history = [];

  const controller = createPlayerController({
    audioNode,
    playerBar: { dataset: {} },
    titleNode: { textContent: "" },
    statusNode,
    toggleButton: {
      disabled: false,
      textContent: "",
      addEventListener() {},
    },
    stopButton: {
      disabled: false,
      addEventListener() {},
    },
    openLink: {
      hidden: true,
      href: "",
      removeAttribute(name) {
        if (name === "href") this.href = "";
      },
    },
    stationUrl: (station) => station.url,
    logPlayerEvent(name, details = {}) {
      events.push([name, details]);
    },
    mediaSessionController: {
      clearMediaSessionMetadata() {},
      debugSnapshot() { return null; },
      reapplyCurrentMetadata() {},
      setMediaSessionMetadata() {},
      updateMediaSessionState() {},
    },
    async recordHistory(station) {
      history.push(station.name);
    },
    resetRecordedHistory() {},
    windowRef,
    documentRef,
    networkRecoveryDelaysMs: recoveryDelays,
  });
  controller.initialize();
  return { audioNode, controller, events, history, statusNode, windowRef };
}

async function flush(count = 6) {
  for (let index = 0; index < count; index += 1) {
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
}

const stationA = { name: "Station A", url: "https://radio.example/a" };
const stationB = { name: "Station B", url: "https://radio.example/b" };

const preview = createHarness(["success", "error", "success", "success", "success"], [0]);
await preview.controller.previewStation(stationA);
preview.controller.pauseCurrentStationPlayback();
await flush(1);
await preview.controller.togglePlayback();
preview.windowRef.dispatch("offline");
preview.windowRef.dispatch("online");
await flush();
if (preview.history.length !== 0) throw new Error("Preview polluted history");
await preview.controller.playStation(stationB);
if (JSON.stringify(preview.history) !== JSON.stringify([stationB.name])) throw new Error("Ordinary playback lost history");
preview.controller.stopPlayback();

const paused = createHarness(["success"], [0]);
await paused.controller.playStation(stationA);
paused.controller.pauseCurrentStationPlayback();
await flush(1);
paused.windowRef.dispatch("offline");
paused.windowRef.dispatch("online");
await flush();

const retried = createHarness(["success", "error", "success"], [0, 0]);
await retried.controller.playStation(stationA);
retried.windowRef.dispatch("offline");
retried.windowRef.dispatch("online");
retried.windowRef.dispatch("online");
await flush();

const stopped = createHarness(["success", "error", "success"], [0, 25]);
await stopped.controller.playStation(stationA);
stopped.windowRef.dispatch("offline");
stopped.windowRef.dispatch("online");
await flush(2);
stopped.controller.stopPlayback();
await new Promise((resolve) => setTimeout(resolve, 40));

const changed = createHarness(["success", "error", "success", "success"], [0, 25]);
await changed.controller.playStation(stationA);
changed.windowRef.dispatch("offline");
changed.windowRef.dispatch("online");
await flush(2);
await changed.controller.playStation(stationB);
await new Promise((resolve) => setTimeout(resolve, 40));

const manual = createHarness(["success", "error", "success"], [0, 25]);
await manual.controller.playStation(stationA);
manual.windowRef.dispatch("offline");
manual.windowRef.dispatch("online");
await flush(2);
await manual.controller.togglePlayback();
await new Promise((resolve) => setTimeout(resolve, 40));

const exhausted = createHarness(["success", "error", "error", "error"], [0, 0, 0]);
await exhausted.controller.playStation(stationA);
exhausted.windowRef.dispatch("offline");
exhausted.windowRef.dispatch("online");
await flush(10);

console.log(JSON.stringify({
  defaultDelays: NETWORK_RECOVERY_DELAYS_MS,
  paused: {
    snapshot: paused.controller.debugSnapshot(),
    playCalls: paused.audioNode.playCalls,
    recoveryAttempts: paused.events.filter(([name]) => name === "network-recovery-attempt").length,
  },
  retried: {
    snapshot: retried.controller.debugSnapshot(),
    playCalls: retried.audioNode.playCalls,
    history: retried.history,
    recoveryAttempts: retried.events.filter(([name]) => name === "network-recovery-attempt").length,
    recoverySuccesses: retried.events.filter(([name]) => name === "network-recovery-succeeded").length,
  },
  stopped: {
    snapshot: stopped.controller.debugSnapshot(),
    playCalls: stopped.audioNode.playCalls,
  },
  changed: {
    snapshot: changed.controller.debugSnapshot(),
    playCalls: changed.audioNode.playCalls,
    history: changed.history,
  },
  manual: {
    snapshot: manual.controller.debugSnapshot(),
    playCalls: manual.audioNode.playCalls,
    history: manual.history,
  },
  exhausted: {
    snapshot: exhausted.controller.debugSnapshot(),
    playCalls: exhausted.audioNode.playCalls,
    status: exhausted.statusNode.textContent,
    exhaustedEvents: exhausted.events.filter(([name]) => name === "network-recovery-exhausted").length,
  },
}));
""",
    )

    assert result["defaultDelays"] == [0, 2000, 5000, 10000, 20000, 30000]

    assert result["paused"]["snapshot"]["state"] == "paused"
    assert result["paused"]["playCalls"] == 1
    assert result["paused"]["recoveryAttempts"] == 0

    assert result["retried"]["snapshot"]["state"] == "playing"
    assert result["retried"]["snapshot"]["flags"]["networkRecoveryActive"] is False
    assert result["retried"]["playCalls"] == 3
    assert result["retried"]["history"] == ["Station A"]
    assert result["retried"]["recoveryAttempts"] == 2
    assert result["retried"]["recoverySuccesses"] == 1

    assert result["stopped"]["snapshot"]["state"] == "idle"
    assert result["stopped"]["snapshot"]["station"] is None
    assert result["stopped"]["playCalls"] == 2

    assert result["changed"]["snapshot"]["state"] == "playing"
    assert result["changed"]["snapshot"]["station"]["name"] == "Station B"
    assert result["changed"]["playCalls"] == 3
    assert result["changed"]["history"] == ["Station A", "Station B"]

    assert result["manual"]["snapshot"]["state"] == "playing"
    assert result["manual"]["playCalls"] == 3
    assert result["manual"]["history"] == ["Station A"]

    assert result["exhausted"]["snapshot"]["state"] == "error"
    assert result["exhausted"]["snapshot"]["flags"]["networkRecoveryActive"] is False
    assert result["exhausted"]["playCalls"] == 4
    assert result["exhausted"]["status"] == (
        "Could not reconnect to the stream. Try Retry, Stop, or Open externally."
    )
    assert result["exhausted"]["exhaustedEvents"] == 1


def test_web_media_session_handlers_delegate_player_intentions(tmp_path: Path) -> None:
    result = _run_es_module(
        tmp_path,
        "media-session.js",
        r"""
const handlers = new Map();
const calls = [];
const station = { name: "Flux FM", url: "https://radio.example/stream" };

globalThis.window = { location: { href: "https://fluxtuner.example/" } };
Object.defineProperty(globalThis, "navigator", {
  configurable: true,
  value: {
    mediaSession: {
      metadata: null,
      playbackState: "none",
      setActionHandler(name, callback) { handlers.set(name, callback); },
    },
  },
});
globalThis.MediaMetadata = class { constructor(payload) { Object.assign(this, payload); } };
window.MediaMetadata = globalThis.MediaMetadata;

const { createMediaSessionController } = await import(process.argv[1]);
const controller = createMediaSessionController({
  getCurrentStation: () => station,
  logPlayerEvent: (eventName, details = {}) => calls.push(["event", eventName, details]),
  pauseCurrentStationPlayback: (message) => calls.push(["pause", message ?? null]),
  startCurrentStationPlayback: (message) => calls.push(["start", message]),
  stopPlayback: () => calls.push(["stop"]),
});

controller.setupMediaSessionHandlers();
handlers.get("play")();
handlers.get("pause")();
handlers.get("stop")();

console.log(JSON.stringify({
  handlerNames: [...handlers.keys()],
  calls: calls.map((entry) => entry.slice(0, 2)),
  playbackState: navigator.mediaSession.playbackState,
  metadataTitle: navigator.mediaSession.metadata?.title || "",
}));
""",
    )

    assert result["handlerNames"] == ["play", "pause", "stop"]
    assert result["calls"] == [
        ["event", "media-session-play"],
        ["event", "media-session-metadata"],
        ["start", "Starting stream from system controls..."],
        ["event", "media-session-pause"],
        ["event", "media-session-metadata"],
        ["pause", None],
        ["event", "media-session-stop"],
        ["stop"],
    ]
    assert result["playbackState"] == "none"
    assert result["metadataTitle"] == "Flux FM"


def test_web_metadata_clipboard_and_overflow_helpers(tmp_path: Path) -> None:
    result = _run_es_module(
        tmp_path,
        "metadata.js",
        r"""
const { copyTextToClipboard, trackOverflowDistance } = await import(process.argv[1]);

const clipboardWrites = [];
await copyTextToClipboard("Massive Attack — Unfinished Sympathy", {
  navigatorRef: {
    clipboard: {
      async writeText(value) {
        clipboardWrites.push(value);
      },
    },
  },
  documentRef: {},
});

const fallback = {
  value: "",
  selected: false,
  removed: false,
  attributes: new Map(),
  style: {},
  setAttribute(name, value) {
    this.attributes.set(name, value);
  },
  select() {
    this.selected = true;
  },
  remove() {
    this.removed = true;
  },
};
const appended = [];
await copyTextToClipboard("Portishead — Roads", {
  navigatorRef: {},
  documentRef: {
    body: {
      append(node) {
        appended.push(node);
      },
    },
    createElement(name) {
      if (name !== "textarea") throw new Error("unexpected element");
      return fallback;
    },
    execCommand(command) {
      return command === "copy";
    },
  },
});

console.log(JSON.stringify({
  clipboardWrites,
  fallbackValue: fallback.value,
  fallbackSelected: fallback.selected,
  fallbackRemoved: fallback.removed,
  appendedCount: appended.length,
  overflow: trackOverflowDistance(420, 300),
  noOverflow: trackOverflowDistance(250, 300),
}));
""",
    )

    assert result == {
        "clipboardWrites": ["Massive Attack — Unfinished Sympathy"],
        "fallbackValue": "Portishead — Roads",
        "fallbackSelected": True,
        "fallbackRemoved": True,
        "appendedCount": 1,
        "overflow": 120,
        "noOverflow": 0,
    }


def test_web_metadata_restarts_overflow_marquee_across_track_changes(
    tmp_path: Path,
) -> None:
    result = _run_es_module(
        tmp_path,
        "metadata.js",
        r"""
const { createMetadataController } = await import(process.argv[1]);

const frames = new Map();
let nextFrameId = 1;

function requestAnimationFrame(callback) {
  const id = nextFrameId++;
  frames.set(id, callback);
  return id;
}

function cancelAnimationFrame(id) {
  frames.delete(id);
}

function flushNextFrame() {
  const entry = [...frames.entries()][0];
  if (!entry) return false;

  const [id, callback] = entry;
  frames.delete(id);
  callback();
  return true;
}

async function flushMicrotasks() {
  await Promise.resolve();
  await new Promise((resolve) => setImmediate(resolve));
}

const timers = new Map();
let nextTimerId = 1;

const windowRef = {
  addEventListener() {},
  requestAnimationFrame,
  cancelAnimationFrame,
  setTimeout(callback, delay) {
    const id = nextTimerId++;
    timers.set(id, { callback, delay });
    return id;
  },
  clearTimeout(id) {
    timers.delete(id);
  },
};

const documentRef = {
  visibilityState: "visible",
  addEventListener() {},
};

const styleValues = new Map();
const copyButton = {
  clientWidth: 200,
  disabled: false,
  dataset: {},
  attributes: new Map(),
  style: {
    setProperty(name, value) {
      styleValues.set(name, value);
    },
    removeProperty(name) {
      styleValues.delete(name);
    },
  },
  addEventListener() {},
  setAttribute(name, value) {
    this.attributes.set(name, value);
  },
};

const titleNode = {
  textContent: "",
  scrollWidth: 420,
};

const responses = [
  { status: "fresh", metadata: { title: "First overflowing track title" } },
  { status: "fresh", metadata: { title: "Second overflowing track title" } },
];

let requestIndex = 0;
async function apiFetch() {
  const payload = responses[requestIndex];
  requestIndex += 1;

  return {
    ok: true,
    async json() {
      return payload;
    },
  };
}

const controller = createMetadataController({
  apiFetch,
  titleNode,
  copyButton,
  stationNode: { textContent: "", hidden: false },
  statusNode: null,
  windowRef,
  documentRef,
  navigatorRef: {},
});

controller.setStation("https://example.com/live", "Flux FM");
controller.updatePlaybackState("playing", {
  url: "https://example.com/live",
  title: "Flux FM",
});

await flushMicrotasks();

/*
 * First track: drain however many animation frames are required to reach the
 * stable overflowing state. This lets the test remain valid after the fix,
 * where restart is intentionally split across two frames.
 */
while (flushNextFrame()) {
  // Drain initial overflow setup.
}

const firstTrackState = {
  title: titleNode.textContent,
  overflow: copyButton.dataset.overflow,
  distance: styleValues.get("--player-track-distance") || "",
};

/*
 * Trigger the next scheduled metadata poll.
 */
const pollTimerEntry = [...timers.entries()]
  .find(([, value]) => value.delay === 15000);

if (!pollTimerEntry) {
  throw new Error("metadata poll timer was not scheduled");
}

const [pollTimerId, pollTimer] = pollTimerEntry;
timers.delete(pollTimerId);
pollTimer.callback();

await flushMicrotasks();

const beforeRestartFrame = {
  title: titleNode.textContent,
  overflow: copyButton.dataset.overflow,
  queuedFrames: frames.size,
};

/*
 * The first restart frame must remove the active overflow selector and leave
 * it removed for one rendered frame. The following frame may re-enable it
 * after recalculating distance/duration.
 */
const firstRestartFrameRan = flushNextFrame();

const afterRestartResetFrame = {
  overflow: copyButton.dataset.overflow,
  queuedFrames: frames.size,
};

const secondRestartFrameRan = flushNextFrame();

const afterRestartEnableFrame = {
  overflow: copyButton.dataset.overflow,
  queuedFrames: frames.size,
  distance: styleValues.get("--player-track-distance") || "",
};

console.log(JSON.stringify({
  firstTrackState,
  beforeRestartFrame,
  firstRestartFrameRan,
  afterRestartResetFrame,
  secondRestartFrameRan,
  afterRestartEnableFrame,
  requestIndex,
}));
""",
    )

    assert result["firstTrackState"]["title"] == "First overflowing track title"
    assert result["firstTrackState"]["overflow"] == "true"
    assert result["firstTrackState"]["distance"] == "-220px"

    assert result["beforeRestartFrame"] == {
        "title": "Second overflowing track title",
        "overflow": "true",
        "queuedFrames": 1,
    }

    assert result["firstRestartFrameRan"] is True
    assert result["afterRestartResetFrame"] == {
        "overflow": "false",
        "queuedFrames": 1,
    }

    assert result["secondRestartFrameRan"] is True
    assert result["afterRestartEnableFrame"] == {
        "overflow": "true",
        "queuedFrames": 0,
        "distance": "-220px",
    }

    assert result["requestIndex"] == 2


def test_web_metadata_polling_follows_document_visibility(tmp_path: Path) -> None:
    result = _run_es_module(
        tmp_path,
        "metadata.js",
        r"""
const { createMetadataController } = await import(process.argv[1]);

class FakeDocument {
  constructor() {
    this.visibilityState = "visible";
    this.listeners = new Map();
  }
  addEventListener(name, callback) {
    this.listeners.set(name, callback);
  }
  setVisibility(state) {
    this.visibilityState = state;
    this.listeners.get("visibilitychange")?.();
  }
}

const documentRef = new FakeDocument();
const timers = new Map();
let nextTimerId = 1;
const windowRef = {
  addEventListener() {},
  requestAnimationFrame(callback) {
    callback();
    return 1;
  },
  cancelAnimationFrame() {},
  setTimeout(callback, delay) {
    const id = nextTimerId++;
    timers.set(id, { callback, delay });
    return id;
  },
  clearTimeout(id) {
    timers.delete(id);
  },
};

let resolveFirstRequest;
const requests = [];
const renderedTracks = [];
const apiFetch = (url) => {
  requests.push(url);
  if (requests.length === 1) {
    return new Promise((resolve) => {
      resolveFirstRequest = resolve;
    });
  }
  return Promise.resolve({
    ok: true,
    async json() {
      return { status: "fresh", metadata: { title: `Track ${requests.length}` } };
    },
  });
};

const controller = createMetadataController({
  apiFetch,
  titleNode: { textContent: "", scrollWidth: 0 },
  copyButton: null,
  stationNode: { textContent: "", hidden: false },
  statusNode: null,
  onMetadataChange(metadata) {
    if (metadata) renderedTracks.push(metadata.title);
  },
  windowRef,
  documentRef,
  navigatorRef: {},
});

controller.setStation("https://example.com/live", "Flux FM");
controller.updatePlaybackState("playing", {
  url: "https://example.com/live",
  title: "Flux FM",
});

documentRef.setVisibility("hidden");
const hiddenState = { requests: requests.length, timers: timers.size };

documentRef.setVisibility("visible");
documentRef.setVisibility("visible");
resolveFirstRequest({
  ok: true,
  async json() {
    return { status: "fresh", metadata: { title: "Stale track" } };
  },
});
await new Promise((resolve) => setImmediate(resolve));
const resumedState = {
  requests: requests.length,
  renderedTracks: [...renderedTracks],
  timers: timers.size,
  nextDelay: [...timers.values()][0]?.delay,
};

const scheduledPoll = [...timers.entries()][0];
timers.delete(scheduledPoll[0]);
scheduledPoll[1].callback();
await new Promise((resolve) => setImmediate(resolve));
const foregroundPollingState = { requests: requests.length, timers: timers.size };

controller.updatePlaybackState("paused", {
  url: "https://example.com/live",
  title: "Flux FM",
});
documentRef.setVisibility("hidden");
documentRef.setVisibility("visible");
await new Promise((resolve) => setImmediate(resolve));
const pausedState = { requests: requests.length, timers: timers.size };

controller.clear();
documentRef.setVisibility("hidden");
documentRef.setVisibility("visible");
await new Promise((resolve) => setImmediate(resolve));

console.log(JSON.stringify({
  hiddenState,
  resumedState,
  foregroundPollingState,
  pausedState,
  stoppedRequests: requests.length,
}));
""",
    )

    assert result == {
        "hiddenState": {"requests": 1, "timers": 0},
        "resumedState": {
            "requests": 2,
            "renderedTracks": ["Track 2"],
            "timers": 1,
            "nextDelay": 15000,
        },
        "foregroundPollingState": {"requests": 3, "timers": 1},
        "pausedState": {"requests": 3, "timers": 0},
        "stoppedRequests": 3,
    }


def test_metadata_controller_skips_identical_render_updates(tmp_path: Path) -> None:
    result = _run_es_module(
        tmp_path,
        "metadata.js",
        r"""
const { createMetadataController } = await import(process.argv[1]);

let writes = 0;
let notifications = 0;
let requests = 0;
let track = "Track A";

const timers = new Map();
let nextId = 0;

function mockNode() {
  let value = "";
  return {
    disabled: false,
    hidden: false,
    dataset: {},
    scrollWidth: 300,
    clientWidth: 100,
    set textContent(next) {
      writes++;
      value = next;
    },
    get textContent() { return value; },
    setAttribute() { writes++; },
    addEventListener() {},
    style: {
      setProperty() { writes++; },
      removeProperty() { writes++; },
    },
  };
}

const titleNode = mockNode();
const stationNode = mockNode();
const copyButton = mockNode();

const windowRef = {
  setTimeout(callback, delay) {
    const id = ++nextId;
    timers.set(id, { callback, delay });
    return id;
  },
  clearTimeout(id) { timers.delete(id); },
  requestAnimationFrame(callback) {
    return this.setTimeout(callback, 0);
  },
  cancelAnimationFrame(id) { timers.delete(id); },
  addEventListener() {},
};

const controller = createMetadataController({
  titleNode,
  stationNode,
  copyButton,
  windowRef,
  documentRef: {
    visibilityState: "visible",
    addEventListener() {},
  },
  navigatorRef: {},
  onMetadataChange() { notifications++; },
  apiFetch: async () => {
    requests++;
    return {
      ok: true,
      json: async () => ({
        status: "fresh",
        metadata: { artist: "Artist", title: track },
      }),
    };
  },
});

async function settle() {
  for (let i = 0; i < 20; i++) await Promise.resolve();
}

async function pollAgain() {
  const scheduled = [...timers.entries()].find(
    ([, item]) => item.delay === 15000
  );
  if (!scheduled) throw new Error("Missing metadata poll");
  timers.delete(scheduled[0]);
  scheduled[1].callback();
  await settle();
}

controller.setStation("https://example.org/a", "Station A");
controller.updatePlaybackState("playing");
await settle();

const first = { writes, notifications, requests };

await pollAgain();

const repeated = {
  requests: requests - first.requests,
  writes: writes - first.writes,
  notifications: notifications - first.notifications,
};

track = "Track B";
await pollAgain();

const changed = {
  title: titleNode.textContent,
  writes: writes - first.writes,
  notifications: notifications - first.notifications,
};

controller.setStation("https://example.org/b", "Station B");
track = "Track C";
controller.updatePlaybackState("playing");
await settle();

console.log(JSON.stringify({
  first,
  repeated,
  changed,
  station: stationNode.textContent,
  finalTitle: titleNode.textContent,
}));
""",
    )

    assert result["first"]["requests"] == 1
    assert result["repeated"] == {
        "requests": 1,
        "writes": 0,
        "notifications": 0,
    }
    assert result["changed"]["title"] == "Artist — Track B"
    assert result["changed"]["writes"] > 0
    assert result["changed"]["notifications"] > 0
    assert result["station"] == "Station B"
    assert result["finalTitle"] == "Artist — Track C"
