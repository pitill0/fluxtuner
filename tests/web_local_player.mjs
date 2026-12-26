/* SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC */
import assert from "node:assert/strict";
import { mkdtemp, cp, writeFile, rm, readFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
const tmp = await mkdtemp(join(tmpdir(), "local-player-"));
try {
  await cp(new URL("../fluxtuner/web/static/js/", import.meta.url), join(tmp, "js"), { recursive: true });
  await writeFile(join(tmp, "package.json"), '{"type":"module"}');
  const load = name => import(pathToFileURL(join(tmp, "js", name)));
  const { createPlayerController } = await load("player.js");
  const { createDynamicPresentation } = await load("i18n-presentation.js");
  const { createI18n } = await load("i18n.js");
  const { mountLocalTransport } = await load("local-transport.js");
  const { createPlayerRuntime } = await load("player-runtime.js");
  const { createLocalSourceState } = await load("local-source.js");
  const { createMediaSessionController } = await load("media-session.js");
  class Target {
    constructor() { this.listeners = new Map(); this.attrs = new Map(); this.dataset = {}; }
    addEventListener(name, fn, options = {}) { this.listeners.set(name, [...(this.listeners.get(name) || []), {fn, once: options.once}]); }
    removeEventListener(name, fn) { this.listeners.set(name, (this.listeners.get(name) || []).filter(item => item.fn !== fn)); }
    fire(name) { for (const {fn, once} of [...(this.listeners.get(name) || [])]) { if (once) this.removeEventListener(name, fn); fn({type:name}); } }
    getAttribute(name) { return this.attrs.get(name) || ""; }
    setAttribute(name, value) { this.attrs.set(name, String(value)); }
    removeAttribute(name) { this.attrs.delete(name); if(name === "title") this.title = ""; }
  }
  class Audio extends Target {
    constructor() { super(); this.paused = true; this.currentSrc = ""; this.ended = false; this.error = null; this.currentTime = 0; this.duration = 20; this.loads = 0; this.plays = 0; this.selectionPending = false; }
    set src(value) { this.setAttribute("src", value); }
    get src() { return this.getAttribute("src"); }
    load() { this.loads++; if (!this.selectionPending) this.currentSrc = this.src; this.ended = false; this.error = null; this.currentTime = 0; this.paused = true; }
    pause() { this.paused = true; }
    play() { this.plays++; if (this.nextPlay) { const result = this.nextPlay; this.nextPlay = null; return result; } this.selectionPending = false; this.currentSrc = this.src; this.paused = false; this.fire("play"); queueMicrotask(() => this.fire("playing")); return Promise.resolve(); }
  }
  const audio = new Audio(), win = new Target(), doc = new Target();
  win.setTimeout = setTimeout; win.clearTimeout = clearTimeout;
  doc.visibilityState = "visible";
  const title = new Target(), status = new Target(), toggle = new Target(), stop = new Target(), open = new Target();
  const history = [], metadata = [], urls = new Set(), revoked = [], logs = [];
  let count = 0, state, transport;
  class Element extends Target {
    constructor(tag) { super(); this.tag = tag; this.children = []; this.ownerDocument = dom; }
    append(...children) { this.children.push(...children); }
  }
  const dom = { createElement: tag => new Element(tag) };
  const dock = new Element("aside");
  const presentation = createDynamicPresentation();
  const engine = createI18n({loader: async locale => JSON.parse(await readFile(new URL(`../fluxtuner/web/static/locales/${locale}.json`, import.meta.url), "utf8"))});
  const allNodes = node => [node, ...node.children.flatMap(allNodes)];
  await engine.setLocale("en");presentation.refresh({querySelectorAll:()=>allNodes(dock)},engine);
  const runtime = createPlayerRuntime();
  const handlers = {};
  Object.defineProperty(globalThis, "navigator", {value: {mediaSession: {setActionHandler(key, handler) {handlers[key] = handler;}}}, configurable:true});
  globalThis.window = {location:{href:"http://localhost/"}, MediaMetadata:true};
  globalThis.MediaMetadata = class {constructor(data) {Object.assign(this, data);}};
  const media = createMediaSessionController({getCurrentStation:runtime.getCurrentStation, getLocalTrack:runtime.getLocalTrack,
    resumeLocalPlayback:runtime.resumeLocalPlayback, pauseCurrentStationPlayback:runtime.pauseCurrentStationPlayback,
    startCurrentStationPlayback:runtime.startCurrentStationPlayback, stopPlayback:runtime.stopPlayback, logPlayerEvent(){}});
  const controller = createPlayerController({presentation, audioNode: audio, playerBar:new Target(), titleNode:title, statusNode:status, toggleButton:toggle,
    stopButton:stop, openLink:open, stationUrl:s=>s.url, logPlayerEvent:(...args)=>logs.push(args), mediaSessionController:media,
    metadataController:{clear(){metadata.push(["clear"]);},setStation(...args){metadata.push(["station", ...args]);},updatePlaybackState(...args){metadata.push(["state",...args]);}},
    recordHistory:async s=>history.push(s), resetRecordedHistory(){}, windowRef:win, documentRef:doc,
    onLocalTransportChange: value => transport?.render(value),
    createLocalSourceState:options => (state = createLocalSourceState({...options, urlApi:{
      createObjectURL(file){if(!file)throw Error("bad file");const url=`blob:test/${++count}`;urls.add(url);return url;},
      revokeObjectURL(url){assert.notEqual(audio.getAttribute("src"),url);assert(audio.paused);assert(urls.delete(url));revoked.push(url);}
    }}))});
  runtime.attach(controller);transport=mountLocalTransport(dock,{controller,presentation});controller.initialize();media.setupMediaSessionHandlers();
  const tracks = ["<img>.mp3", "second.mp3", "third.mp3"].map(name=>Object.freeze({name, path:name,file:{}}));
  const tick = () => new Promise(resolve=>setTimeout(resolve,0));
  const station = {name:"Radio", url:"http://localhost/radio.mp3"};
  await controller.playStation(station); assert.deepEqual(history,[station]); assert.equal(runtime.getCurrentStation(),station);
  await runtime.playLocal(tracks,0); assert.equal(runtime.getCurrentStation(),null);assert.equal(title.textContent,tracks[0].name);
  assert.equal(navigator.mediaSession.metadata.title,tracks[0].name); assert(open.hidden);assert(!toggle.disabled&&!stop.disabled);
  assert.equal(urls.size,1);const first = state.getSession(), before = audio.loads, metaBefore = metadata.length;
  audio.currentTime=2.5; await controller.togglePlayback();assert(audio.paused);assert.equal(state.getSession(),first);assert.equal(audio.currentTime,2.5);
  win.fire("offline");win.fire("online");doc.fire("visibilitychange");assert.equal(audio.loads,before);assert(audio.paused);
  handlers.play();await tick();assert(!audio.paused);assert.equal(audio.loads,before);assert.equal(audio.currentTime,2.5);
  handlers.pause();assert(audio.paused);await controller.togglePlayback();assert(!audio.paused);
  assert.equal(metadata.length,metaBefore);assert.deepEqual(history,[station]);assert(!JSON.stringify(controller.debugSnapshot()).includes("<img>"));
  assert(!JSON.stringify(controller.debugSnapshot()).includes(first.url));
  console.log("LOCAL_PLAYER_ISOLATION_PAUSE=PASS");
  audio.fire("ended");assert.equal(state.getSession(),first); // stale event without actual EOF
  audio.ended=true;audio.paused=true;audio.fire("ended");await tick();assert.equal(state.getSession().track,tracks[1]);assert.equal(urls.size,1);assert(revoked.includes(first.url));
  audio.fire("ended");assert.equal(state.getSession().track,tracks[1]);
  audio.ended=true;audio.paused=true;audio.fire("ended");await tick();assert.equal(state.getSession().track,tracks[2]);
  audio.ended=true;audio.paused=true;audio.fire("ended");await tick();assert.equal(urls.size,0);assert(!runtime.hasLocalPlayback());assert.equal(controller.debugSnapshot().state,"idle");
  console.log("LOCAL_PLAYER_EOF=PASS");
  const panel = dock.children[0], timeline = panel.children[0], slider = timeline.children[1];
  const [prev,next,shuffle,repeat] = panel.children[1].children;
  assert(panel.hidden);
  await runtime.playLocal(tracks,0); assert(!panel.hidden);assert(!slider.disabled);
  const transportFirst = state.getSession(), transportLoads = audio.loads;
  audio.duration=NaN;audio.fire("durationchange");assert(slider.disabled);assert.equal(controller.seekLocal(transportFirst,4),false);
  audio.duration=20;audio.fire("durationchange");assert(!slider.disabled);
  await controller.togglePlayback(); slider.value="8.5";slider.fire("input");assert.equal(audio.currentTime,8.5);assert(audio.paused);
  prev.fire("click");assert.equal(audio.currentTime,0);assert.equal(state.getSession(),transportFirst);assert.equal(audio.loads,transportLoads);
  assert.equal(controller.seekLocal(transportFirst,Infinity),false);assert.equal(controller.seekLocal(transportFirst,-10),true);assert.equal(audio.currentTime,0);
  shuffle.fire("click");assert.equal(shuffle.getAttribute("aria-pressed"),"true");assert.equal(state.getSession(),transportFirst);
  shuffle.fire("click");repeat.fire("click");repeat.fire("click");assert.equal(state.getQueue().repeat,"one");assert.equal(state.getSession(),transportFirst);assert.equal(audio.loads,transportLoads);
  assert.equal(controller.setLocalModes(transportFirst,false,"invalid"),false);
  await engine.setLocale("es");presentation.refresh({querySelectorAll:()=>allNodes(dock)},engine);assert.equal(repeat.textContent,"Repetir: una");assert.equal(state.getSession(),transportFirst);
  await engine.setLocale("en");presentation.refresh({querySelectorAll:()=>allNodes(dock)},engine);assert.equal(repeat.textContent,"Repeat: one");
  await controller.togglePlayback();audio.ended=true;audio.paused=true;audio.fire("ended");await tick();assert.equal(state.getSession().track,tracks[0]);assert.notEqual(state.getSession(),transportFirst);
  assert.equal(controller.seekLocal(transportFirst,4),false);
  slider.fire("pointerdown");next.fire("click");await tick();assert.equal(state.getSession().track,tracks[1]);slider.value="12";slider.fire("input");assert.equal(audio.currentTime,0);slider.fire("pointerup");
  prev.fire("click");await tick();assert.equal(state.getSession().track,tracks[0]);
  await runtime.playLocal(tracks,2);assert.equal(state.getQueue().repeat,"one");assert(next.disabled);
  repeat.fire("click");assert.equal(state.getQueue().repeat,"off");assert(next.disabled);
  repeat.fire("click");assert.equal(state.getQueue().repeat,"all");assert(!next.disabled);next.fire("click");await tick();assert.equal(state.getSession().track,tracks[0]);
  controller.stopPlayback();assert(panel.hidden);assert.equal(urls.size,0);
  await runtime.playLocal(tracks,0);assert.equal(state.getQueue().repeat,"all");controller.resetLocalPlayback();assert(panel.hidden);assert.equal(urls.size,0);
  await runtime.playLocal(tracks,0);assert.equal(state.getQueue().repeat,"off");controller.stopPlayback();
  console.log("LOCAL_TRANSPORT_CONTROLS=PASS");

  await runtime.playLocal(tracks,0);const preserved=state.getSession();assert.equal(await runtime.playLocal([{name:"bad"}],0),false);assert.equal(state.getSession(),preserved);
  await controller.playStation({url:""});assert.equal(state.getSession(),preserved);assert.equal(controller.debugSnapshot().state,"playing");
  await controller.playStation(station);assert.equal(urls.size,0);assert.equal(runtime.getCurrentStation(),station);assert.equal(history.length,2);
  assert.equal(navigator.mediaSession.metadata.title,"Radio");
  console.log("LOCAL_PLAYER_SOURCE_SWITCH=PASS");
  let resolveOld;audio.nextPlay=new Promise(resolve=>{resolveOld=resolve;});const pending=runtime.playLocal(tracks,0);
  await runtime.playLocal(tracks,1);resolveOld();assert.equal(await pending,false);assert.equal(state.getSession().track,tracks[1]);assert.equal(urls.size,1);
  let rejectOld;audio.nextPlay=new Promise((_,reject)=>{rejectOld=reject;});const pending2=runtime.playLocal(tracks,2);controller.stopPlayback();rejectOld(Error("replaced"));assert.equal(await pending2,false);assert.equal(urls.size,0);assert.equal(controller.debugSnapshot().state,"idle");
  // Named DOMExceptions are recoverable; a generic Error with the same message is not.
  for (const name of ["NotAllowedError", "AbortError"]) {
    await runtime.playLocal(tracks,0); await controller.togglePlayback();
    const session=state.getSession(), queue=state.getQueue(), loads=audio.loads;
    audio.currentTime=4.5; const plays=audio.plays;
    audio.nextPlay=Promise.reject(new DOMException("interrupted",name));
    assert.equal(await controller.togglePlayback(),false);
    assert.equal(controller.debugSnapshot().state,"paused"); assert(audio.paused);
    assert.equal(state.getSession(),session); assert.equal(state.getQueue(),queue);
    assert.equal(audio.currentTime,4.5); assert.equal(audio.loads,loads); assert.equal(urls.size,1);
    assert.equal(audio.plays,plays+1); assert(!toggle.disabled&&!panel.hidden);
    assert.equal(status.textContent,"Press Play to continue.");
    audio.fire("pause"); win.fire("online"); doc.fire("visibilitychange");
    assert.equal(status.textContent,"Press Play to continue."); assert.equal(audio.plays,plays+1);
    await engine.setLocale("es"); presentation.refresh({querySelectorAll:()=>[status,...allNodes(dock)]},engine);
    assert.equal(status.textContent,"Pulsa Reproducir para continuar.");
    await engine.setLocale("en"); presentation.refresh({querySelectorAll:()=>[status,...allNodes(dock)]},engine);
    assert.equal(await controller.togglePlayback(),true); assert(!audio.paused);
    assert.equal(audio.currentTime,4.5); assert.equal(audio.loads,loads);
    audio.nextPlay=Promise.reject(new DOMException("interrupted",name));
    audio.ended=true; audio.paused=true; audio.fire("ended"); await tick();
    assert.equal(state.getSession().track,tracks[1]); assert(audio.paused);
    assert.equal(controller.debugSnapshot().state,"paused"); assert.equal(urls.size,1);
    assert(revoked.includes(session.url)); const nextSession=state.getSession();
    assert.equal(await controller.togglePlayback(),true); assert.equal(state.getSession(),nextSession);
    assert(!audio.paused); controller.stopPlayback(); assert.equal(urls.size,0);
  }
  // Chromium retains the selected old URL across detach/load until resource selection.
  // Model that transient explicitly, including the rejected play before selection.
  for (const name of ["NotAllowedError", "AbortError"]) {
    await runtime.playLocal(tracks,0);
    const old = state.getSession(), plays = audio.plays;
    audio.selectionPending = true;
    audio.nextPlay = Promise.reject(new DOMException("interrupted",name));
    audio.ended=true; audio.paused=true; audio.fire("ended"); await tick();
    assert(runtime.hasLocalPlayback(), "immediate EOF rejection must retain next session");
    const pendingSelection = state.getSession();
    assert.equal(pendingSelection.track,tracks[1]);
    assert.equal(audio.currentSrc,old.url); assert.equal(audio.src,pendingSelection.url);
    assert(revoked.includes(old.url)); assert.equal(urls.size,1);
    assert.equal(controller.debugSnapshot().state,"paused"); assert(audio.paused);
    assert(!toggle.disabled&&!panel.hidden); assert(slider.disabled);
    assert.equal(controller.seekLocal(pendingSelection,5),false);
    audio.ended=true; audio.fire("ended"); audio.ended=false;
    audio.fire("pause"); win.fire("online"); doc.fire("visibilitychange"); await tick();
    assert.equal(state.getSession(),pendingSelection); assert.equal(audio.plays,plays+1);
    assert.equal(status.textContent,"Press Play to continue.");
    assert.equal(await controller.togglePlayback(),true);
    assert.equal(state.getSession(),pendingSelection); assert.equal(audio.currentSrc,pendingSelection.url);
    assert(!audio.paused&&!slider.disabled); assert.equal(urls.size,1);
    controller.stopPlayback(); assert.equal(urls.size,0);
  }
  console.log("LOCAL_PLAYER_EOF_IMMEDIATE_REJECTION=PASS");
  // Initial source selection can be pending (currentSrc empty) at policy refusal.
  const originalPlay=audio.play.bind(audio);
  audio.play=()=>{audio.currentSrc="";return Promise.reject(new DOMException("blocked","NotAllowedError"));};
  assert.equal(await runtime.playLocal(tracks,0),false); assert(runtime.hasLocalPlayback());
  assert.equal(controller.debugSnapshot().state,"paused"); assert(!toggle.disabled);
  audio.play=originalPlay; audio.currentSrc=audio.src;
  assert.equal(await controller.togglePlayback(),true); controller.stopPlayback();
  // A stale recoverable rejection must not pause a new source.
  let rejectStale; audio.nextPlay=new Promise((_,reject)=>{rejectStale=reject;});
  const stale=runtime.playLocal(tracks,0); await runtime.playLocal(tracks,1);
  rejectStale(new DOMException("replaced","AbortError")); assert.equal(await stale,false);
  assert.equal(state.getSession().track,tracks[1]); assert(!audio.paused); assert.equal(urls.size,1);
  controller.stopPlayback();
  // A policy-shaped error cannot hide a real media error or mismatched source.
  for (const corrupt of [true,false]) {
    audio.play=()=>{if(corrupt)audio.error={code:3};else audio.setAttribute("src","blob:wrong");return Promise.reject(new DOMException("blocked","NotAllowedError"));};
    assert.equal(await runtime.playLocal(tracks,0),false); assert.equal(urls.size,0);
    assert.equal(controller.debugSnapshot().state,"error");
  }
  audio.play=originalPlay;
  console.log("LOCAL_PLAYER_RECOVERABLE_REJECTION=PASS");
  audio.nextPlay=Promise.reject(Error("NotAllowedError"));assert.equal(await runtime.playLocal(tracks,0),false);assert.equal(urls.size,0);assert.equal(controller.debugSnapshot().state,"error");
  await runtime.playLocal(tracks,0);audio.error={code:3};audio.fire("error");assert.equal(urls.size,0);assert.equal(controller.debugSnapshot().state,"error");
  await runtime.playLocal(tracks,0);handlers.stop();assert.equal(urls.size,0);assert.equal(controller.debugSnapshot().state,"idle");
  // A radio play promise may resolve after a local source replaced it.
  let finishRadio;audio.nextPlay=new Promise(resolve=>{finishRadio=resolve;});const pendingRadio=controller.playStation(station);
  await runtime.playLocal(tracks,0);finishRadio();await pendingRadio;assert.equal(history.length,2);assert.equal(state.getSession().track,tracks[0]);
  let finishLocal;audio.nextPlay=new Promise(resolve=>{finishLocal=resolve;});const pendingLocal=runtime.playLocal(tracks,1);
  await controller.playStation(station);finishLocal();assert.equal(await pendingLocal,false);assert.equal(runtime.getCurrentStation(),station);assert.equal(urls.size,0);assert.equal(history.length,3);
  // Deterministically fire the local start deadline without a twelve-second wait.
  let deadline;win.setTimeout=(fn,ms)=>{if(ms===12000){deadline=fn;return 0;}return setTimeout(fn,ms);};
  audio.nextPlay=new Promise(()=>{});const timed=runtime.playLocal(tracks,0);assert(deadline);deadline();assert.equal(await timed,false);assert.equal(urls.size,0);assert.equal(controller.debugSnapshot().state,"error");
  console.log("LOCAL_PLAYER_STALE_AND_ERRORS=PASS");
} finally { await rm(tmp, {recursive:true,force:true}); }
