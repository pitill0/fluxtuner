/*
 * SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
 */

import { activityAge, knownApiErrorKey } from "./api.js";

export function createAuthController({
  presentation,
  apiFetch,
  authMessageNode,
  loginForm,
  onAuthReady = () => {},
  configureActivity = () => {},
  onLogout = () => {},
  beforeLogout = null,
  onSessionChanged = () => {},
  publicStatsController,
  renderAuthRequired,
  resetRadioBrowserView,
  setCsrfToken,
  showRecoveryCodes,
  setCurrentUser,
  stopPlayback,
  updateAuthUi,
}) {
  let generation = 0;
  let pendingMutations = 0;

  function presentMessage(node, message, key, params = {}) {
    if (!node) return;
    if (key && presentation) presentation.present(node, key, message, "textContent", params);
    else {
      presentation?.clear(node);
      node.textContent = message || "";
    }
  }

  async function loadAuthState() {
    const requestGeneration = ++generation;
    const stillCurrent = () => requestGeneration === generation;
    try {
      const response = await fetch("/api/auth/me", {
        headers: {
          Accept: "application/json",
        },
      });

      if (!response.ok) {
        try {
          await response.body?.cancel();
        } catch (_error) {
          // A consumed or closed body must not block anonymous initialization.
        }
        if (!stillCurrent()) return;
        setCurrentUser(null);
        setCsrfToken("");
        configureActivity(0);
        updateAuthUi();
        await onAuthReady();
        return;
      }

      const payload = await response.json();
      if (!stillCurrent()) return;
      setCurrentUser(payload.user || null);
      setCsrfToken(payload.csrf_token || "");
      configureActivity(payload.activity_interval_seconds, activityAge(response) ?? 0);
      resetRadioBrowserView();
      updateAuthUi();
      await onAuthReady();
    } catch (_error) {
      if (!stillCurrent()) return;
      setCurrentUser(null);
      setCsrfToken("");
      configureActivity(0);
      updateAuthUi();
      await onAuthReady();
    }
  }

  async function login(event) {
    event.preventDefault();

    if (!loginForm || !authMessageNode) return;
    const requestGeneration = ++generation;
    const stillCurrent = () => requestGeneration === generation;

    const formData = new FormData(loginForm);
    const username = String(formData.get("username") || "").trim();
    const password = String(formData.get("password") || "");

    presentMessage(authMessageNode, "Signing in...", "auth.signing");

    pendingMutations += 1;
    try {
      const response = await fetch("/api/auth/login", {
        method: "POST",
        headers: {
          Accept: "application/json",
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ username, password }),
      });

      if (!stillCurrent()) return;
      loginForm.reset();

      if (!response.ok) {
        if (response.status === 429) {
          throw new Error("Too many login attempts. Try again later.");
        }

        const payload = await response.json().catch(() => ({}));
        throw new Error(payload.detail || "Invalid username or password.");
      }

      const payload = await response.json();
      if (!stillCurrent()) return;
      setCurrentUser(payload.user || null);
      setCsrfToken(payload.csrf_token || "");
      configureActivity(payload.activity_interval_seconds, activityAge(response) ?? 0);
      onSessionChanged();
      if (Array.isArray(payload.recovery_codes) && payload.recovery_codes.length) {
        showRecoveryCodes(payload.recovery_codes);
      }
      resetRadioBrowserView();
      updateAuthUi();
      await onAuthReady();
    } catch (error) {
      if (!stillCurrent()) return;
      setCurrentUser(null);
      setCsrfToken("");
      configureActivity(0);
      updateAuthUi();
      authMessageNode.hidden = false;
      const message = error instanceof Error ? error.message : String(error);
      presentMessage(authMessageNode, message, knownApiErrorKey(message));
    } finally {
      pendingMutations -= 1;
    }
  }

  async function logout() {
    const requestGeneration = ++generation;
    pendingMutations += 1;
    try {
      if (beforeLogout) {
        // Bounded best effort while the original login can still authorize writes.
        let timer;
        try {
          await Promise.race([Promise.resolve(beforeLogout()), new Promise(resolve => { timer = setTimeout(resolve, 2000); })]);
        } catch { /* Logout must remain available when progress cannot be confirmed. */ }
        finally { clearTimeout(timer); }
        if (requestGeneration !== generation) return;
      }
      const response = await apiFetch("/api/auth/logout", {
        method: "POST",
        headers: {
          Accept: "application/json",
        },
      });
      if (requestGeneration === generation && response?.ok) onSessionChanged();
    } finally {
      pendingMutations -= 1;
      if (requestGeneration === generation) {
        stopPlayback();
        setCurrentUser(null);
        setCsrfToken("");
        configureActivity(0);
        publicStatsController.reset();
        resetRadioBrowserView();
        updateAuthUi();
        renderAuthRequired();
        onLogout();
      }
    }
  }

  return {
    loadAuthState,
    login,
    logout,
    getOperationGeneration: () => generation,
    isTransitionPending: () => pendingMutations > 0,
    invalidate: () => { generation += 1; },
  };
}
