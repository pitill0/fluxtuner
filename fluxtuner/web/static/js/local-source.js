/* SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC */

import { startLocalQueue } from "./local-queue.js";

// Resource state owned by the existing player controller, not a second player.
// Calls are synchronous. detachSource must detach the old local source from
// audio before returning; it must not reenter this state object. The owner
// binds native events/play promises to the returned session identity and
// verifies the actual media state before consuming EOF. No timers or listeners.
export function createLocalSourceState({ detachSource, urlApi = URL }) {
  if (typeof detachSource !== "function" || typeof urlApi?.createObjectURL !== "function" ||
      typeof urlApi?.revokeObjectURL !== "function") {
    throw new TypeError("Local source owner and URL API required.");
  }
  let session = null;
  let queue = null;

  function matches(expected) { return session !== null && session === expected; }

  function replace(nextQueue) {
    // Validate/acquire the new resource first: a bad File must not stop the old
    // source. There may briefly be two URLs, but only one retained session.
    const track = nextQueue.current;
    const url = urlApi.createObjectURL(track.file);
    const nextSession = Object.freeze({ track, url });
    try {
      if (session) detachSource(session);
    } catch (error) {
      urlApi.revokeObjectURL(url);
      throw error;
    }
    const old = session;
    session = nextSession;
    queue = nextQueue;
    if (old) urlApi.revokeObjectURL(old.url);
    return nextSession;
  }

  function clear(expected = session) {
    if (!matches(expected)) return false;
    detachSource(expected);
    session = null;
    queue = null;
    urlApi.revokeObjectURL(expected.url);
    return true;
  }

  function start(tracks, index, modes) {
    return replace(startLocalQueue(tracks, index, modes));
  }

  function advance(expected, { automatic = false } = {}) {
    if (!matches(expected)) return { outcome: "stale" };
    const next = queue.next({ automatic });
    if (!next) {
      // A manual Next at the boundary is a no-op; only confirmed EOF consumes
      // the session. Repeat-one EOF still acquires a fresh identity and URL.
      if (!automatic) return { outcome: "boundary" };
      clear(expected);
      return { outcome: "ended" };
    }
    return { outcome: "advanced", session: replace(next) };
  }

  function previous(expected) {
    if (!matches(expected)) return { outcome: "stale" };
    return { outcome: "advanced", session: replace(queue.previous()) };
  }

  function setModes(expected, shuffle, repeat, random) {
    if (!matches(expected)) return false;
    queue = queue.withModes(shuffle, repeat, random);
    // Mode changes do not replace the media resource or invalidate its EOF.
    return true;
  }

  return Object.freeze({ start, advance, previous, setModes, clear, matches,
    getSession: () => session, getQueue: () => queue });
}
