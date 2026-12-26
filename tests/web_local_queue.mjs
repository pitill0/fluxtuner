/* SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC */

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const source = await readFile(new URL("../fluxtuner/web/static/js/local-queue.js", import.meta.url));
const { startLocalQueue } = await import(`data:text/javascript;base64,${source.toString("base64")}`);
const tracks = (n) => Array.from({ length: n }, (_, id) => Object.freeze({ id }));
const zero = () => 0;
function snapshot(q) {
  return q === null ? null : {
    current: q.current.id, order: q.order, cursor: q.cursor, shuffle: q.shuffle,
    repeat: q.repeat, visited: [...q.visited].sort((a, b) => a - b),
  };
}
function step(q, op) {
  if (op[0] === "modes") return q.withModes(op[1], op[2], zero);
  if (op[0] === "previous") return q.previous();
  return q.next({ automatic: op[0] === "eof" });
}
if (process.argv[2] === "--parity") {
  let input = "";
  for await (const chunk of process.stdin) input += chunk;
  const cases = JSON.parse(input);
  let count = 0;
  for (const [n, index, shuffle, repeat, expected, steps] of cases) {
    let q = startLocalQueue(tracks(n), index, { shuffle, repeat, random: zero });
    assert.deepEqual(snapshot(q), expected);
    count++;
    for (const [op, target] of steps) {
      q = step(q, op);
      assert.deepEqual(snapshot(q), target);
      count++;
    }
  }
  console.log(`PYTHON_PARITY=PASS CASES=${cases.length} SNAPSHOTS=${count}`);
} else {
  const t = tracks(5);
  let q = startLocalQueue(t, 2);
  assert.equal(q.current, t[2]);
  assert.equal(q.previous().current, t[1]);
  assert.equal(q.next().next().next(), null);
  assert.equal(q.cursor, 2);
  let shuffled = startLocalQueue(t, 3, { shuffle: true, random: zero });
  const seen = [];
  while (shuffled) {
    seen.push(shuffled.current.id);
    shuffled = shuffled.next({ automatic: true });
  }
  assert.equal(seen[0], 3);
  assert.deepEqual([...seen].sort(), [0, 1, 2, 3, 4]);
  q = startLocalQueue(t, 4, { repeat: "all" }).next({ automatic: true });
  assert.equal(q.current, t[0]);
  assert.deepEqual(q.visited, [0]);
  q = startLocalQueue(t, 2, { repeat: "one" });
  assert.equal(q.next({ automatic: true }), q);
  assert.equal(q.next().current, t[3]);
  assert.equal(q.previous().current, t[1]);
  assert.equal(startLocalQueue(t, 0).previous().current, t[0]);
  assert.equal(startLocalQueue(t.slice(0, 1), 0).next(), null);
  assert.equal(startLocalQueue(t.slice(0, 1), 0, { repeat: "all" }).next().current, t[0]);
  q = startLocalQueue(t, 2).next().withModes(true, "off", zero);
  assert.equal(q.current, t[3]);
  assert.deepEqual([...q.order.slice(q.cursor + 1)].sort(), [0, 1, 4]);
  assert.deepEqual(q.withModes(false, "off").order, [2, 3, 0, 1, 4]);
  assert.deepEqual(q.withModes(true, "one").order, q.order);
  const input = tracks(3);
  q = startLocalQueue(input, 0);
  input.reverse();
  assert.equal(q.current.id, 0);
  for (const obj of [q, q.tracks, q.order, q.visited]) assert.ok(Object.isFrozen(obj));
  assert.throws(() => q.order.push(8), TypeError);
  assert.throws(() => q.cursor = 8, TypeError);
  for (const index of [-1, 5, 1.5, NaN, true, "0"]) assert.throws(() => startLocalQueue(t, index));
  for (const input of [[], [null], Array(2), [1], tracks(10001)]) assert.throws(() => startLocalQueue(input, 0));
  assert.throws(() => startLocalQueue(t, 0, { repeat: "bad" }));
  assert.throws(() => q.withModes(1, "off"));
  for (const draw of [1, -1, NaN, Infinity, "0"]) {
    assert.throws(() => startLocalQueue(t, 0, { shuffle: true, random: () => draw }));
  }
  assert.equal(startLocalQueue(tracks(10000), 9999).current.id, 9999);
  // Deterministic varied random walks; prior snapshots must remain intact.
  let seed = 426;
  const random = () => ((seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) / 2 ** 32);
  let transitions = 0;
  for (let i = 0; i < 250; i++) {
    const n = 1 + Math.floor(random() * 32);
    const items = tracks(n);
    let q = startLocalQueue(items, Math.floor(random() * n));
    for (let j = 0; j < 80; j++) {
      const before = JSON.stringify(snapshot(q));
      const old = q;
      const op = Math.floor(random() * 4);
      const next = op === 0 ? q.previous() : op === 1 ? q.next() : op === 2
        ? q.next({ automatic: true }) : q.withModes(random() < .5, ["off", "one", "all"][Math.floor(random() * 3)], random);
      assert.equal(JSON.stringify(snapshot(old)), before);
      transitions++;
      if (next === null) q = startLocalQueue(items, Math.floor(random() * n));
      else {
        q = next;
        assert.equal(q.order.length, n);
        assert.equal(new Set(q.order).size, n);
        assert.ok(q.order.every((v) => Number.isInteger(v) && v >= 0 && v < n));
        assert.ok(q.visited.includes(q.order[q.cursor]));
        assert.equal(q.current, items[q.order[q.cursor]]);
        if (op === 3) assert.equal(q.current, old.current);
        if (op === 2 && old.repeat === "one") assert.equal(q, old);
      }
    }
  }
  console.log(`QUEUE_INVARIANTS=PASS TRANSITIONS=${transitions}`);
  console.log("BEHAVIOR_GATE=PASS");
}
