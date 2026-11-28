/* SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC */
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { join } from "node:path";

async function load(name) {
  const source = await readFile(join(process.env.WORK,
    "fluxtuner/web/static/js", name), "utf8");
  return import(`data:text/javascript;base64,${Buffer.from(source).toString("base64")}`);
}
const { createAppState } = await load("app-state.js");
const { readNavigationUrl, navigationUrl, createBrowserNavigationController } =
  await load("browser-navigation.js");

assert.deepEqual(readNavigationUrl("http://host/?view=playlist&playlist=Jazz"),
  { view: "playlist", name: "Jazz", invalid: false });
assert.deepEqual(readNavigationUrl("http://host/?view=unknown"),
  { view: "dashboard", invalid: true });
assert.deepEqual(readNavigationUrl("http://host/?view=playlist"),
  { view: "playlists", invalid: true });
assert.equal(navigationUrl("http://host/?debug=1&view=history#x", "favorites"),
  "/?debug=1&view=favorites#x");
console.log("PASS: URL parser, playlist and foreign query preservation");

function fakeBrowser(href) {
  const listeners = new Map();
  const entries = [href];
  let index = 0;
  const location = { get href() { return entries[index]; } };
  const resolve = (path) => new URL(path, entries[index]).href;
  return {
    location,
    entries,
    history: {
      pushState(_state, _title, path) {
        entries.splice(index + 1); entries.push(resolve(path)); index++;
      },
      replaceState(_state, _title, path) { entries[index] = resolve(path); },
      back() { if (index > 0) { index--; listeners.get("popstate")?.(); } },
      forward() { if (index < entries.length - 1) { index++; listeners.get("popstate")?.(); } },
    },
    addEventListener(name, callback) { listeners.set(name, callback); },
    removeEventListener(name) { listeners.delete(name); },
  };
}
const tick = async () => { await Promise.resolve(); await Promise.resolve(); };
function setup(href, user = { is_admin: false }, pending = {}) {
  const state = createAppState();
  state.setCurrentUser(user);
  const browser = fakeBrowser(href);
  const calls = [];
  const update = (view, name) => {
    calls.push([view, name]);
    state.setCurrentSection(["dashboard", "account", "admin"].includes(view) ? view : "explore");
    if (view === "explore") state.setCurrentView("search");
    else if (!["dashboard", "account", "admin"].includes(view)) {
      state.setCurrentPlaylistName(name || "");
      state.setCurrentView(view);
    }
  };
  const navigation = Object.fromEntries(
    ["dashboard", "explore", "favorites", "playlists", "history", "account", "admin", "playlist"]
      .map((view) => [view, async (name) => {
        update(view, name);
        await pending[view];
      }]),
  );
  const controller = createBrowserNavigationController({ appState: state, browser, navigation });
  controller.bind();
  return { state, browser, calls, controller, update };
}
{
  const h = setup("http://host/?debug=1&view=favorites");
  await h.controller.onAuthReady();
  assert.equal(h.state.getCurrentDestination(), "favorites");
  assert.equal(h.browser.entries.length, 1);
  h.update("history"); await tick();
  assert.equal(h.browser.entries.length, 2);
  assert.match(h.browser.location.href, /view=history/);
  h.browser.history.back(); await tick();
  assert.equal(h.state.getCurrentDestination(), "favorites");
  assert.equal(h.browser.entries.length, 2);
  h.browser.history.forward(); await tick();
  assert.equal(h.state.getCurrentDestination(), "history");
  console.log("PASS: deep link, push, Back/Forward without duplicate entries");
}
{
  const h = setup("http://host/?view=admin", { is_admin: false });
  await h.controller.onAuthReady();
  assert.equal(h.state.getCurrentDestination(), "dashboard");
  assert.equal(h.browser.location.href, "http://host/");
  h.update("favorites"); await tick();
  h.state.setCurrentUser(null);
  h.controller.onLogout(); await tick();
  assert.doesNotMatch(h.browser.location.href, /view=favorites/);
  h.browser.history.back(); await tick();
  assert.doesNotMatch(h.browser.location.href, /view=/);
  console.log("PASS: unauthorized Admin and logout / back guard");
}
{
  const h = setup("http://host/?view=playlist&playlist=Jazz");
  await h.controller.onAuthReady();
  assert.equal(h.state.getCurrentPlaylistName(), "Jazz");
  h.update("playlist", "Rock"); await tick();
  assert.match(h.browser.location.href, /playlist=Rock/);
  h.update("playlist", "Rock"); await tick();
  assert.equal(h.browser.entries.length, 2);
  console.log("PASS: playlist identity and duplicate entry suppression");
}
// UX-03: catalog destinations, IDs and browser history.
assert.deepEqual(
  readNavigationUrl("http://host/?view=catalog&catalog=17"),
  { view: "catalog", name: "17", invalid: false },
);
assert.deepEqual(
  readNavigationUrl("http://host/?view=catalog"),
  { view: "catalogs", invalid: true },
);
assert.deepEqual(
  readNavigationUrl("http://host/?view=catalog&catalog=abc"),
  { view: "catalogs", invalid: true },
);
assert.deepEqual(
  readNavigationUrl("http://host/?view=catalog&catalog=0"),
  { view: "catalogs", invalid: true },
);
assert.deepEqual(
  readNavigationUrl("http://host/?view=stations"),
  { view: "stations", invalid: false },
);
assert.equal(
  navigationUrl("http://host/?debug=1#player", "catalog", "17"),
  "/?debug=1&view=catalog&catalog=17#player",
);

