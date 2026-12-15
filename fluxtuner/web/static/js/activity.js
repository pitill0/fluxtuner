/* SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC */

// One best-effort pulse after ten minutes without confirmed persisted activity.
// Background timer suspension is intentional: presence is an estimate.
export function allowsActivityPulse(root, audio) {
  return root?.visibilityState === "visible" || Boolean(audio && audio.paused === false &&
    !audio.ended && !audio.error && audio.readyState >= 2 && audio.currentSrc);
}
export function createActivityController({ apiFetch, getSessionGeneration, isAuthenticated,
  canSend = () => true, canObserve = () => typeof document === "undefined" || allowsActivityPulse(document),
  now = () => performance.now(), random = Math.random,
  schedule = setTimeout, cancel = clearTimeout,
  scheduleTimeout = setTimeout, cancelTimeout = clearTimeout }) {
  let interval = 0;
  let generation = null;
  let timer = null;
  let lastActivity = 0;
  let revision = 0;
  let pending = false;
  let inFlight = null;

  function stop() {
    revision += 1;
    if (timer !== null) cancel(timer);
    timer = null;
    interval = 0;
    generation = null;
    pending = false;
    inFlight?.abort();
    inFlight = null;
  }

  function current() {
    return interval > 0 && isAuthenticated() && generation === getSessionGeneration();
  }

  function arm(delay) {
    if (timer !== null) cancel(timer);
    timer = schedule(pulse, delay);
  }

  function noteActivity(age = 0) {
    if (!current() || !Number.isFinite(age) || age < 0) return;
    lastActivity = now() - age * 1000;
    arm(Math.max(0, interval - age * 1000) + Math.floor(random() * 30000));
  }

  async function pulse() {
    timer = null;
    if (!current()) { stop(); return; }
    const remaining = interval - (now() - lastActivity);
    if (remaining > 0) { arm(remaining); return; }
    if (pending || !canSend() || !canObserve()) { arm(interval); return; }
    const requestRevision = revision;
    // Schedule a retry even on a network failure. No tight retry loops.
    noteActivity();
    pending = true;
    const request = new AbortController();
    inFlight = request;
    const timeout = scheduleTimeout(() => request.abort(), 15000);
    try {
      const response = await apiFetch("/api/auth/heartbeat", {
        method: "POST", handleUnauthorized: false, signal: request.signal,
      });
      if (requestRevision === revision && current() && [401, 410].includes(response.status)) stop();
      try { await response.body?.cancel(); } catch { /* Optional body cleanup. */ }
    } catch { /* Presence must not disrupt playback. */ }
    finally {
      cancelTimeout(timeout);
      if (requestRevision === revision) { pending = false; inFlight = null; }
    }
  }

  function configure(seconds, age = 0) {
    stop();
    if (!isAuthenticated() || !Number.isFinite(seconds) || seconds < 600) return;
    interval = seconds * 1000;
    generation = getSessionGeneration();
    noteActivity(age);
  }

  return { configure, noteActivity, stop };
}
