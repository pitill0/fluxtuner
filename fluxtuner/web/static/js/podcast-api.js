/* SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC */

// Browser transport only. SQLite and the shared Python core own progress,
// resume and completion policy. No audio element, polling timer or storage here.
const ROOT = "/api/podcasts";
const MAX_SECONDS = 30 * 86400;
const TERMINAL = new Set(["stop", "ended", "interrupted"]);
const OBSERVATIONS = new Set(["ready", "sample", "pause"]);
const OUTCOMES = new Set(["accepted", "uncertain", "rejected"]);

export class PodcastRequestError extends Error {
  constructor(code, status = 0) {
    super(`Podcast request ${code}.`);
    this.name = "PodcastRequestError";
    this.code = code;
    this.status = status;
  }
}

function requireValue(condition) {
  if (!condition) throw new PodcastRequestError("invalid");
}
function validId(value) { return Number.isSafeInteger(value) && value > 0; }
function id(value) { requireValue(validId(value)); return value; }
function token(value) {
  requireValue(typeof value === "string" && /^[a-f0-9]{32}$/.test(value));
  return value;
}
function seconds(value) {
  return typeof value === "number" && Number.isFinite(value) && value >= 0 && value <= MAX_SECONDS;
}
function measurement(value = {}) {
  const duration = seconds(value?.duration) && value.duration > 0 ? value.duration : null;
  return {
    position: seconds(value?.position) ? value.position : null,
    duration,
    seekable: duration !== null && value?.seekable === true,
  };
}
function replyFor(reply, event) {
  if (!reply || reply.sequence !== event.sequence || typeof reply.replayed !== "boolean" ||
      typeof reply.closed !== "boolean" || reply.closed !== TERMINAL.has(event.kind) ||
      typeof reply.completed !== "boolean" || (reply.completed && event.kind !== "ended") ||
      !seconds(reply.position) || !(reply.seek_to === null || seconds(reply.seek_to)) ||
      (reply.seek_to !== null && !["ready", "sample", "seek"].includes(event.kind)) ||
      (event.kind === "seek" && reply.seek_to !== event.target)) {
    throw new PodcastRequestError("protocol");
  }
  return Object.freeze({sequence: reply.sequence, replayed: reply.replayed, closed: reply.closed,
    completed: reply.completed, position: reply.position, seek_to: reply.seek_to});
}