{
  const state = createAppState();
  state.setCurrentUser({ is_admin: false });
  const browser = fakeBrowser(
    "http://host/?debug=1&view=catalog&catalog=17",
  );
  const visited = [];

  function show(view, id = 0) {
    visited.push([view, id]);
    state.setCurrentSection("explore");
    state.setCurrentCatalogId(0);
    state.setCurrentView(view);
    if (view === "catalog") state.setCurrentCatalogId(Number(id));
  }

  const controller = createBrowserNavigationController({
    appState: state,
    browser,
    navigation: {
      dashboard: async () => show("search"),
      catalogs: async () => show("catalogs"),
      stations: async () => show("stations"),
      catalog: async (id) => show("catalog", id),
    },
  });

  controller.bind();
  await controller.onAuthReady();
  assert.equal(state.getCurrentView(), "catalog");
  assert.equal(state.getCurrentCatalogId(), 17);
  assert.equal(browser.entries.length, 1);

  show("catalogs");
  await tick();
  assert.match(browser.location.href, /view=catalogs/);

  show("stations");
  await tick();
  assert.match(browser.location.href, /view=stations/);

  browser.history.back();
  await tick();
  assert.equal(state.getCurrentView(), "catalogs");

  browser.history.back();
  await tick();
  assert.equal(state.getCurrentView(), "catalog");
  assert.equal(state.getCurrentCatalogId(), 17);
  assert.equal(browser.entries.length, 3);

  browser.history.forward();
  await tick();
  assert.equal(state.getCurrentView(), "catalogs");
  assert.equal(browser.entries.length, 3);

  assert.deepEqual(visited[0], ["catalog", "17"]);
  controller.onLogout();
  state.setCurrentUser(null);
}

console.log("PASS: UX-03 catalog deep links and Back/Forward");
// A deferred loader models the audited N2/N2c races without network timing.
for (const [initial, destination] of [["dashboard", "history"], ["playlists", "account"]]) {
  let finish;
  const pending = new Promise((resolve) => { finish = resolve; });
  const initialUrl = navigationUrl("http://host/?debug=1#x", initial);
  const h = setup(`http://host${initialUrl}`, { is_admin: false }, { [initial]: pending });
  const restoration = h.controller.onAuthReady();
  assert.equal(h.state.getCurrentDestination(), initial);
  assert.equal(h.browser.entries.length, 1);
  h.update(destination);
  await tick();
  assert.equal(h.state.getCurrentDestination(), destination);
  assert.match(h.browser.location.href, new RegExp(`view=${destination}`));
  assert.equal(h.browser.entries.length, 2);
  finish();
  await restoration;
  assert.equal(h.state.getCurrentDestination(), destination);
  assert.match(h.browser.location.href, new RegExp(`view=${destination}`));
  assert.equal(h.browser.entries.length, 2);
  h.browser.history.back(); await tick();
  assert.equal(h.state.getCurrentDestination(), initial);
  h.browser.history.forward(); await tick();
  assert.equal(h.state.getCurrentDestination(), destination);
  assert.equal(h.browser.entries.length, 2);
  console.log(`PASS: ${destination} wins over pending ${initial} restoration`);
}
{
  let finish;
  const pending = new Promise((resolve) => { finish = resolve; });
  const h = setup("http://host/?view=playlists", { is_admin: false }, { playlists: pending });
  const restoration = h.controller.onAuthReady();
  h.update("history"); await tick();
  h.browser.history.back(); await tick(); // start a second pending replay
  h.browser.history.forward(); await tick();
  finish(); await restoration; await tick();
  assert.equal(h.state.getCurrentDestination(), "history");
  assert.match(h.browser.location.href, /view=history/);
  assert.equal(h.browser.entries.length, 2);
  console.log("PASS: newer popstate cannot be rewritten by earlier replay");
}
{
  let finish;
  const pending = new Promise((resolve) => { finish = resolve; });
  const h = setup("http://host/?view=playlists", { is_admin: true }, { playlists: pending });
  const restoration = h.controller.onAuthReady();
  h.update("admin"); // queued history update from the old session
  h.state.setCurrentUser(null);
  h.controller.onLogout();
  h.state.setCurrentUser({ is_admin: false });
  await h.controller.onAuthReady();
  h.update("history"); await tick();
  finish(); await restoration;
  assert.equal(h.state.getCurrentDestination(), "history");
  assert.match(h.browser.location.href, /view=history/);
  assert.equal(h.browser.entries.length, 2);
  assert(h.browser.entries.every((url) => !url.includes("view=admin")));
  console.log("PASS: pending restoration and queued history cannot cross sessions");
}
console.log("BEHAVIOR_GATE=PASS");

