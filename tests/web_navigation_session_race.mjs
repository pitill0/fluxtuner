/* SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC */
import assert from "node:assert/strict";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const load = (name) => import(pathToFileURL(join(process.env.WORK, "fluxtuner/web/static/js", name)).href);
const { createAppState } = await load("app-state.js");
const { createApiFetch } = await load("api.js");
const { createAuthController } = await load("auth.js");
const { createAdminController } = await load("admin.js");
const { createSessionSynchronizer } = await load("session-sync.js");

function deferred() {
  let resolve;
  const promise = new Promise((yes) => { resolve = yes; });
  return { promise, resolve };
}
const reply = (payload) => ({ ok: true, json: async () => payload });

{
  const state = createAppState();
  state.setCurrentUser({ username: "old" });
  state.setCsrfToken("old-token");
  const requests = [];
  let unauthorized = 0;
  globalThis.fetch = () => {
    const pending = deferred();
    requests.push(pending);
    return pending.promise;
  };
  const apiFetch = createApiFetch({
    getCurrentUser: state.getCurrentUser,
    getCsrfToken: state.getCsrfToken,
    onUnauthorized: () => { unauthorized++; state.setCurrentUser(null); },
  });
  const old = apiFetch("/api/dashboard");
  state.setCurrentUser({ username: "new" });
  state.setCsrfToken("new-token");
  requests[0].resolve({ status: 401 });
  await old;
  assert.equal(unauthorized, 0);
  assert.equal(state.getCurrentUser().username, "new");
  const current = apiFetch("/api/dashboard");
  requests[1].resolve({ status: 401 });
  await current;
  assert.equal(unauthorized, 1);
  assert.equal(state.getCurrentUser(), null);
  console.log("PASS: stale unauthorized response cannot invalidate a newer session");
}

{
  const state = createAppState();
  let ready = 0;
  const requests = [];
  globalThis.fetch = () => {
    const pending = deferred();
    requests.push(pending);
    return pending.promise;
  };
  globalThis.FormData = class { get(key) { return key === "username" ? "new" : "password"; } };
  const logoutRequest = deferred();
  const auth = createAuthController({
    apiFetch: () => logoutRequest.promise,
    authMessageNode: { textContent: "" },
    loginForm: { reset() {} },
    onAuthReady: () => { ready++; },
    publicStatsController: { reset() {} },
    renderAuthRequired() {}, resetRadioBrowserView() {}, showRecoveryCodes() {},
    stopPlayback() {}, updateAuthUi() {},
    setCurrentUser: state.setCurrentUser, setCsrfToken: state.setCsrfToken,
  });
  const old = auth.loadAuthState();
  const login = auth.login({ preventDefault() {} });
  requests[1].resolve(reply({ user: { username: "new" }, csrf_token: "new-token" }));
  await login;
  requests[0].resolve(reply({ user: { username: "old" }, csrf_token: "old-token" }));
  await old;
  assert.equal(state.getCurrentUser().username, "new");
  assert.equal(state.getCsrfToken(), "new-token");
  assert.equal(ready, 1);
  // Even an obsolete logout completion cannot clear a newer UI session.
  const logout = auth.logout();
  const newer = auth.login({ preventDefault() {} });
  requests[2].resolve(reply({ user: { username: "newer" }, csrf_token: "newer-token" }));
  await newer;
  logoutRequest.resolve({ ok: true });
  await logout;
  assert.equal(state.getCurrentUser().username, "newer");
  assert.equal(state.getCsrfToken(), "newer-token");
  console.log("PASS: old authentication and logout continuations cannot replace new state");
}

