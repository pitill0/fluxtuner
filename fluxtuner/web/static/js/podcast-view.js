/* SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC */

// A view owns only its current login and DOM. The API and player own network
// ordering and playback respectively; navigating away never stops audio.
export function createPodcastView({appState, searchPanel, root, presentation, createApi, playPodcast}) {
  let mounted = null;
  // Remember only selection and page within the current authenticated session.
  // Never retain feed receipts, search results or detached DOM across navigation.
  let remembered = null;
  let rememberedGeneration = null;
  // Browser metadata belongs to the current login, not to the RSS record.
  // Bound the cache; a new login or full page reload falls back to the feed.
  const observedDurations = new Map();
  let activeTransport = null;
  const validSeconds = value => Number.isFinite(value) && value >= 0 && value <= 30 * 86400;
  function syncSession() {
    const generation = appState.getSessionGeneration();
    if (rememberedGeneration !== generation || !appState.isAuthenticated()) {
      remembered = null; rememberedGeneration = generation;
      observedDurations.clear(); activeTransport = null;
    }
  }
  function updateTransport(state) {
    syncSession();
    if (!appState.isAuthenticated()) return;
    const previous = activeTransport?.id;
    const id = state?.episode?.id;
    activeTransport = Number.isSafeInteger(id) && id > 0 ? {
      id, position: validSeconds(state.position) ? state.position : null,
      duration: validSeconds(state.duration) && state.duration > 0 ? state.duration : null,
    } : null;
    if (activeTransport && activeTransport.duration !== null) {
      observedDurations.delete(id); observedDurations.set(id, activeTransport.duration);
      if (observedDurations.size > 128) observedDurations.delete(observedDurations.keys().next().value);
    }
    if (previous !== activeTransport?.id) mounted?.updateTiming(previous);
    mounted?.updateTiming(activeTransport?.id);
  }
  const visible = () => appState.isAuthenticated() && appState.getCurrentSection() === "explore" && appState.getCurrentView() === "podcasts";
  function dispose() { mounted = null; root?.replaceChildren(); }
  function sync() {
    if (!root || !searchPanel) return;
    const active = visible();
    const generation = appState.getSessionGeneration();
    syncSession();
    if (!active || mounted?.generation !== generation) dispose();
    root.hidden = !active;
    searchPanel.toggleAttribute("data-podcasts-active", active);
    if (active) searchPanel.setAttribute("aria-labelledby", "podcasts-title");
    else if (searchPanel.getAttribute("aria-labelledby") === "podcasts-title") searchPanel.setAttribute("aria-labelledby", "search-title");
    if (!active || mounted) return;
    const scope = {generation, api:createApi(), busy:false, selected:null, offset:0, next:null, rows:[], preview:null, confirming:false, providers:[], hits:[], discoveryStatus:null, playingId:null};
    mounted = scope;
    const current = () => mounted === scope && visible() && scope.api.isCurrent();
    const episodeNodes = new Map();
    let updatesDuringLoad = null;
    scope.updateTiming = id => { if (current()) episodeNodes.get(id)?.(); };
    function applyProgress(item, update) {
      item.position_seconds = update.position;
      if (update.completed) item.listened = true;
    }
    scope.updateProgress = update => {
      if (!current() || !Number.isSafeInteger(update?.episodeId) || update.episodeId <= 0 ||
          !Number.isFinite(update.position) || update.position < 0 || update.position > 30 * 86400 ||
          typeof update.completed !== "boolean") return;
      if (updatesDuringLoad) {
        const previous = updatesDuringLoad.get(update.episodeId);
        updatesDuringLoad.set(update.episodeId, {...update, completed: update.completed || previous?.completed === true});
      }
      if (!scope.selected) return;
      const item = scope.rows.find(row => row.id === update.episodeId);
      if (!item) return;
      applyProgress(item, update);
      episodeNodes.get(item.id)?.();
    };
    const doc = root.ownerDocument;
    const make = (tag, cls = "") => { const n = doc.createElement(tag); n.className = cls; return n; };
    const label = (n, key, fallback, params = {}) => {
      if (presentation) presentation.present(n, key, fallback, "textContent", params);
      else n.textContent = fallback;
      return n;
    };
    const title = label(make("h2"), "podcasts.title", "Podcasts"); title.id = "podcasts-title";
    const header = make("div", "podcast-heading"); header.append(title);
    const add = make("details", "podcast-add");
    add.append(label(make("summary"), "podcasts.add", "Add podcast"));
    const form = make("form", "local-library-controls podcast-rss-form");
    const field = make("label"); field.append(label(make("span"), "podcasts.rss", "HTTPS RSS URL"));
    const input = make("input"); input.type = "url"; input.required = true; input.maxLength = 4096; input.autocomplete = "off"; field.append(input);
    const submit = label(make("button"), "podcasts.preview", "Preview"); submit.type = "submit"; form.append(field, submit);
    const status = make("p", "podcast-status"); status.setAttribute("role", "status"); status.setAttribute("aria-live", "polite");
    const preview = make("section", "podcast-preview"); const toolbar = make("div", "podcast-toolbar"); const list = make("ul", "local-library-tracks podcast-list");
    const pager = make("div", "local-library-controls podcast-pager");
    const discovery = make("section", "podcast-preview"); discovery.hidden = true;
    const discoveryForm = make("form", "local-library-controls podcast-discovery-form");
    const queryLabel = make("label"); queryLabel.append(label(make("span"),"podcasts.search","Search podcasts"));
    const query = make("input"); query.type = "search"; query.required = true; query.minLength = 2; query.maxLength = 120; query.autocomplete = "off"; queryLabel.append(query);
    const countryLabel = make("label"); countryLabel.append(label(make("span"),"podcasts.country","Country code (2 letters)"));
    const country = make("input"); country.type = "text"; country.required = true; country.pattern = "[A-Za-z]{2}"; country.maxLength = 2; country.value = "US"; countryLabel.append(country);
    const providerLabel = make("label"); providerLabel.append(label(make("span"),"search.source","Source"));
    const provider = make("select"); providerLabel.append(provider);
    const search = label(make("button"),"nav.search","Search"); search.type = "submit";
    discoveryForm.append(queryLabel,countryLabel,providerLabel,search);
    const discoveryFeedback = make("p"); discoveryFeedback.setAttribute("role","status"); discoveryFeedback.setAttribute("aria-live","polite");
    const results = make("ul","local-library-tracks");
    discovery.append(discoveryForm,discoveryFeedback,results);
    function clearDiscovery() {
      scope.hits = []; scope.discoveryStatus = null; scope.preview = null;
    }
    function renderDiscovery() {
      discovery.hidden = scope.providers.length === 0;
      query.disabled = country.disabled = provider.disabled = search.disabled = scope.busy;
      presentation?.clear(discoveryFeedback); discoveryFeedback.textContent = "";
      results.replaceChildren();
      if (scope.discoveryStatus === "ok" && !scope.hits.length) label(discoveryFeedback,"podcasts.no_results","No podcasts found.");
      else if (scope.discoveryStatus === "rate_limited") label(discoveryFeedback,"podcasts.busy","Too many requests. Try again later.");
      else if (scope.discoveryStatus && scope.discoveryStatus !== "ok") label(discoveryFeedback,"search.unavailable","Search unavailable.");
      for (const hit of scope.hits) {
        const li = make("li","podcast-row"); text(li,"h3",hit.title); if (hit.author) text(li,"p",hit.author);
        button(li,"podcasts.preview","Preview",() => {
          if (!scope.hits.includes(hit)) return;
          scope.preview = null; input.value = hit.feed_url;
          void run(async () => { const result = await scope.api.preview(hit.feed_url); if (current()) scope.preview = result; });
        });
        results.append(li);
      }
    }
    async function loadProviders() {
      try {
        const ids = await scope.api.discoveryProviders();
        if (!current()) return;
        scope.providers = ids;
        for (const id of ids) {
          const option = make("option"); option.value = id; option.textContent = id === "apple" ? "Apple Podcasts" : id; provider.append(option);
        }
        if (ids.length) provider.value = ids[0];
        renderDiscovery();
      } catch { /* Optional catalog cannot prevent access to RSS subscriptions. */ }
    }
    discoveryForm.addEventListener("submit",e => {
      e.preventDefault();
      if (!current() || scope.busy || !scope.providers.includes(provider.value)) return;
      clearDiscovery();
      void run(async () => {
        const result = await scope.api.discover(provider.value,query.value.trim(),country.value.trim(),20);
        if (current()) { scope.hits = result.hits; scope.discoveryStatus = result.status; }
      });
    });
    for (const field of [query,country,provider]) field.addEventListener(field === provider ? "change" : "input",() => {
      if (current() && !scope.busy) { clearDiscovery(); render(); }
    });
    function button(parent, key, fallback, handler, disabled = false) {
      const b = label(make("button"), key, fallback); b.type = "button"; b.disabled = disabled || scope.busy;
      b.addEventListener("click", () => { if (current() && !scope.busy && !b.disabled) handler(); }); parent.append(b); return b;
    }
    function message(key, fallback) { if (current()) label(status, key, fallback); }
    async function run(operation, success = null) {
      if (!current() || scope.busy) return;
      scope.busy = true; render(); message("subscriptions.feedback.working", "Working…");
      try {
        await operation();
        if (current()) { if (success) message(...success); else { presentation?.clear(status); status.textContent = ""; } }
      } catch (error) {
        if (current()) {
          if (error?.code === "already_followed") message("podcasts.already_followed", "Already subscribed. Open the podcast from your subscriptions.");
          else if (error?.status === 429) message("podcasts.busy", "Too many requests. Try again later.");
          else message("subscriptions.feedback.error", "Operation failed.");
        }
      } finally { scope.busy = false; if (current()) render(); }
    }
    async function load(selected = scope.selected, offset = 0) {
      const updates = new Map();
      updatesDuringLoad = updates;
      try {
        const result = selected ? await scope.api.episodes(selected.id, 50, offset) : await scope.api.subscriptions(50, offset);
        if (!current()) return;
        const rows = selected ? result.episodes : result.subscriptions;
        if (!Array.isArray(rows) || !(result.next_offset === null || (Number.isSafeInteger(result.next_offset) && result.next_offset > offset))) throw new Error("Invalid podcast page");
        scope.selected = selected; scope.rows = rows.map(row => ({...row})); scope.offset = offset; scope.next = result.next_offset; scope.confirming = false;
        if (selected) for (const item of scope.rows) {
          const update = updates.get(item.id);
          if (update) applyProgress(item, update);
        }
        remembered = {selected, offset};
      } finally { if (updatesDuringLoad === updates) updatesDuringLoad = null; }
    }
    async function initialLoad() {
      const saved = remembered;
      try { await load(saved?.selected ?? null, saved?.offset ?? 0); }
      catch (error) {
        if (!current() || !saved?.selected || error?.status !== 404) throw error;
        await load(null);
      }
      if (current() && !scope.selected && !scope.rows.length) add.open = true;
    }
    function menu(parent) {
      const details = make("details", "podcast-actions-menu");
      details.append(label(make("summary"), "podcasts.actions", "Actions"));
      const content = make("div", "podcast-actions-content"); details.append(content); parent.append(details);
      return content;
    }
    function startEpisode(item, restart) {
      scope.playingId = item.id;
      void run(async () => {
        try {
          if (!await playPodcast(scope.api,item.id,restart)) throw new Error("Playback not accepted");
        } finally { scope.playingId = null; }
      });
    }
    function text(parent, tag, value) { const n = make(tag); n.textContent = String(value ?? ""); parent.append(n); return n; }
    function format(value) { if (!Number.isFinite(value) || value < 0) return "--:--"; const s = Math.floor(value); return `${Math.floor(s/60)}:${String(s%60).padStart(2,"0")}`; }
    function render() {
      if (!current()) return;
      submit.disabled = scope.busy; input.disabled = scope.busy; renderDiscovery();
      episodeNodes.clear();
      preview.replaceChildren(); toolbar.replaceChildren(); list.replaceChildren(); pager.replaceChildren();
      if (scope.preview) {
        text(preview, "h3", scope.preview.title);
        label(text(preview, "p", ""), "podcasts.episode_count", `${scope.preview.episode_count} episodes · ${scope.preview.unsupported_items} unsupported`, {count:scope.preview.episode_count, unsupported:scope.preview.unsupported_items});
        const sample = make("ul"); for (const ep of scope.preview.episodes ?? []) text(sample,"li",ep.title); preview.append(sample);
        button(preview, "podcasts.follow", "Follow", () => run(async () => { await scope.api.follow(scope.preview.receipt); if (!current()) return; scope.preview = null; input.value = ""; await load(null); add.open = false; }, ["subscriptions.feedback.added", "Subscription added."]));
        button(preview, "common.cancel", "Cancel", () => { scope.preview = null; render(); });
      }
      if (scope.selected) {
        const heading = make("div", "podcast-toolbar-heading");
        button(heading,"podcasts.back","Subscriptions",() => run(() => load(null)));
        text(heading,"h3",scope.selected.title); toolbar.append(heading);
        const actions = make("div", "podcast-row-actions"); toolbar.append(actions);
        button(actions,"subscriptions.action.check","Check updates",() => run(async () => { await scope.api.refresh(scope.selected.id); if (current()) await load(scope.selected); }, ["subscriptions.feedback.updated","Subscription updated."]));
        const secondary = menu(actions);
        button(secondary,"podcasts.reload","Reload episodes",() => run(() => load(scope.selected,scope.offset)));
        if (!scope.confirming) button(secondary,"podcasts.unfollow","Unfollow",() => { scope.confirming = true; render(); });
        else {
          const confirm = make("div", "podcast-confirm"); toolbar.append(confirm);
          label(text(confirm,"p",""),"podcasts.confirm_unfollow","Remove this podcast and its listening progress?");
          button(confirm,"podcasts.unfollow","Unfollow",() => run(async () => { await scope.api.unfollow(scope.selected.id,true); if (current()) await load(null); }, ["subscriptions.feedback.removed","Subscription removed."]));
          button(confirm,"common.cancel","Cancel",() => { scope.confirming = false; render(); });
        }
      } else {
        label(text(toolbar,"h3",""),"podcasts.back","Subscriptions");
        button(toolbar,"common.refresh","Refresh",() => run(() => load(null)));
      }
      if (!scope.rows.length && !scope.busy) label(text(list,"li",""),scope.selected ? "podcasts.no_episodes" : "podcasts.empty",scope.selected ? "No episodes." : "No podcasts followed yet.");
      for (const item of scope.rows) {
        const li = make("li","podcast-row");
        const copy = make("div", "podcast-row-copy"); text(copy,"h3",item.title);
        const actions = make("div","podcast-row-actions"); li.append(copy,actions);
        if (scope.selected) {
          li.setAttribute("data-podcast-episode", "");
          const meta = make("div", "podcast-meta"); copy.append(meta);
          const time = text(meta,"p","");
          const listened = label(text(meta,"p",""),"podcasts.listened","Listened");
          if (!item.present) label(text(meta,"p",""),"podcasts.unavailable","Episode unavailable.");
          const progress = make("progress", "podcast-progress"); copy.append(progress);
          const pending = scope.playingId === item.id;
          button(actions,pending?"podcasts.loading":"podcasts.play",pending?"Loading podcast…":"Play / resume",() => startEpisode(item,false),!item.present);
          const secondary = menu(actions);
          button(secondary,"podcasts.restart","Play from start",() => startEpisode(item,true),!item.present);
          const mark = button(secondary,item.listened?"podcasts.mark_unlistened":"podcasts.mark_listened",item.listened?"Mark unlistened":"Mark listened",() => run(async () => { await scope.api.listened(item.id,!item.listened); if (current()) await load(scope.selected,scope.offset); }));
          let lastListened = Boolean(item.listened);
          function updateRow() {
            const live = activeTransport?.id === item.id ? activeTransport : null;
            const duration = live?.duration ?? observedDurations.get(item.id) ?? item.duration_seconds;
            const position = live?.position ?? item.position_seconds;
            const timing = `${format(position)} / ${format(duration)}`;
            if (time.textContent !== timing) time.textContent = timing;
            listened.hidden = !item.listened;
            progress.hidden = !(validSeconds(duration) && duration > 0 && validSeconds(position));
            if (!progress.hidden) {
              progress.max = duration;
              progress.value = Math.min(position, duration);
              progress.setAttribute("aria-label", timing);
            }
            if (lastListened !== Boolean(item.listened)) {
              lastListened = Boolean(item.listened);
              label(mark,item.listened?"podcasts.mark_unlistened":"podcasts.mark_listened",item.listened?"Mark unlistened":"Mark listened");
            }
          }
          episodeNodes.set(item.id, updateRow); updateRow();
        } else {
          if (item.stale) label(text(copy,"p",""),"podcasts.stale","Refresh recommended.");
          button(actions,"podcasts.episodes","Episodes",() => run(() => load(item)));
        }
        list.append(li);
      }
      pager.hidden = scope.offset === 0 && scope.next === null;
      button(pager,"common.previous","Previous",() => run(() => load(scope.selected,Math.max(0,scope.offset-50))),scope.offset===0);
      button(pager,"common.next","Next",() => run(() => load(scope.selected,scope.next)),scope.next===null);
    }
    form.addEventListener("submit", e => { e.preventDefault(); if (!current() || scope.busy) return; scope.preview = null; const url = input.value.trim(); void run(async () => { const result = await scope.api.preview(url); if (current()) scope.preview = result; }); });
    input.addEventListener("input", () => { if (current() && scope.preview) { scope.preview = null; render(); } });
    add.append(form,discovery,preview);
    root.append(header,add,status,toolbar,list,pager); void run(initialLoad); void loadProviders();
  }
  function bind() {
    const unnav = appState.subscribeNavigationChange(sync); const unsession = appState.subscribeSessionChange(sync); sync();
    return () => { unnav(); unsession(); remembered = null; rememberedGeneration = null; observedDurations.clear(); activeTransport = null; dispose(); if(root) root.hidden = true; searchPanel?.removeAttribute("data-podcasts-active"); };
  }
  return {bind, updateTransport, updateProgress: update => mounted?.updateProgress(update)};
}
