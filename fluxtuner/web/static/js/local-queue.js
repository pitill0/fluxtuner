/* SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC */

/* Pure local playback order. Track references belong to the library owner;
 * the queue freezes its own arrays, never reads or mutates a File, and does
 * not own URLs, audio, browser events, or persistence. Matches LocalQueue
 * in core/local_queue.py, including the actually visited prefix. */

const MAX_TRACKS = 10000;
const REPEAT_MODES = Object.freeze(["off", "all", "one"]);

function validateModes(shuffle, repeat) {
  if (typeof shuffle !== "boolean" || !REPEAT_MODES.includes(repeat)) {
    throw new TypeError("Invalid local queue modes.");
  }
}

function shuffleOrder(order, random) {
  if (typeof random !== "function") throw new TypeError("Invalid random source.");
  for (let i = order.length - 1; i > 0; i--) {
    const value = random();
    if (!Number.isFinite(value) || value < 0 || value >= 1) {
      throw new RangeError("Random draw must be in [0, 1).");
    }
    const j = Math.floor(value * (i + 1));
    [order[i], order[j]] = [order[j], order[i]];
  }
  return order;
}

class LocalQueue {
  constructor(tracks, order, cursor, shuffle, repeat, visited) {
    this.tracks = tracks;
    this.order = Object.freeze(order);
    this.cursor = cursor;
    this.shuffle = shuffle;
    this.repeat = repeat;
    this.visited = Object.freeze(visited);
    Object.freeze(this);
  }

  get current() {
    return this.tracks[this.order[this.cursor]];
  }

  next({ automatic = false } = {}) {
    if (automatic && this.repeat === "one") return this;
    if (this.cursor + 1 < this.order.length) {
      return this.#move(this.cursor + 1);
    }
    if (this.repeat === "all") {
      return new LocalQueue(this.tracks, this.order, 0, this.shuffle, this.repeat, [this.order[0]]);
    }
    return null;
  }

  previous() {
    return this.#move(Math.max(0, this.cursor - 1));
  }

  #move(cursor) {
    const visited = this.visited.includes(this.order[cursor])
      ? this.visited
      : [...this.visited, this.order[cursor]];
    return new LocalQueue(this.tracks, this.order, cursor, this.shuffle, this.repeat, visited);
  }

  withModes(shuffle, repeat, random = Math.random) {
    validateModes(shuffle, repeat);
    if (shuffle === this.shuffle) {
      return new LocalQueue(this.tracks, this.order, this.cursor, shuffle, repeat, this.visited);
    }
    const current = this.order[this.cursor];
    const visited = new Set(this.visited);
    visited.add(current);
    const prefix = this.order.filter((i) => visited.has(i) && i !== current);
    const remaining = this.order.filter((i) => !visited.has(i));
    if (shuffle) shuffleOrder(remaining, random);
    else remaining.sort((a, b) => a - b);
    return new LocalQueue(
      this.tracks, [...prefix, current, ...remaining], prefix.length, shuffle, repeat, [...visited],
    );
  }
}

export function startLocalQueue(tracks, index, {
  shuffle = false, repeat = "off", random = Math.random,
} = {}) {
  validateModes(shuffle, repeat);
  if (!Array.isArray(tracks) || tracks.length > MAX_TRACKS ||
      !Number.isInteger(index) || index < 0 || index >= tracks.length) {
    throw new RangeError("Invalid local track selection.");
  }
  // Copy membership, not the opaque objects (File references in the UI).
  const collection = Array.from(tracks);
  if (collection.some((track) => track === null || typeof track !== "object")) {
    throw new TypeError("Invalid local track reference.");
  }
  Object.freeze(collection);
  const order = Array.from({ length: collection.length }, (_, i) => i);
  if (shuffle) {
    order.splice(index, 1);
    shuffleOrder(order, random);
    order.unshift(index);
  }
  return new LocalQueue(collection, order, shuffle ? 0 : index, shuffle, repeat, [index]);
}
