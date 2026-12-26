/* SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC */
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
const source = await readFile(new URL("../fluxtuner/web/static/js/local-library.js", import.meta.url), "utf8");
const {snapshotLocalFiles, literalLocalName, mountLocalLibrary} = await import(`data:text/javascript;base64,${Buffer.from(source).toString("base64")}`);
const file = (name, size = 1, webkitRelativePath = "") => ({name, size, webkitRelativePath});
const a = file("a.MP3", 10, "Music/a.MP3"), b = file("a.MP3", 10, "Music/a.MP3");
const hostile = file("<img>\u202e\u001b.mp3");
const snapshot = snapshotLocalFiles([b, file("bad.txt"), file("empty.mp3", 0), file(".hidden.mp3"), file("a.mp3", 1, "Music/.hidden/a.mp3"), a, hostile]);
assert.equal(snapshot.inspected, 7);
assert.equal(snapshot.excluded, 4);
assert.equal(snapshot.tracks.length, 3);
assert.equal(snapshot.tracks[0].file, hostile);
assert.equal(snapshot.tracks[1].file, b);
assert.equal(snapshot.tracks[2].file, a);
assert.equal(snapshot.tracks[0].path, "<img>\\u202e\\u001b.mp3");
assert.equal(literalLocalName("A\u0000B\u2067"), "A\\u0000B\\u2067");
assert(Object.isFrozen(snapshot) && Object.isFrozen(snapshot.tracks) && Object.isFrozen(snapshot.tracks[0]));
const many = Array.from({length: 10001}, (_, i) => file(`${i}.mp3`));
const limited = snapshotLocalFiles(many);
assert.equal(limited.tracks.length, 10000);
assert.equal(limited.truncated, true);
assert.equal(snapshotLocalFiles([file("bad.txt"), a], 1).excluded, 1);
assert.throws(() => snapshotLocalFiles(many, 10001), TypeError);
assert.throws(() => snapshotLocalFiles(null), TypeError);
assert.equal(snapshotLocalFiles([file("a.mp3", 1, "../a.mp3"), file("a.mp3", 1, "b.mp3")]).tracks.length, 0);
console.log("LIBRARY_SNAPSHOT=PASS");
// Minimal DOM double: real DOM and file pickers are separate native gates.
class Node {
  constructor(tag, doc) { this.tag = tag; this.ownerDocument = doc; this.children = []; this.events = {}; this.value = ""; if (tag === "input") this.webkitdirectory = false; }
  append(...nodes) { for (const n of nodes) { n.parent = this; this.children.push(n); } }
  replaceChildren(...nodes) { this.children = []; this.append(...nodes); }
  remove() { this.parent.children = this.parent.children.filter(n => n !== this); }
  addEventListener(name, fn) { this.events[name] = fn; }
  setAttribute(name, value) { this[name] = value; }
  fire(name) { this.events[name]?.({currentTarget: this}); }
  click() { this.clicks = (this.clicks ?? 0) + 1; this.fire("click"); }
}
const doc = {createElement: tag => new Node(tag, doc)};
const root = new Node("root", doc);
const all = (node) => [node, ...node.children.flatMap(all)];
const find = (fn) => all(root).find(fn);
const queueSource = await readFile(new URL("../fluxtuner/web/static/js/local-queue.js", import.meta.url), "utf8");
const {startLocalQueue} = await import(`data:text/javascript;base64,${Buffer.from(queueSource).toString("base64")}`);
const selected = [];
let marked = null;
const library = mountLocalLibrary(root, {getActiveTrack: () => marked, onSelect: (tracks, index) => selected.push({tracks, index})});
const input = find(n => n.type === "file");
const pickFiles = find(n => n.textContent === "Choose MP3 files");
const pickFolder = find(n => n.textContent === "Choose folder");
const inputs = all(root).filter(n => n.type === "file");
assert.equal(inputs.length, 2);
assert(inputs.every(n => n.hidden));
assert.equal(pickFiles.type, "button");
assert.equal(pickFolder.type, "button");
pickFiles.fire("click");
pickFolder.fire("click");
assert.deepEqual(inputs.map(n => n.clicks), [1, 1]);
const load = files => { input.files = files; input.fire("change"); };
load(many);
const list = find(n => n.tag === "ol");
assert.equal(list.children.length, 100);
assert.match(find(n => n.role === "status").textContent, /incomplete/);
find(n => n.textContent === "Next page").fire("click");
const first = list.children[0].children[0];
first.fire("click");
assert.equal(selected[0].tracks.length, 10000);
assert.equal(selected[0].index, 100);
const activeQueue = startLocalQueue(selected[0].tracks, selected[0].index);
assert.equal(activeQueue.current, selected[0].tracks[100]);
const query = find(n => n.type === "search");
query.value = "9999.mp3"; query.fire("input");
assert.equal(list.children.length, 1);
load([]); assert.equal(list.children.length, 1);
load([hostile, a, b]); assert.equal(list.children.length, 3);
first.fire("click"); assert.equal(selected.length, 1);
const selectedButton = list.children[0].children[0];
assert.equal(selectedButton.textContent, "<img>\\u202e\\u001b.mp3");
selectedButton.fire("click"); assert.equal(selected[1].tracks[0].file, hostile);
marked = selected[1].tracks[0]; library.updateActiveTrack(); assert.equal(selectedButton["aria-current"], "true");
marked = selected[1].tracks[1]; library.updateActiveTrack(); assert.equal(selectedButton["aria-current"], "false");
assert.equal(list.children[1].children[0]["aria-current"], "true");
assert.equal(list.children[2].children[0]["aria-current"], "false");
query.value="a.MP3";query.fire("input");assert.equal(list.children.length,2);assert.equal(list.children[0].children[0]["aria-current"],"true");
load([a,b]);assert(list.children.every(row=>row.children[0]["aria-current"]==="false"));
console.log("LOCAL_LIBRARY_ACTIVE_IDENTITY=PASS");
find(n => n.textContent === "Clear library").fire("click");
assert.equal(list.children.length, 0);
assert.equal(selected[1].tracks.length, 3);
assert.equal(activeQueue.tracks.length, 10000);
assert.equal(activeQueue.current, selected[0].tracks[100]);
library.dispose(); library.dispose(); assert.equal(root.children.length, 0);
selectedButton.fire("click"); assert.equal(selected.length, 2);
load([a]); assert.equal(root.children.length, 0);
pickFiles.fire("click"); assert.equal(input.clicks, 1);
console.log("PICKER_BUTTON_CONTRACT=PASS");
console.log("LIBRARY_UI_CONTRACT=PASS");