{
  const state = createAppState();
  state.setCurrentUser({ username: "admin1", is_admin: true });
  const requests = [];
  const messageNode = { textContent: "" };
  const usersNode = { innerHTML: "" };
  const admin = createAdminController({
    apiFetch: (url) => {
      const pending = deferred();
      requests.push({ url, ...pending });
      return pending.promise;
    },
    getCurrentUser: state.getCurrentUser, messageNode, usersNode,
  });
  const old = admin.loadUsers();
  admin.reset();
  state.setCurrentUser({ username: "admin2", is_admin: true });
  const newer = admin.loadUsers();
  assert.equal(requests[1].url, "/api/admin/users");
  requests[1].resolve(reply({ count: 2, users: [] }));
  // The new dashboard fetches activity after resolving its user list.
  await Promise.resolve();
  await Promise.resolve();
  assert.equal(requests[2]?.url, "/api/admin/activity");
  requests[2].resolve(reply({ enabled: true, registered: 2, users: [] }));
  await newer;
  const currentMessage = messageNode.textContent;
  const currentUsers = usersNode.innerHTML;
  requests[0].resolve(reply({ count: 99, users: [] }));
  await old;
  assert.equal(requests.length, 3, "stale user list must not fetch activity");
  assert.equal(messageNode.textContent, currentMessage);
  assert.equal(usersNode.innerHTML, currentUsers);
  assert.match(currentMessage, /^2 /);
  console.log("PASS: old administration responses cannot render in a newer session");

  // Also cover a session change after the old user list has already resolved.
  const oldActivity = admin.loadUsers();
  requests[3].resolve(reply({ count: 99, users: [] }));
  await Promise.resolve();
  await Promise.resolve();
  assert.equal(requests[4]?.url, "/api/admin/activity");
  admin.reset();
  state.setCurrentUser({ username: "admin3", is_admin: true });
  const latest = admin.loadUsers();
  requests[5].resolve(reply({ count: 3, users: [] }));
  await Promise.resolve();
  await Promise.resolve();
  assert.equal(requests[6]?.url, "/api/admin/activity");
  requests[6].resolve(reply({ enabled: true, registered: 3, users: [] }));
  await latest;
  const latestMessage = messageNode.textContent;
  const latestUsers = usersNode.innerHTML;
  requests[4].resolve(reply({ enabled: true, registered: 99, users: [] }));
  await oldActivity;
  assert.equal(messageNode.textContent, latestMessage);
  assert.equal(usersNode.innerHTML, latestUsers);
  assert.match(latestMessage, /^3 /);
  assert.match(latestUsers, /data-render-number="3"/);
  console.log("PASS: old activity responses cannot render in a newer session");
}
// A current 401 must still be handled after a refresh of the same user's object.
{
  const state = createAppState();
  state.setCurrentUser({ id: 1, is_admin: false });
  state.setCsrfToken("original-token");
  const pending = deferred();
  globalThis.fetch = () => pending.promise;
  let unauthorized = 0;
  const api = createApiFetch({ getCsrfToken: state.getCsrfToken,
    getSessionGeneration: state.getSessionGeneration,
    onUnauthorized: () => { unauthorized++; } });
  const request = api("/api/favorites");
  state.setCurrentUser({ id: 1, is_admin: false, display_name: "Refreshed" });
  pending.resolve({ status: 401 });
  await request;
  assert.equal(unauthorized, 1);
  const later = deferred(); globalThis.fetch = () => later.promise;
  const old = api("/api/favorites");
  state.setCsrfToken("new-token");
  later.resolve({ status: 401 }); await old;
  assert.equal(unauthorized, 1);
  console.log("PASS: 401 uses stable session generation, not user object identity");
}

