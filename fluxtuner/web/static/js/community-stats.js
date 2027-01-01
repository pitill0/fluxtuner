/* SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC */

export function createCommunityStatsController({form, apiFetch, appState, presentation}) {
  let revision = 0;
  let saving = false;
  const input = form?.querySelector("input[name=enabled]");
  const save = form?.querySelector("button[type=submit]");
  const message = form?.querySelector("[data-community-stats-message]");
  const endpoint = "/api/auth/community-stats";
  const present = (key, fallback) => {
    if (!message) return;
    if (presentation && key) presentation.present(message, key, fallback);
    else { presentation?.clear(message); message.textContent = fallback; }
  };
  const disable = () => { if (input) input.disabled = true; if (save) save.disabled = true; };
  const context = () => {
    const generation = appState.getSessionGeneration();
    const request = ++revision;
    return () => request === revision && appState.isAuthenticated() &&
      generation === appState.getSessionGeneration();
  };
  async function load() {
    if (!input || !save || saving) return;
    const current = context();
    disable();
    input.checked = false;
    present("account.community_loading", "Loading preference…");
    try {
      const response = await apiFetch(endpoint, {cache: "no-store"});
      if (!response.ok) throw Error("load");
      const payload = await response.json();
      if (typeof payload.enabled !== "boolean") throw Error("invalid");
      if (!current()) return;
      input.checked = payload.enabled;
      input.disabled = false;
      save.disabled = false;
      present(null, "");
    } catch { if (current()) present("account.community_error", "Could not load or save preference. Reopen Account to retry."); }
  }
  form?.addEventListener("submit", async event => {
    event.preventDefault();
    if (!input || !save || input.disabled || saving || !appState.isAuthenticated()) return;
    const current = context();
    const enabled = input.checked;
    saving = true;
    disable();
    try {
      const response = await apiFetch(endpoint, {method: "PUT", headers: {"Content-Type":"application/json"}, body: JSON.stringify({enabled})});
      if (!response.ok) throw Error("save");
      const payload = await response.json();
      if (payload.enabled !== enabled) throw Error("invalid");
      if (!current()) return;
      input.checked = enabled;
      input.disabled = false;
      save.disabled = false;
      present("account.community_saved", "Preference saved.");
    } catch { if (current()) present("account.community_error", "Could not load or save preference. Reopen Account to retry."); }
    finally { saving = false; if (!current() && appState.isAuthenticated()) void load(); }
  });
  return {load};
}