// Use the existing authenticated fetch (CSRF, activity and 401 handling).
// Bind each API object to one login generation and profile. A new login must
// construct a new API object. Never serialize the authentication cookie here.
export function createPodcastApi({apiFetch, getSessionGeneration, profile = null,
  requestTimeoutMs = 30000, networkTimeoutMs = 120000}) {
  requireValue(typeof apiFetch === "function" && typeof getSessionGeneration === "function");
  requireValue(profile === null || (typeof profile === "string" && profile.length > 0 && profile.length <= 80));
  requireValue(Number.isFinite(requestTimeoutMs) && requestTimeoutMs > 0 &&
    Number.isFinite(networkTimeoutMs) && networkTimeoutMs > 0);
  const generation = getSessionGeneration();
  const isCurrent = () => generation === getSessionGeneration();
  function checkScope() { if (!isCurrent()) throw new PodcastRequestError("stale"); }
  function path(suffix, query = {}) {
    const params = new URLSearchParams(query);
    if (profile !== null) params.set("profile", profile);
    return ROOT + suffix + (params.size ? `?${params}` : "");
  }
  async function request(suffix, method = "GET", body = undefined, query = {}, network = false) {
    checkScope();
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), network ? networkTimeoutMs : requestTimeoutMs);
    try {
      let response;
      try {
        response = await apiFetch(path(suffix, query), {method, signal: controller.signal,
          ...(body === undefined ? {} : {headers: {"Content-Type": "application/json"}, body})});
      } catch {
        checkScope();
        throw new PodcastRequestError("transport");
      }
      checkScope();
      // Do not surface arbitrary upstream details, feed URLs or token-bearing paths.
      if (!response.ok) {
        // Only classify the exact allowlisted local API conflict; never expose
        // arbitrary error text, upstream payloads or feed URLs in the UI.
        if (suffix === "/preview" && response.status === 409) {
          let conflict;
          try { conflict = await response.json(); } catch { /* generic conflict */ }
          checkScope();
          if (conflict?.detail === "Podcast is already followed.") throw new PodcastRequestError("already_followed", 409);
        }
        throw new PodcastRequestError("http", response.status);
      }
      let value;
      try { value = await response.json(); }
      catch { checkScope(); throw new PodcastRequestError("protocol"); }
      checkScope();
      if (!value || typeof value !== "object" || Array.isArray(value)) throw new PodcastRequestError("protocol");
      return value;
    } finally { clearTimeout(timer); }
  }
  const post = (suffix, body, network = false) => request(suffix, "POST", JSON.stringify(body), {}, network);
  function page(limit = 100, offset = 0) {
    requireValue(Number.isInteger(limit) && limit >= 1 && limit <= 200 &&
      Number.isInteger(offset) && offset >= 0 && offset <= 2 ** 31 - 1);
    return {limit: String(limit), offset: String(offset)};
  }
  async function play(episodeId, restart = false) {
    requireValue(typeof restart === "boolean");
    const result = await post(`/episodes/${id(episodeId)}/play`, {restart}, true);
    let url;
    try { url = new URL(result.url); } catch { throw new PodcastRequestError("protocol"); }
    if (typeof result.url !== "string" || url.protocol !== "https:" || url.username || url.password ||
        result.episode_id !== episodeId || result.sequence !== 0 || typeof result.title !== "string" ||
        !(result.resume === null || seconds(result.resume)) ||
        typeof result.token !== "string" || !/^[a-f0-9]{32}$/.test(result.token)) {
      throw new PodcastRequestError("protocol");
    }
    return Object.freeze({episode_id: episodeId, token: result.token, sequence: 0,
      title: result.title, url: result.url, resume: result.resume});
  }
  async function event(sessionToken, payload) {
    const suffix = `/playback/${token(sessionToken)}/events`;
    requireValue(validId(payload?.sequence) && typeof payload.kind === "string");
    // Freeze the exact bytes for the one permitted ambiguous-response retry.
    const body = JSON.stringify(payload);
    const expected = JSON.parse(body);
    for (let attempt = 0; ; attempt += 1) {
      try { return replyFor(await request(suffix, "POST", body), expected); }
      catch (error) {
        const ambiguous = error instanceof PodcastRequestError &&
          (["transport", "protocol"].includes(error.code) || (error.code === "http" && error.status >= 500));
        if (attempt || !ambiguous || !isCurrent()) throw error;
      }
    }
  }
  const providerId = value => typeof value === "string" && /^[a-z][a-z0-9_-]{0,31}$/.test(value);
  async function discoveryProviders() {
    const result = await request("/discovery/providers");
    if (!Array.isArray(result.providers) || result.providers.length > 20 ||
        !result.providers.every(providerId) || new Set(result.providers).size !== result.providers.length) {
      throw new PodcastRequestError("protocol");
    }
    return result.providers;
  }
  async function discover(provider, query, country, limit = 20) {
    requireValue(providerId(provider) && typeof query === "string" && query.trim().length >= 2 &&
      Array.from(query).length <= 120 && typeof country === "string" && /^[A-Za-z]{2}$/.test(country) &&
      Number.isInteger(limit) && limit >= 1 && limit <= 20);
    const result = await post("/discovery/search", {provider, query:query.trim(), country:country.toUpperCase(), limit}, true);
    if (!["ok","disabled","rate_limited","unavailable","invalid_response"].includes(result.status) ||
        !Number.isSafeInteger(result.filtered_count) || result.filtered_count < 0 ||
        !Array.isArray(result.hits) || result.hits.length > limit ||
        (result.status !== "ok" && result.hits.length !== 0)) throw new PodcastRequestError("protocol");
    for (const hit of result.hits) {
      let url;
      try { url = new URL(hit?.feed_url); } catch { throw new PodcastRequestError("protocol"); }
      if (hit.provider !== provider || typeof hit.title !== "string" || !hit.title.trim() ||
          typeof hit.author !== "string" || typeof hit.feed_url !== "string" ||
          hit.feed_url.length > 4096 || url.protocol !== "https:" || url.username || url.password ||
          url.hash) throw new PodcastRequestError("protocol");
    }
    return result;
  }
  return Object.freeze({isCurrent, play, event, discoveryProviders, discover,
    subscriptions: (limit, offset) => request("/subscriptions", "GET", undefined, page(limit, offset)),
    episodes: (subscriptionId, limit, offset) => request(`/subscriptions/${id(subscriptionId)}/episodes`, "GET", undefined, page(limit, offset)),
    preview: url => {
      requireValue(typeof url === "string" && url.length > 0 && url.length <= 4096);
      return post("/preview", {url}, true);
    },
    follow: receipt => {
      requireValue(typeof receipt === "string" && /^[A-Za-z0-9_-]{43}$/.test(receipt));
      return post("/subscriptions", {receipt});
    },
    refresh: subscriptionId => post(`/subscriptions/${id(subscriptionId)}/refresh`, {}, true),
    unfollow: (subscriptionId, confirmed) => {
      requireValue(confirmed === true);
      return request(`/subscriptions/${id(subscriptionId)}`, "DELETE", JSON.stringify({confirmed}));
    },
    listened: (episodeId, listened) => {
      requireValue(typeof listened === "boolean");
      return post(`/episodes/${id(episodeId)}/listened`, {listened});
    },
  });
}