function synchronizationHarness() {
  const state = createAppState();
  state.setCurrentUser({ id: 1, is_admin: true, username: "admin" });
  state.setCsrfToken("secret-csrf-token");
  const listeners = new Map(), writes = [], requests = [];
  let reloads = 0, invalidations = 0, operation = 0, busy = false;
  const browser = { addEventListener: (key, fn) => listeners.set(key, fn),
    localStorage: { setItem: (key, value) => writes.push([key, value]) } };
  const root = { visibilityState: "visible", addEventListener: (key, fn) => listeners.set(key, fn) };
  const sync = createSessionSynchronizer({ browser, root, appState: state,
    getOperationGeneration: () => operation, canRevalidate: () => !busy,
    invalidate: () => { invalidations++; state.setCurrentUser(null); state.setCsrfToken(""); },
    reload: () => { reloads++; }, readSession: () => {
      const request = deferred(); requests.push(request); return request.promise;
    } });
  sync.bind();
  return { state, sync, listeners, writes, requests, root,
    get reloads() { return reloads; }, get invalidations() { return invalidations; },
    nextOperation: () => { operation++; }, setBusy: value => { busy = value; } };
}
{
  const h = synchronizationHarness();
  h.sync.publish(); h.sync.publish();
  assert.equal(h.writes.length, 2);
  assert.equal(h.writes[0][0], "fluxtuner.session-change");
  assert.notEqual(h.writes[0][1], h.writes[1][1]);
  for (const [,value] of h.writes) {
    assert.match(value, /^\d+:0?\.\d+(?:e-\d+)?$/);
    assert.ok(!value.includes("admin") && !value.includes("secret-csrf-token"));
  }
  h.listeners.get("storage")({ key: "fluxtuner.language", newValue: "es" });
  h.listeners.get("storage")({ key: "fluxtuner.session-change", newValue: null });
  assert.equal(h.reloads, 0);
  h.listeners.get("storage")({ key: "fluxtuner.session-change", newValue: "another-tab" });
  assert.equal(h.state.getCurrentUser(), null);
  assert.equal(h.state.getCsrfToken(), "");
  assert.equal(h.reloads, 1);
  assert.equal(h.invalidations, 1);
  h.listeners.get("storage")({ key: "fluxtuner.session-change", newValue: "duplicate" });
  assert.equal(h.reloads, 1);
  console.log("PASS: storage signals contain no identity or token and invalidate once");
}
{
  const h = synchronizationHarness();
  await h.sync.revalidate(); assert.equal(h.requests.length, 0);
  h.sync.enableRevalidation();
  h.setBusy(true); await h.sync.revalidate(); assert.equal(h.requests.length, 0);
  h.setBusy(false);
  const first = h.sync.revalidate();
  await h.sync.revalidate(); assert.equal(h.requests.length, 1);
  h.requests[0].resolve(reply({user: {id: 1, is_admin: true}, csrf_token: "secret-csrf-token"}));
  await first; assert.equal(h.reloads, 0);
  const stale = h.sync.revalidate(); h.nextOperation();
  h.requests[1].resolve({ok: false, status: 401}); await stale;
  assert.equal(h.reloads, 0);
  const staleSession = h.sync.revalidate(); h.state.setCsrfToken("new-token");
  h.requests[2].resolve(reply({user: {id: 2, is_admin: false}, csrf_token: "other-token"}));
  await staleSession; assert.equal(h.reloads, 0);
  const unavailable = h.sync.revalidate();
  h.requests[3].resolve({ok: false, status: 503}); await unavailable;
  assert.equal(h.reloads, 0);
  const changed = h.sync.revalidate();
  h.requests[4].resolve(reply({user: {id: 2, is_admin: false}, csrf_token: "other-token"}));
  await changed; assert.equal(h.reloads, 1); assert.equal(h.state.getCurrentUser(), null);
  console.log("PASS: visibility checks ignore old operations, old sessions and server failures");
}
{
  const h = synchronizationHarness(); h.sync.enableRevalidation();
  h.root.visibilityState = "hidden"; h.listeners.get("visibilitychange")();
  assert.equal(h.requests.length, 0);
  h.root.visibilityState = "visible"; h.listeners.get("visibilitychange")();
  assert.equal(h.requests.length, 1);
  h.requests[0].resolve({ok: false, status: 401});
  await Promise.resolve(); await Promise.resolve();
  assert.equal(h.reloads, 1);
  console.log("PASS: a visible tab detects server-side logout without a storage signal");
}
// Both arrival orders: a background authenticated API 401 and a visibility
// check must invalidate the same document exactly once. Old session requests
// still cannot invalidate a new session (createApiFetch generation guard).
for (const apiFirst of [true, false]) {
  const h = synchronizationHarness(); h.sync.enableRevalidation();
  const pending = deferred();
  globalThis.fetch = () => pending.promise;
  const apiFetch = createApiFetch({
    getSessionGeneration: h.state.getSessionGeneration,
    getCsrfToken: h.state.getCsrfToken,
    onUnauthorized: () => { if (h.state.isAuthenticated()) h.sync.reloadSession(); },
  });
  const background = apiFetch("/api/library/description-recovery?after=0");
  const visible = h.sync.revalidate();
  const finishApi = async () => { pending.resolve({status: 401}); await background; };
  const finishVisibility = async () => { h.requests[0].resolve({ok: false, status: 401}); await visible; };
  if (apiFirst) { await finishApi(); await finishVisibility(); }
  else { await finishVisibility(); await finishApi(); }
  assert.equal(h.reloads, 1);
  assert.equal(h.invalidations, 1);
  assert.equal(h.state.getCurrentUser(), null);
  assert.equal(h.state.getCsrfToken(), "");
}
console.log("PASS: authenticated API and visibility 401s converge in both arrival orders");
console.log("BEHAVIOR_GATE=PASS");
