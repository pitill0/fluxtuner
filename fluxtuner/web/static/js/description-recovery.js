/* SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC */

// A private review, not a bulk import from the shared station table. Values
// from history are suggestions, and nothing is saved before explicit submit.
// Match Python str.strip for non-control Unicode whitespace (not BOM).
const trimName = value => value.replace(/^[ \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+|[ \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+$/gu, "");
export function validRecoveryName(value) {
  const name = trimName(value);
  const folded = name.toLowerCase().replaceAll("ſ", "s");
  return !/[\u0000-\u001f\u007f-\u009f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/u.test(value) &&
    name.length > 0 && [...name].length <= 200 && !["unknown", "unknown station", "unnamed station", "untitled station", "n/a"].includes(folded) && !/^https?:/u.test(folded);
}

export function mountDescriptionRecovery({ resultsNode, apiFetch, presentation, isCurrent, reload,
  state = { drafts: new Map(), profileId: null, summary: null, cursors: [0] },
  play, confirmDiscard = () => globalThis.confirm(presentation?.translate("library.recovery.discard", "Discard all unsaved names?") || "Discard all unsaved names?"),
  checkPending = false }) {
  state.excluded ??= new Set();
  const doc = resultsNode?.ownerDocument;
  if (!doc || !resultsNode.prepend) return;
  const panel = doc.createElement("section");
  panel.className = "station-card description-recovery";
  panel.setAttribute("data-description-recovery", "");
  const live = () => isCurrent() && resultsNode.contains(panel);
  function text(node, key, fallback, params = {}) {
    if (presentation) presentation.present(node, key, fallback, "textContent", params);
    else node.textContent = fallback;
  }
  function element(tag, key, fallback, params) {
    const node = doc.createElement(tag);
    if (key) text(node, key, fallback, params);
    return node;
  }
  function button(key, fallback, handler, type = "button") {
    const node = element("button", key, fallback);
    node.type = type;
    if (handler) node.addEventListener("click", handler);
    return node;
  }
  const status = doc.createElement("p");
  status.setAttribute("role", "status");
  const content = doc.createElement("div");
  const open = button("library.recovery.open", "Review missing station names", () => load(cursors.at(-1) || 0, cursors));
  open.setAttribute("data-open-description-recovery", "");
  const outcome = doc.createElement("div");
  const summaryStatus = doc.createElement("p");
  summaryStatus.setAttribute("role", "status");
  summaryStatus.setAttribute("data-recovery-summary", "");
  summaryStatus.hidden = true;
  panel.setAttribute("tabindex", "-1");
  panel.append(open, status, summaryStatus, outcome, content);
  resultsNode.prepend(panel);
  let busy = false;
  let cursors = state.cursors;
  let inputs = [];
  let profileId = null;
  const draftKey = entry => JSON.stringify([entry.station_id, entry.station_key]);
  function capture() {
    for (const {entry, input} of inputs) {
      if (input.value) state.drafts.set(draftKey(entry), {entry, value: input.value, after: cursors.at(-1)});
      else state.drafts.delete(draftKey(entry));
    }
  }
  function showSummary() {
    if (!state.summary) return;
    const {names, favorites, playlists, skipped} = state.summary;
    summaryStatus.hidden = false;
    text(summaryStatus, "library.recovery.saved", `Names recovered: ${names} · Favorites: ${favorites} · Playlist entries: ${playlists} · Unchanged relations: ${skipped}`, state.summary);
    outcome.replaceChildren();
    const details = doc.createElement("ul");
    for (const row of state.summary.rows || []) {
      const params = {...row};
      details.append(element("li", "library.recovery.row_result", `${row.station}: saved ${row.favorites} favorites / ${row.playlists} playlist entries; already valid ${row.validFavorites} / ${row.validPlaylists}; not recoverable ${row.badFavorites} / ${row.badPlaylists}`, params));
    }
    const dismiss = button("common.close", "Close", () => {
      if (!live()) return;
      state.summary = null;
      outcome.replaceChildren();
      presentation?.clear(summaryStatus);
      summaryStatus.textContent = ""; summaryStatus.hidden = true;
      if (!open.hidden && !open.disabled) open.focus();
      else panel.focus();
    });
    dismiss.setAttribute("data-dismiss-recovery-summary", "");
    outcome.append(details, dismiss);
  }
  showSummary();

  function feedback(key, fallback, params) {
    text(status, key, fallback, params);
  }
  function error() {
    feedback("library.recovery.error", "Could not complete the review. Please retry.");
  }
  function setBusy(value) {
    busy = value;
    open.disabled = value;
    for (const control of content.querySelectorAll("button, input")) control.disabled = value;
  }
  function streamLabel(key) {
    // Do not display embedded credentials, query tokens or fragments.
    try {
      const url = new URL(key);
      return `${url.protocol}//${url.host}${url.pathname}`;
    } catch (_error) {
      return "";
    }
  }
  const labels = {
    owner: ["library.recovery.owner", "Name already in your library"],
    public_catalog: ["library.recovery.public_catalog", "Verified public catalog"],
    own_catalog: ["library.recovery.own_catalog", "Your subscribed catalog"],
    history: ["station.history_name_warning", "Unverified name from your playback history. It may be incorrect or misleading. Review before saving."],
  };
  function render(payload) {
    if (state.profileId !== null && state.profileId !== payload.profile_id) {
      state.drafts.clear(); state.excluded.clear();
      state.summary = null;
      presentation?.clear(summaryStatus); summaryStatus.textContent = ""; summaryStatus.hidden = true; outcome.replaceChildren();
    }
    profileId = state.profileId = payload.profile_id;
    const entries = [...(payload.entries || [])];
    // Keep an explicitly removable draft even when its relation vanished.
    const keys = new Set(entries.map(draftKey));
    for (const [key, draft] of state.drafts) {
      if (draft.after === cursors.at(-1) && !keys.has(key)) entries.push({...draft.entry, stale: true});
    }
    inputs = [];
    content.replaceChildren();
    if (!entries.length) {
      feedback("library.recovery.empty", "No missing names on this page.");
      if (cursors.length > 1) content.append(button("common.previous", "Previous", previous));
      else if (!state.drafts.size) open.hidden = true;
      return;
    }
    const instructions = element("p", "library.recovery.help", "Review the suggestions or enter names you know. Blank names are skipped. Nothing is published automatically.");
    const form = doc.createElement("form");
    form.setAttribute("data-description-recovery-form", "");
    const actions = doc.createElement("div");
    actions.className = "station-actions";
    const fill = button("library.recovery.fill", "Fill suggested names", () => {
      if (!live() || busy) return;
      for (const item of inputs) {
        if (!state.excluded.has(draftKey(item.entry)) && !item.input.value.trim() && validRecoveryName(item.suggestion) && ["owner", "public_catalog", "own_catalog"].includes(item.entry.suggestion_source) && !item.entry.stale) item.input.value = item.suggestion;
      }
      capture();
      feedback("library.recovery.help", "Review the suggestions or enter names you know. Blank names are skipped. Nothing is published automatically.");
    });
    fill.setAttribute("data-fill-description-suggestions", "");
    const save = button("library.recovery.save", "Save reviewed names", null, "submit");
    save.setAttribute("data-save-description-recovery", "");
    actions.append(fill);
    // Explicit, page-scoped staging only. History is still unverified, and
    // saving remains a separate owner action; never overwrite existing drafts.
    if (entries.some(entry => !entry.stale && entry.suggestion_source === "history" && validRecoveryName(entry.suggested_name || ""))) {
      const fillHistory = button("library.recovery.fill_history", "Fill unverified history names", () => {
        if (!live() || busy) return;
        for (const item of inputs) {
          if (!state.excluded.has(draftKey(item.entry)) && !item.input.value.trim() && item.entry.suggestion_source === "history" && !item.entry.stale && validRecoveryName(item.suggestion)) item.input.value = item.suggestion;
        }
        capture();
        feedback("station.history_name_warning", "Unverified name from your playback history. It may be incorrect or misleading. Review before saving.");
      });
      fillHistory.setAttribute("data-fill-history-suggestions", "");
      actions.append(fillHistory);
    }
    actions.append(save);
    if (cursors.length > 1) actions.append(button("common.previous", "Previous", previous));
    if (payload.next_after !== null && payload.next_after !== undefined) {
      actions.append(button("common.next", "Next", () => {
        if (!canChangePage()) return;
        void load(payload.next_after, [...cursors, payload.next_after]);
      }));
    }
    actions.append(button("common.cancel", "Cancel", () => {
      if (!live() || busy) return;
      capture();
      if (state.drafts.size && !confirmDiscard()) return;
      state.drafts.clear(); state.excluded.clear();
      content.replaceChildren();
      inputs = [];
      cursors = state.cursors = [0];
      presentation?.clear(status);
      status.textContent = "";
      open.focus();
    }));
    form.append(actions);
    for (const entry of entries) {
      const row = doc.createElement("div");
      row.className = "description-recovery-entry";
      const label = doc.createElement("label");
      label.textContent = streamLabel(entry.station_key) || `#${entry.station_id}`;
      const input = doc.createElement("input");
      input.type = "text";
      // Validate Unicode code points, not UTF-16 code units.
      input.autocomplete = "off";
      input.setAttribute("data-recovery-name", String(entry.station_id));
      input.value = state.drafts.get(draftKey(entry))?.value || "";
      const id = `recovery-${entry.station_id}-${inputs.length}`;
      input.setAttribute("id", id);
      const issue = doc.createElement("p");
      issue.setAttribute("id", `${id}-error`);
      const describedBy = [`${id}-links`, `${id}-error`];
      function markError(code) {
        input.setAttribute("aria-invalid", code ? "true" : "false");
        if (code === "unavailable") text(issue, "library.recovery.unavailable", "This station is no longer available. Exclude it and retry.");
        else if (code) text(issue, "library.recovery.invalid", "Enter a valid name (1–200 characters, no controls or placeholder).");
        else { presentation?.clear(issue); issue.textContent = ""; }
      }
      input.addEventListener("input", () => {
        state.excluded.delete(draftKey(entry));
        capture();
        markError(entry.stale ? "unavailable" : (input.value && !validRecoveryName(input.value) ? "invalid" : null));
      });
      input.addEventListener("paste", event => {
        const pasted = event.clipboardData?.getData("text");
        if (pasted && /[\u0000-\u001f\u007f-\u009f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/u.test(pasted)) {
          event.preventDefault(); markError("invalid");
        }
      });
      label.append(input);
      row.append(label);
      const membership = doc.createElement("p");
      text(membership, "library.recovery.links", `Favorites: ${entry.favorite ? 1 : 0} · Playlist entries: ${entry.playlist_entries}`, { favorites: entry.favorite ? 1 : 0, playlists: entry.playlist_entries });
      membership.setAttribute("id", `${id}-links`);
      row.append(membership);
      const suggestion = typeof entry.suggested_name === "string" && validRecoveryName(entry.suggested_name) && Object.hasOwn(labels, entry.suggestion_source) ? entry.suggested_name : "";
      if (suggestion) {
        const hint = doc.createElement("p");
        hint.className = "description-recovery-hint";
        const name = doc.createElement("strong");
        name.textContent = suggestion;
        const provenance = element("span", ...labels[entry.suggestion_source]);
        const use = button("station.use_history_name", "Use suggested name", () => {
          if (live() && !busy && !entry.stale) { state.excluded.delete(draftKey(entry)); input.value = suggestion; capture(); markError(null); }
        });
        hint.setAttribute("id", `${id}-hint`);
        describedBy.push(`${id}-hint`);
        const rowLabel = label.textContent || `#${entry.station_id}`;
        if (presentation) presentation.present(use, "library.recovery.use_for", `Use suggested name for ${rowLabel}`, "aria-label", {station: rowLabel});
        else use.setAttribute("aria-label", `Use suggested name for ${rowLabel}`);
        hint.append(name, doc.createTextNode(" — "), provenance);
        row.append(hint, use);
      }
      input.setAttribute("aria-describedby", describedBy.join(" "));
      const exclude = button("library.recovery.exclude", "Exclude row", () => {
        if (!live() || busy) return;
        state.excluded.add(draftKey(entry));
        input.value = "";
        capture();
        markError(null);
      });
      exclude.setAttribute("data-exclude-recovery", "");
      exclude.setAttribute("aria-label", `${presentation?.translate("library.recovery.exclude", "Exclude row") || "Exclude row"}: ${label.textContent}`);
      row.append(issue, exclude);
      if (play && !entry.stale) {
        let url;
        try { url = new URL(entry.station_key); } catch (_error) { url = null; }
        // Never put credentials or tokens into the player's external link.
        if (url && ["http:", "https:"].includes(url.protocol) && !url.username && !url.password && !url.search && !url.hash) {
          const listen = button("station.play", "Play", () => {
            if (live() && !busy) { capture(); play({name: streamLabel(entry.station_key), url: entry.station_key}); }
          });
          listen.setAttribute("data-listen-recovery", "");
          if (presentation) presentation.present(listen, "library.recovery.play_for", `Play ${label.textContent}`, "aria-label", {station: label.textContent});
          else listen.setAttribute("aria-label", `Play ${label.textContent}`);
          row.append(listen);
        }
      }
      if (entry.stale) markError("unavailable");
      inputs.push({ entry, input, suggestion, markError });
      form.append(row);
    }
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (!live() || busy) return;
      capture();
      const selected = inputs.filter(({input}) => input.value);
      const invalid = selected.filter(({entry, input, markError}) => {
        const code = entry.stale ? "unavailable" : (!validRecoveryName(input.value) ? "invalid" : null);
        markError(code);
        return code !== null;
      });
      if (invalid.length) {
        feedback("library.recovery.error", "Could not complete the review. Please retry.");
        invalid[0].input.focus();
        return;
      }
      const entries = selected.map(({entry, input}) => ({station_id: entry.station_id, station_key: entry.station_key, name: trimName(input.value)}));
      if (!entries.length) {
        feedback("library.recovery.no_selection", "Enter or select at least one name.");
        return;
      }
      setBusy(true);
      try {
        const response = await apiFetch("/api/library/description-recovery", {
          method: "PUT",
          headers: { Accept: "application/json", "Content-Type": "application/json" },
          body: JSON.stringify({ profile_id: profileId, entries }),
        });
        if (!live()) return;
        const result = await response.json();
        if (!live()) return;
        if (!response.ok) {
          const item = selected[result.detail?.index];
          if (item && ["invalid", "unavailable"].includes(result.detail.code)) {
            item.markError(result.detail.code);
            setBusy(false);
            item.input.focus();
          }
          error();
          return;
        }
        for (const {entry} of selected) { state.drafts.delete(draftKey(entry)); state.excluded.delete(draftKey(entry)); }
        inputs = [];
        const results = result.results || [];
        const count = counts => (counts?.favorites || 0) + (counts?.playlist_entries || 0);
        state.summary = {names: results.filter(r => count(r.applied)).length,
          favorites: result.favorites_restored, playlists: result.playlist_entries_restored,
          skipped: results.reduce((n, r) => n + count(r.skipped_now_valid) + count(r.skipped_unrecoverable), 0),
          rows: results.map(r => ({station: streamLabel(entries[r.index]?.station_key) || `#${r.station_id}`,
            favorites: r.applied.favorites, playlists: r.applied.playlist_entries,
            validFavorites: r.skipped_now_valid.favorites, validPlaylists: r.skipped_now_valid.playlist_entries,
            badFavorites: r.skipped_unrecoverable.favorites, badPlaylists: r.skipped_unrecoverable.playlist_entries}))};
        if (!state.drafts.size) { state.cursors = [0]; state.excluded.clear(); }
        showSummary();
        if (live()) await reload();
      } catch (_error) {
        if (live()) error();
      } finally {
        if (live()) setBusy(false);
      }
    });
    const bottomActions = doc.createElement("div");
    bottomActions.className = "station-actions";
    bottomActions.append(button("library.recovery.save", "Save reviewed names", null, "submit"));
    form.append(bottomActions);
    content.append(instructions, form);
    presentation?.clear(status);
    status.textContent = "";
    form.querySelector("input")?.focus();
  }
  function canChangePage() {
    if (!live() || busy) return false;
    capture();
    return true;
  }
  function previous() {
    if (!canChangePage()) return;
    const previousCursors = cursors.slice(0, -1);
    void load(previousCursors.at(-1) || 0, previousCursors);
  }
  async function load(after, nextCursors = [0]) {
    if (!canChangePage()) return;
    setBusy(true);
    feedback("library.recovery.loading", "Loading missing descriptions…");
    try {
      const response = await apiFetch(`/api/library/description-recovery?after=${encodeURIComponent(after)}`, {
        headers: { Accept: "application/json" },
      });
      if (!live()) return;
      if (!response.ok) throw new Error("Review failed");
      const payload = await response.json();
      if (live()) {
        cursors = state.cursors = nextCursors;
        render(payload);
      }
    } catch (_error) {
      if (live()) error();
    } finally {
      if (live()) setBusy(false);
    }
  }
  if (checkPending) {
    open.hidden = true;
    void (async () => {
      try {
        const response = await apiFetch("/api/library/description-recovery?after=0", {headers: {Accept: "application/json"}});
        if (!live()) return;
        if (!response.ok) { open.hidden = false; error(); return; }
        const payload = await response.json();
        if (!live()) return;
        if (state.profileId !== null && state.profileId !== payload.profile_id) {
          state.drafts.clear(); state.excluded.clear(); state.summary = null; state.cursors = cursors = [0];
          presentation?.clear(status); status.textContent = "";
          presentation?.clear(summaryStatus); summaryStatus.textContent = ""; summaryStatus.hidden = true; outcome.replaceChildren();
        }
        open.hidden = !payload.entries?.length && !state.drafts.size;
      } catch (_error) { if (live()) { open.hidden = false; error(); } }
    })();
  }
}
