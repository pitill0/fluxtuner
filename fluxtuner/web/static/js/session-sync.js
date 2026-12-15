/* SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC */

// Tabs share the HttpOnly session cookie, but not their in-memory UI state.
// A storage message is only an invalidation signal; the next document obtains
// its identity and CSRF token from the server, never from another tab.
import { activityAge } from "./api.js";

const SESSION_CHANGE_KEY = "fluxtuner.session-change";

export function createSessionSynchronizer({ browser, root, appState,
  canRevalidate = () => true, getOperationGeneration = () => 0,
  onActivity = () => {},
  invalidate, reload = () => browser.location.reload(),
  readSession = () => fetch("/api/auth/me", {
    headers: { Accept: "application/json" }, cache: "no-store",
  }),
}) {
  let enabled = false;
  let reloading = false;
  let checking = false;

  function publish() {
    try {
      browser.localStorage.setItem(SESSION_CHANGE_KEY, `${Date.now()}:${Math.random()}`);
    } catch { /* Optional storage; visibility revalidation remains available. */ }
  }

  function reloadSession() {
    if (reloading) return;
    reloading = true;
    try { invalidate(); } finally { reload(); }
  }

  async function revalidate() {
    if (!enabled || reloading || checking || !canRevalidate()) return;
    const session = appState.getSessionGeneration();
    const operation = getOperationGeneration();
    const stillCurrent = () => !reloading && canRevalidate() &&
      session === appState.getSessionGeneration() && operation === getOperationGeneration();
    checking = true;
    try {
      const response = await readSession();
      if (!response.ok) {
        try { await response.body?.cancel(); } catch { /* Body may already be closed. */ }
        if (response.status === 401 && stillCurrent() && appState.isAuthenticated()) reloadSession();
        return;
      }
      const payload = await response.json();
      if (!stillCurrent() || !payload.user || !payload.csrf_token) return;
      const user = appState.getCurrentUser();
      if (!user || user.id !== payload.user.id ||
          Boolean(user.is_admin) !== Boolean(payload.user.is_admin) ||
          appState.getCsrfToken() !== payload.csrf_token) { reloadSession(); return; }
      const age = activityAge(response);
      if (age !== null) onActivity(age);
    } catch { /* A network failure is not evidence that the session changed. */ }
    finally { checking = false; }
  }

  function bind() {
    browser.addEventListener("storage", (event) => {
      if (event.key === SESSION_CHANGE_KEY && event.newValue !== null) reloadSession();
    });
    root.addEventListener("visibilitychange", () => {
      if (root.visibilityState === "visible") void revalidate();
    });
    browser.addEventListener("focus", () => {
      if (root.visibilityState === "visible") void revalidate();
    });
    browser.addEventListener("pageshow", (event) => {
      if (event.persisted) void revalidate();
    });
  }

  return { bind, publish, revalidate, reloadSession, enableRevalidation: () => { enabled = true; } };
}