// Per playback token. The audio owner supplies observations and a synchronous
// seek callback guarded by its own source identity. The channel never decides
// completion, changes the media URL, or performs periodic work on its own.
export function createPodcastEventChannel({api, playback, isCurrent, applySeek}) {
  requireValue(api && typeof api.event === "function" && typeof api.isCurrent === "function" &&
    playback?.sequence === 0 && typeof isCurrent === "function" && typeof applySeek === "function");
  const sessionToken = token(playback.token);
  let sequence = 0, fault = null, closing = false, finishPromise = null;
  let observationEpoch = 0;
  let tail = Promise.resolve();
  const slots = new Map();
  const ownsMedia = () => !closing && api.isCurrent() && isCurrent();
  function enqueue(operation) {
    const result = tail.then(async () => {
      if (fault) throw fault;
      try { return await operation(); }
      catch (error) { fault = error; throw error; }
    });
    tail = result.catch(() => {});
    return result;
  }
  function send(kind, fields) {
    if (!api.isCurrent()) throw new PodcastRequestError("stale");
    if (!Number.isSafeInteger(sequence + 1)) throw new PodcastRequestError("sequence");
    const payload = Object.freeze({sequence: sequence + 1, kind, ...fields});
    return api.event(sessionToken, payload).then(reply => {
      const checked = replyFor(reply, payload);
      sequence = checked.sequence;
      return checked;
    });
  }
  function performSeek(target, kind) {
    if (!ownsMedia()) return "rejected";
    // Observations queued before a possible mutation are no longer fresh.
    observationEpoch += 1;
    try {
      const result = applySeek(target, kind);
      return OUTCOMES.has(result) ? result : "uncertain";
    } catch { return "uncertain"; }
  }
  // At most one ready/sample/pause/seek outstanding each, plus one terminal
  // event. The UI can request another observation after a slot is released.
  function slot(kind, operation) {
    if (slots.has(kind)) return slots.get(kind);
    const promise = enqueue(operation).finally(() => slots.delete(kind));
    slots.set(kind, promise);
    return promise;
  }
  function observe(kind, sample) {
    requireValue(OBSERVATIONS.has(kind));
    if (fault) return Promise.reject(fault);
    if (!ownsMedia()) return Promise.resolve(null);
    const fields = measurement(sample);
    const epoch = observationEpoch;
    return slot(kind, async () => {
      if (!ownsMedia() || epoch !== observationEpoch) return null;
      const reply = await send(kind, fields);
      if (reply.seek_to === null) return reply;
      // Resume command has already been consumed by the server. Never retry
      // the media mutation, even when the response was an exact replay.
      return Object.freeze({...reply, seekOutcome: performSeek(reply.seek_to, "resume")});
    });
  }
  function seek(target) {
    requireValue(seconds(target));
    if (fault) return Promise.reject(fault);
    if (!ownsMedia()) return Promise.resolve(null);
    if (slots.has("seek")) return Promise.resolve(null);
    return slot("seek", async () => {
      if (!ownsMedia()) return null;
      const command = await send("seek", {target});
      const outcome = performSeek(command.seek_to, "manual");
      const reply = await send("seek_result", {command_sequence: command.sequence, outcome});
      return Object.freeze({...reply, seekOutcome: outcome});
    });
  }
  function finish(kind = "stop", sample = null) {
    requireValue(TERMINAL.has(kind));
    if (finishPromise) return finishPromise;
    const fields = measurement(sample);
    closing = true;
    // Preserve the caller's last observation of this source. In-flight manual
    // seek acknowledgements finish before this event; queued normal work skips.
    finishPromise = enqueue(() => send(kind, fields));
    return finishPromise;
  }
  return Object.freeze({observe, seek, finish, isClosing: () => closing,
    isFaulted: () => fault !== null});
}

// Serialize probes without blocking radio/local controls. Only the latest
// pending intent may attach media. A late successful start is closed with its
// own token and no fabricated observation. A lost start response is not retried.
export function createPodcastStartGate({api, accept}) {
  requireValue(api && typeof api.play === "function" && typeof api.event === "function" &&
    typeof api.isCurrent === "function" && typeof accept === "function");
  let intent = 0, pending = null, running = false;
  function invalidate() {
    intent += 1;
    if (pending) { pending.resolve({status: "superseded", cleanup: "not-needed"}); pending = null; }
  }
  async function abandon(playback) {
    if (!api.isCurrent()) return "not-authorized";
    try {
      const event = {sequence: 1, kind: "stop", ...measurement()};
      replyFor(await api.event(playback.token, event), event);
      return "confirmed";
    } catch { return "unconfirmed"; }
  }
  async function drain() {
    if (running) return;
    running = true;
    try {
      while (pending) {
        const job = pending; pending = null;
        let playback;
        try {
          if (!api.isCurrent()) throw new PodcastRequestError("stale");
          playback = await api.play(job.episodeId, job.restart);
          if (job.intent !== intent || !api.isCurrent() || accept(playback) !== true) {
            job.resolve({status: "superseded", cleanup: await abandon(playback)});
          } else job.resolve({status: "accepted"});
        } catch (error) {
          if (playback) await abandon(playback);
          job.reject(error);
        }
      }
    } finally { running = false; }
  }
  function start(episodeId, restart = false) {
    id(episodeId); requireValue(typeof restart === "boolean");
    invalidate();
    return new Promise((resolve, reject) => {
      pending = {episodeId, restart, intent, resolve, reject};
      void drain();
    });
  }
  return Object.freeze({start, invalidate, isBusy: () => running || pending !== null});
}