// Missing entity recovery replaces the current entry, never a newer destination.
for (const kind of ["playlist", "catalog"]) {
  for (const obsolete of ["none", "navigation", "session"]) {
    const state = createAppState();
    const user = { is_admin: false };
    state.setCurrentUser(user);
    const browser = fakeBrowser(`http://host/?debug=1&view=${kind}&${kind}=17#x`);
    const parent = kind === "catalog" ? "catalogs" : "playlists";
    let finish;
    const pending = new Promise(resolve => { finish = resolve; });
    const notices = [];
    const show = view => { state.setCurrentSection("explore"); state.setCurrentView(view); };
    const controller = createBrowserNavigationController({ appState: state, browser,
      navigation: {
        [kind]: () => { show(kind); state.setCurrentCatalogId(17); state.setCurrentPlaylistName("17"); return pending; },
        [parent]: () => show(parent),
        dashboard: () => { state.setCurrentSection("dashboard"); },
      }, onMissingEntity: view => notices.push(view),
    });
    controller.bind();
    const restoring = controller.onAuthReady();
    if (obsolete === "navigation") { show("history"); await tick(); }
    if (obsolete === "session") {
      state.setCurrentUser(null); controller.onLogout();
      state.setCurrentUser({ is_admin: false }); await controller.onAuthReady();
    }
    finish("missing"); await restoring;
    if (obsolete === "none") {
      assert.equal(state.getCurrentView(), parent);
      assert.equal(browser.location.href, `http://host/?debug=1&view=${parent}#x`);
      assert.equal(browser.entries.length, 1);
      assert.deepEqual(notices, [kind]);
    } else {
      assert.deepEqual(notices, []);
      assert.equal(state.getCurrentDestination(), obsolete === "navigation" ? "history" : "dashboard");
    }
  }
}
console.log("PASS: missing entity recovery and obsolete navigation/session guards");

// A refreshed payload for the same identity and token must not disable history.
{
  const h = setup("http://host/?view=favorites", { id: 17, is_admin: false });
  h.state.setCsrfToken("session-a");
  await h.controller.onAuthReady();
  const generation = h.state.getSessionGeneration();
  const revision = h.state.getNavigationRevision();
  h.state.setCurrentUser({ id: 17, is_admin: false, display_name: "Refreshed" });
  assert.equal(h.state.getSessionGeneration(), generation);
  assert.equal(h.state.getNavigationRevision(), revision);
  h.update("history"); await tick();
  assert.match(h.browser.location.href, /view=history/);
  h.browser.history.back(); await tick();
  assert.equal(h.state.getCurrentDestination(), "favorites");
  h.browser.history.forward(); await tick();
  assert.equal(h.state.getCurrentDestination(), "history");
  // A new cookie for the same user is a new session, not a profile refresh.
  h.state.setCsrfToken("session-b");
  assert.notEqual(h.state.getSessionGeneration(), generation);
  h.update("favorites"); await tick();
  assert.match(h.browser.location.href, /view=history/);
  await h.controller.onAuthReady();
  assert.equal(h.state.getCurrentDestination(), "history");
  const next = h.state.getSessionGeneration();
  h.state.setCurrentUser({ id: 17, is_admin: true });
  assert.notEqual(h.state.getSessionGeneration(), next);
  console.log("PASS: stable session identity preserves history and detects token or privilege changes");
}
