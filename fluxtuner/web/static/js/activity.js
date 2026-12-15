/* SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC */

// One best-effort pulse after ten minutes without successful API traffic.
// Background timer suspension is intentional: presence is an estimate.
export function createActivityController({ apiFetch, getSessionGeneration, isAuthenticated,
  canSend = () => true, now = () => performance.now(), random = Math.random,
  schedule = setTimeout, cancel = clearTimeout }) {
  let interval = 0;
  let generation = null;
  let timer = null;
  let lastActivity = 0;
  let revision = 0;
  let pending = false;

  function stop() {
    revision += 1;
    if (timer !== null) cancel(timer);
    timer = null;
    interval = 0;
    generation = null;
    pending = false;
  }

  function current() {
    return interval > 0 && isAuthenticated() && generation === getSessionGeneration();
  }

  function arm(delay) {
    if (timer !== null) cancel(timer);
    timer = schedule(pulse, delay);
  }

  function noteActivity() {
    if (!current()) return;
    lastActivity = now();
    arm(interval + Math.floor(random() * 30000));
  }

  async function pulse() {
    timer = null;
    if (!current()) { stop(); return; }
    const remaining = interval - (now() - lastActivity);
    if (remaining > 0) { arm(remaining); return; }
    if (pending || !canSend()) { arm(interval); return; }
    const requestRevision = revision;
    // Schedule a retry even on a network failure. No tight retry loops.
    noteActivity();
    pending = true;
    try {
      const response = await apiFetch("/api/auth/heartbeat", {
        method: "POST", handleUnauthorized: false,
      });
      if (requestRevision === revision && current() && [401, 410].includes(response.status)) stop();
      try { await response.body?.cancel(); } catch { /* Optional body cleanup. */ }
    } catch { /* Presence must not disrupt playback. */ }
    finally { if (requestRevision === revision) pending = false; }
  }

  function configure(seconds) {
    stop();
    if (!isAuthenticated() || !Number.isFinite(seconds) || seconds < 600) return;
    interval = seconds * 1000;
    generation = getSessionGeneration();
    noteActivity();
  }

  return { configure, noteActivity, stop };
}
