/* SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC */

// Browser URLs describe supported views, not dialogs, requests or playback.
// Unknown query parameters (e.g. player-debug) are preserved.
const ROUTES = new Set([
  "dashboard", "explore", "favorites", "playlists",
  "history", "account", "admin", "playlist",
  "stations", "catalogs", "catalog", "local-music", "podcasts",
]);

export function readNavigationUrl(href) {
  const url = new URL(href);
  const view = url.searchParams.get("view") || "dashboard";
  if (!ROUTES.has(view)) return { view: "dashboard", invalid: true };
  if (view === "catalog") {
    const id = url.searchParams.get("catalog") || "";
    if (!/^[1-9][0-9]*$/.test(id) ||
        !Number.isSafeInteger(Number(id))) {
      return { view: "catalogs", invalid: true };
    }
    return {
      view,
      name: id,
      invalid: url.searchParams.has("playlist"),
    };
  }
  if (url.searchParams.has("catalog")) {
    return { view: "catalogs", invalid: true };
  }
  if (view === "playlist") {
    const name = url.searchParams.get("playlist") || "";
    if (!name || name.length > 200) {
      return { view: "playlists", invalid: true };
    }
    return { view, name, invalid: false };
  }
  return { view, invalid: url.searchParams.has("playlist") };
}

export function navigationUrl(href, view, name = "") {
  const url = new URL(href);
  url.searchParams.delete("view");
  url.searchParams.delete("playlist");
  url.searchParams.delete("catalog");
  if (view && view !== "dashboard") {
    url.searchParams.set("view", view);
    if (view === "playlist") url.searchParams.set("playlist", name);
    if (view === "catalog") url.searchParams.set("catalog", String(name));
  }
  return `${url.pathname}${url.search}${url.hash}`;
}

function activeRoute(appState) {
  if (appState.getCurrentSection() !== "explore") {
    return { view: appState.getCurrentSection() };
  }
  const view = appState.getCurrentView();
  if (view === "catalog") {
    return {
      view,
      name: String(appState.getCurrentCatalogId()),
    };
  }
  if (view === "playlist") {
    return { view, name: appState.getCurrentPlaylistName() };
  }
  return { view: view === "search" ? "explore" : view };
}

export function createBrowserNavigationController({ appState, browser, navigation, onMissingEntity }) {
  let ready = false;
  let replaying = false;
  let queued = false;
  let sessionGeneration = null;
  let sequence = 0;
  let unbind = null;
  const locationHref = () => browser.location.href;

  function replace(route) {
    browser.history.replaceState(null, "", navigationUrl(
      locationHref(), route.view, route.name,
    ));
  }

  function record() {
    if (!ready || replaying || queued || appState.getSessionGeneration() !== sessionGeneration) return;
    queued = true;
    const recordedSequence = sequence;
    // Coalesces the synchronous section/view/playlist mutations of one transition.
    queueMicrotask(() => {
      // A replay or session change may have replaced this queued transition.
      if (recordedSequence !== sequence) return;
      queued = false;
      if (!ready || replaying || !appState.isAuthenticated() ||
          appState.getSessionGeneration() !== sessionGeneration) return;
      const route = activeRoute(appState);
      if (!ROUTES.has(route.view) ||
          ((route.view === "playlist" || route.view === "catalog") && !route.name)) return;
      const next = navigationUrl(locationHref(), route.view, route.name);
      const here = new URL(locationHref());
      if (next === `${here.pathname}${here.search}${here.hash}`) return;
      browser.history.pushState(null, "", next);
    });
  }

  async function replay(route, { fromPop = false, initial = false } = {}) {
    ++sequence;
    queued = false;
    replaying = true;
    const user = appState.getCurrentUser();
    const replayGeneration = appState.getSessionGeneration();
    let chosen = route;
    if (!user) {
      // A reload before login may retain a deep link for a future login.
      if (fromPop) replace({ view: "dashboard" });
      replaying = false;
      return;
    }
    if (route.invalid || (route.view === "admin" && !user.is_admin)) {
      chosen = { view: "dashboard" };
    }
    const execute = navigation[chosen.view];
    if (!execute) chosen = { view: "dashboard" };
    let pending;
    try {
      // Route handlers synchronously select their destination before awaiting data.
      // Suppress recording only for that transition, not for the lifetime of its load.
      pending = initial
        ? navigation[chosen.view](chosen.name, { preserveMobileMenu: true })
        : navigation[chosen.view](chosen.name);
      // Preserve current history position immediately, including popstate replay.
      replace(chosen);
    } finally {
      replaying = false;
    }
    const revision = appState.getNavigationRevision();
    const replaySequence = sequence;
    const result = await pending;
    if (result !== "missing" || !["catalog", "playlist"].includes(chosen.view) ||
        sequence !== replaySequence || appState.getSessionGeneration() !== replayGeneration ||
        appState.getNavigationRevision() !== revision || !ready) return;
    const parent = chosen.view === "catalog" ? "catalogs" : "playlists";
    const fallback = replay({ view: parent }, { initial });
    const fallbackRevision = appState.getNavigationRevision();
    const fallbackSequence = sequence;
    await fallback;
    if (ready && sequence === fallbackSequence && appState.getSessionGeneration() === replayGeneration &&
        appState.getNavigationRevision() === fallbackRevision) onMissingEntity?.(chosen.view);
  }

  function onAuthReady() {
    const generation = appState.getSessionGeneration();
    if (!appState.isAuthenticated() || (ready && sessionGeneration === generation)) return;
    sessionGeneration = generation;
    ready = true;
    return replay(readNavigationUrl(locationHref()), { initial: true });
  }

  function onLogout() {
    ++sequence;
    ready = false;
    queued = false;
    replaying = false;
    sessionGeneration = null;
    replace({ view: "dashboard" });
  }

  function onPopState() {
    if (!ready || appState.getSessionGeneration() !== sessionGeneration) {
      if (!appState.isAuthenticated()) replace({ view: "dashboard" });
      return;
    }
    return replay(readNavigationUrl(locationHref()), { fromPop: true });
  }

  function bind() {
    if (unbind) return unbind;
    const unsubscribe = appState.subscribeNavigationChange(record);
    browser.addEventListener("popstate", onPopState);
    unbind = () => {
      unsubscribe();
      browser.removeEventListener("popstate", onPopState);
      unbind = null;
    };
    return unbind;
  }

  return { bind, onAuthReady, onLogout };
}
