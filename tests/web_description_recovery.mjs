/* SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC */
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { join } from "node:path";

const source = await readFile(join(process.env.WORK, "fluxtuner/web/static/js/description-recovery.js"), "utf8");
const { mountDescriptionRecovery, validRecoveryName } = await import(`data:text/javascript;base64,${Buffer.from(source).toString("base64")}`);

// A minimal DOM with no HTML parser: constructing user text via innerHTML is
// deliberately prohibited. Verify the actual controller, not a copy of it.
class Node {
  constructor(tag, doc) {
    this.tag = tag;
    this.ownerDocument = doc;
    this.children = [];
    this.attributes = new Map();
    this.listeners = new Map();
    this.value = "";
    this.textContent = "";
    this.disabled = false;
  }
  set innerHTML(_) { throw new Error("Unsafe HTML write"); }
  setAttribute(key, value) { this.attributes.set(key, value); }
  append(...nodes) { this.children.push(...nodes); }
  prepend(node) { this.children.unshift(node); }
  replaceChildren(...nodes) { this.children = [...nodes]; }
  contains(node) { return this === node || this.children.some(c => c.contains(node)); }
  focus() {}
  addEventListener(type, cb) { this.listeners.set(type, cb); }
  querySelectorAll(selector) {
    const matches = (node) => selector.split(", ").some(s => s.startsWith("[") ? node.attributes.has(s.slice(1, -1)) : node.tag === s);
    return this.children.flatMap(node => [...(matches(node) ? [node] : []), ...node.querySelectorAll(selector)]);
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
  async event(type) { return this.listeners.get(type)?.({ preventDefault() {} }); }
}
const doc = { createElement: tag => new Node(tag, doc), createTextNode: text => Object.assign(new Node("#text", doc), { textContent: text }) };
const root = new Node("div", doc);
const first = { station_id: 1, station_key: "https://user:secret@example.test/one?token=private", favorite: true, playlist_entries: 2, suggested_name: "<img src=x> Radio", suggestion_source: "history" };
const second = { station_id: 2, station_key: "https://example.test/two", favorite: false, playlist_entries: 1, suggested_name: null, suggestion_source: null };
const payload = { profile_id: 9, entries: [first, second], next_after: null };
const calls = [];
let active = true;
let reloads = 0;
const response = data => ({ok: true, json: async () => data});
mountDescriptionRecovery({
  resultsNode: root,
  isCurrent: () => active,
  reload: async () => { reloads += 1; },
  apiFetch: async (url, options) => {
    calls.push([url, options]);
    if (options.method === "PUT") return response({ status: "ok", favorites_restored: 1, playlist_entries_restored: 3 });
    return response(payload);
  },
});
const panel = root.querySelector("[data-description-recovery]");
const open = panel.querySelector("[data-open-description-recovery]");
await open.event("click");
const form = panel.querySelector("[data-description-recovery-form]");
const fields = form.querySelectorAll("[data-recovery-name]");
assert.equal(fields.length, 2);
assert.equal(fields[0].value, "");
assert.equal(fields[1].value, "");
assert.ok(form.querySelectorAll("strong").some(n => n.textContent === first.suggested_name));
assert.equal(form.querySelectorAll("img").length, 0);
assert.equal(form.querySelector("label").textContent, "https://example.test/one");
await form.querySelector("[data-fill-description-suggestions]").event("click");
assert.equal(fields[0].value, "", "Trusted fill must not fill history");
await form.querySelector("[data-fill-history-suggestions]").event("click");
assert.equal(fields[0].value, first.suggested_name);
assert.equal(fields[1].value, "");
assert.equal(calls.length, 1, "History fill does not write");
fields[0].value = "Already reviewed";
await form.querySelector("[data-fill-history-suggestions]").event("click");
assert.equal(fields[0].value, "Already reviewed", "History fill preserves drafts");
assert.ok(!validRecoveryName("bad\tname"));
assert.ok(!validRecoveryName("bad\u202ename"));
assert.ok(!validRecoveryName("Unknown Station"));
for (const value of ["Unknown", "Unknown ſtation", "N/A", "Unnamed Station", "Untitled Station", " HTTPS://private.example/live?token=secret "]) assert.ok(!validRecoveryName(value), value);
assert.ok(validRecoveryName("Radio Unknown FM"));
assert.ok(validRecoveryName("😀".repeat(200)));
assert.ok(!validRecoveryName("😀".repeat(201)));
fields[0].value = "bad\tname";
fields[1].value = "Valid FM";
await form.event("submit");
assert.equal(fields[0].attributes.get("aria-invalid"), "true");
assert.equal(fields[1].value, "Valid FM");
assert.equal(calls.length, 1);
await form.querySelector("[data-exclude-recovery]").event("click");
assert.equal(fields[0].value, "");
await form.querySelector("[data-fill-history-suggestions]").event("click");
assert.equal(fields[0].value, "", "Explicit exclusion survives another history fill");
assert.equal(fields[1].value, "Valid FM");
assert.equal(calls.length, 1, "Preview and fill must not write");
fields[0].value = "Reviewed One";
fields[1].value = "Reviewed Two";
await form.event("submit");
assert.equal(calls.length, 2);
assert.equal(calls[1][1].method, "PUT");
assert.deepEqual(JSON.parse(calls[1][1].body), {profile_id: 9, entries: [
  {station_id: 1, station_key: first.station_key, name: "Reviewed One"},
  {station_id: 2, station_key: second.station_key, name: "Reviewed Two"},
]});
assert.equal(reloads, 1);
// A detached/stale session cannot submit again, even with its retained handler.
active = false;
await form.event("submit");
assert.equal(calls.length, 2);
// New mount, delayed preview, then session changes before response resolution.
const otherRoot = new Node("div", doc);
let resolve;
active = true;
mountDescriptionRecovery({ resultsNode: otherRoot, isCurrent: () => active, reload: async () => {}, apiFetch: () => new Promise(r => { resolve = r; }) });
const oldPanel = otherRoot.querySelector("[data-description-recovery]");
const pending = oldPanel.querySelector("[data-open-description-recovery]").event("click");
active = false;
otherRoot.replaceChildren();
resolve(response(payload));
await pending;
assert.equal(oldPanel.querySelector("[data-description-recovery-form]"), null);
assert.equal(otherRoot.children.length, 0);
// Exercise 100+ entries across pages, explicit exclusion, cancellation,
// per-row HTTP errors, safe playback, and session-local remounts.
const largeRoot = new Node("div", doc);
const largeState = {drafts: new Map(), profileId: null, summary: null, cursors: [0]};
const many = Array.from({length: 101}, (_, i) => ({station_id: i + 10,
  station_key: `https://radio.example/${i}`, favorite: true, playlist_entries: 0,
  suggested_name: i === 0 ? "Own FM" : i === 1 ? "Legacy echo" : null,
  suggestion_source: i === 0 ? "owner" : i === 1 ? "history" : null}));
let writes = 0, allowDiscard = false, listened = [], savedRows = [];
const mountLarge = () => mountDescriptionRecovery({resultsNode: largeRoot,
  state: largeState, isCurrent: () => active, reload: async () => {},
  confirmDiscard: () => allowDiscard, play: station => listened.push(station),
  apiFetch: async (url, opts) => {
    if (opts.method === "PUT") {
      writes += 1;
      savedRows = JSON.parse(opts.body).entries;
      if (writes === 1) return {ok: false, json: async () => ({detail: {code: "unavailable", index: 0}})};
      return response({status: "ok", favorites_restored: savedRows.length, playlist_entries_restored: 0,
        results: savedRows.map((row, index) => ({index, station_id: row.station_id,
          applied: {favorites: 1, playlist_entries: 0}, skipped_now_valid: {favorites: 0, playlist_entries: 0},
          skipped_unrecoverable: {favorites: 0, playlist_entries: 0}}))});
    }
    const next = url.includes("after=109");
    return response({profile_id: 9, entries: next ? many.slice(100) : many.slice(0,100), next_after: next ? null : 109});
  }});
const buttonNamed = (root, name) => root.querySelectorAll("button").find(n => n.textContent === name);
active = true;
mountLarge();
const openLarge = () => largeRoot.querySelector("[data-open-description-recovery]").event("click");
const largeForm = () => largeRoot.querySelector("[data-description-recovery-form]");
const largeFields = () => largeForm().querySelectorAll("[data-recovery-name]");
await openLarge();
assert.equal(largeFields().length, 100);
await largeForm().querySelector("[data-fill-description-suggestions]").event("click");
assert.equal(largeFields()[0].value, "Own FM");
assert.equal(largeFields()[1].value, "");
await buttonNamed(largeForm(), "Use suggested name").event("click");
largeFields()[1].value = "Explicitly reviewed history";
await largeFields()[1].event("input");
await largeForm().querySelector("[data-listen-recovery]").event("click");
assert.equal(listened[0].url, many[0].station_key);
assert.equal(largeFields()[0].value, "Own FM");
await buttonNamed(largeForm(), "Next").event("click");
// Page change handlers intentionally start an async request without returning it.
await new Promise(resolve => setImmediate(resolve));
assert.equal(largeFields().length, 1);
largeFields()[0].value = "Page two draft";
await largeFields()[0].event("input");
await buttonNamed(largeForm(), "Previous").event("click");
await new Promise(resolve => setImmediate(resolve));
assert.equal(largeFields()[0].value, "Own FM");
assert.equal(largeFields()[1].value, "Explicitly reviewed history");
await buttonNamed(largeForm(), "Cancel").event("click");
assert.ok(largeForm(), "Cancel declined must retain the form");
// Navigation/remount keeps memory drafts only for this state.
largeRoot.replaceChildren();
mountLarge();
await openLarge();
assert.equal(largeFields()[0].value, "Own FM");
assert.equal(largeFields()[1].value, "Explicitly reviewed history");
await largeForm().event("submit");
assert.equal(largeFields()[0].attributes.get("aria-invalid"), "true");
assert.equal(largeFields()[1].value, "Explicitly reviewed history");
await largeForm().querySelector("[data-exclude-recovery]").event("click");
await largeForm().querySelector("[data-fill-description-suggestions]").event("click");
assert.equal(largeFields()[0].value, "", "Trusted fill also respects exclusions");
await buttonNamed(largeForm(), "Next").event("click");
await new Promise(resolve => setImmediate(resolve));
await buttonNamed(largeForm(), "Previous").event("click");
await new Promise(resolve => setImmediate(resolve));
largeRoot.replaceChildren(); mountLarge(); await openLarge();
await largeForm().querySelector("[data-fill-description-suggestions]").event("click");
assert.equal(largeFields()[0].value, "", "Exclusion persists across page changes and remounts");
await largeForm().event("submit");
assert.deepEqual(savedRows.map(row => row.name), ["Explicitly reviewed history"]);
assert.equal(largeState.summary.names, 1);
assert.equal(largeState.drafts.size, 1, "Other page draft must survive save");
await largeRoot.querySelector("[data-dismiss-recovery-summary]").event("click");
assert.equal(largeState.summary, null);
assert.equal(largeState.drafts.size, 1, "Dismissing results must keep drafts");
largeRoot.replaceChildren();
mountLarge();
assert.equal(largeRoot.querySelector("[data-dismiss-recovery-summary]"), null);
console.log("BEHAVIOR_GATE=PASS");
