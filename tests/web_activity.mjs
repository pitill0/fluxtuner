/* SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC */
import assert from "node:assert/strict";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const load = (name) => import(pathToFileURL(join(process.env.WORK, "fluxtuner/web/static/js", name)).href);
const { allowsActivityPulse, createActivityController } = await load("activity.js");
const { createApiFetch } = await load("api.js");
let now = 0;
let generation = 1;
let authenticated = true;
let scheduled = null;
let status = 204;
let calls = [];
let fail = false;
let age = "0";
const apiFetch = createApiFetch({
  getSessionGeneration: () => generation,
  getCsrfToken: () => "test-csrf",
  onActivity: (seconds) => controller.noteActivity(seconds),
});
globalThis.fetch = async (url, options) => {
  calls.push({ url, options });
  if (fail) throw Error("network unavailable");
  return { ok: status < 300, status, body: null, headers: { get: () => age } };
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
// A coalesced request at 599 seconds must not defer the next pulse another ten minutes.
authenticated = true;
status = 200;
controller.configure(600);
await advance(599000);
age = "599";
await apiFetch("/api/dashboard");
assert.equal(scheduled.at, now + 1000);
const nearDue = scheduled.at;
age = null;
await apiFetch("/api/dashboard");
assert.equal(scheduled.at, nearDue, "missing persistence acknowledgement must not defer pulse");
age = "0";
await apiFetch("/api/admin/activity");
assert.equal(scheduled.at, nearDue, "reading statistics must not defer pulse");
controller.stop();

// A stalled heartbeat is aborted, allowing the next scheduled attempt.
let timeoutCallback;
let timedOut = 0;
const stalled = createActivityController({
  apiFetch: (_url, options) => new Promise((_resolve, reject) => {
    options.signal.addEventListener("abort", () => { timedOut++; reject(Error("aborted")); });
  }),
  getSessionGeneration: () => generation,
  isAuthenticated: () => authenticated,
  now: () => now, random: () => 0,
  schedule: (callback, delay) => { scheduled = { callback, at: now + delay }; return scheduled; },
  cancel: (timer) => { if (timer === scheduled) scheduled = null; },
  scheduleTimeout: (callback, delay) => { assert.equal(delay, 15000); timeoutCallback = callback; return 1; },
  cancelTimeout: () => {},
});
stalled.configure(600);
now += 600000;
let flight = scheduled.callback();
timeoutCallback();
await flight;
assert.equal(timedOut, 1);
now += 600000;
flight = scheduled.callback();
stalled.stop();
await flight;
assert.equal(timedOut, 2);
assert.equal(scheduled, null);
// Even a successful acknowledgement from a previous session is ignored.
let completeOld;
let csrf = "old";
let acknowledged = 0;
const raceFetch = createApiFetch({
  getSessionGeneration: () => generation,
  getCsrfToken: () => csrf,
  onActivity: () => acknowledged++,
});
globalThis.fetch = () => new Promise(resolve => { completeOld = resolve; });
const old = raceFetch("/api/dashboard");
generation++;
csrf = "new";
completeOld({ ok: true, status: 200, headers: { get: () => "0" } });
await old;
assert.equal(acknowledged, 0);
const changedCsrf = raceFetch("/api/dashboard");
csrf = "newer";
completeOld({ ok: true, status: 200, headers: { get: () => "0" } });
await changedCsrf;
assert.equal(acknowledged, 0);
// Hidden idle tabs skip all pulses; actual background playback stays eligible.
const root = { visibilityState: "hidden" };
const audio = { paused: true, ended: false, error: null, readyState: 4, currentSrc: "https://example.test/radio" };
let pulses = 0;
const visibility = createActivityController({
  apiFetch: async () => { pulses++; return { status: 204, body: null }; },
  getSessionGeneration: () => generation, isAuthenticated: () => authenticated,
  canObserve: () => allowsActivityPulse(root, audio),
  now: () => now, random: () => 0,
  schedule: (callback, delay) => { scheduled = { callback, at: now + delay }; return scheduled; },
  cancel: (timer) => { if (timer === scheduled) scheduled = null; },
});
visibility.configure(600);
for (let i = 0; i < 48; i++) await advance(600000);
assert.equal(pulses, 0, "hidden idle tab must not send pulses for eight hours");
audio.paused = false;
await advance(600000);
assert.equal(pulses, 1, "hidden active audio should send a pulse");
audio.ended = true;
await advance(600000);
assert.equal(pulses, 1);
audio.ended = false;
audio.readyState = 1;
await advance(600000);
assert.equal(pulses, 1, "no pulse when media has no current data");
audio.readyState = 4;
audio.error = { code: 2 };
await advance(600000);
assert.equal(pulses, 1);
root.visibilityState = "visible";
await advance(600000);
assert.equal(pulses, 2);
visibility.stop();
assert.equal(scheduled, null);
console.log("BEHAVIOR_GATE=PASS");
