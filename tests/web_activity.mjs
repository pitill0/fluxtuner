/* SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC */
import assert from "node:assert/strict";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const load = (name) => import(pathToFileURL(join(process.env.WORK, "fluxtuner/web/static/js", name)).href);
const { createActivityController } = await load("activity.js");
const { createApiFetch } = await load("api.js");
let now = 0;
let generation = 1;
let authenticated = true;
let scheduled = null;
let status = 204;
let calls = [];
let fail = false;
const apiFetch = createApiFetch({
  getSessionGeneration: () => generation,
  getCsrfToken: () => "test-csrf",
  onActivity: () => controller.noteActivity(),
});
globalThis.fetch = async (url, options) => {
  calls.push({ url, options });
  if (fail) throw Error("network unavailable");
  return { ok: status < 300, status, body: null };
};
const controller = createActivityController({
  apiFetch,
  getSessionGeneration: () => generation,
  isAuthenticated: () => authenticated,
  now: () => now,
  random: () => 0,
  schedule: (callback, delay) => {
    scheduled = { callback, at: now + delay };
    return scheduled;
  },
  cancel: (timer) => { if (timer === scheduled) scheduled = null; },
});
async function advance(ms) {
  now += ms;
  if (scheduled && scheduled.at <= now) {
    const { callback } = scheduled;
    scheduled = null;
    await callback();
  }
}
controller.configure(600);
await advance(599000);
assert.equal(calls.length, 0);
await apiFetch("/api/dashboard");
assert.equal(scheduled.at, now + 600000);
await advance(599000);
assert.equal(calls.length, 1);
await advance(1000);
assert.equal(calls.length, 2);
assert.equal(calls[1].url, "/api/auth/heartbeat");
assert.equal(calls[1].options.method, "POST");
assert.equal(calls[1].options.headers["X-FluxTuner-CSRF"], "test-csrf");
// Public and failed requests do not postpone the pulse.
const due = scheduled.at;
await apiFetch("/api/public/featured");
assert.equal(scheduled.at, due);
status = 500;
await apiFetch("/api/dashboard");
assert.equal(scheduled.at, due);
fail = true;
await advance(600000);
assert.equal(scheduled.at, now + 600000);
fail = false;
status = 410;
await advance(600000);
assert.equal(scheduled, null);
controller.configure(0);
assert.equal(scheduled, null);
controller.configure(600);
generation++;
const oldCount = calls.length;
await advance(600000);
assert.equal(calls.length, oldCount);
assert.equal(scheduled, null);
authenticated = false;
controller.configure(600);
assert.equal(scheduled, null);
console.log("BEHAVIOR_GATE=PASS");
