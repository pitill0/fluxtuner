/* SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC */
import assert from "node:assert/strict";
import { test, after } from "node:test";
import { mkdtemp, cp, writeFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const temp = await mkdtemp(join(tmpdir(), "podcast-player-"));
after(() => rm(temp, {recursive: true, force: true}));
await cp(new URL("../fluxtuner/web/static/js/", import.meta.url), join(temp, "js"), {recursive: true});
await writeFile(join(temp, "package.json"), '{"type":"module"}');
const load = name => import(pathToFileURL(join(temp, "js", name)));
const {createPlayerController} = await load("player.js");
const {createPlayerRuntime} = await load("player-runtime.js");
const {createMediaSessionController} = await load("media-session.js");
const {createLocalSourceState} = await load("local-source.js");
const {createPodcastEventChannel, createPodcastStartGate} = await load("podcast-api.js");
const tick = () => new Promise(resolve => setTimeout(resolve, 0));
const deferred = () => { let resolve, reject; const promise = new Promise((a,b) => {resolve=a; reject=b;}); return {promise,resolve,reject}; };
class Target {
  constructor() { this.listeners = new Map(); this.attrs = new Map(); this.dataset = {}; }
  addEventListener(name, fn, options = {}) { this.listeners.set(name, [...(this.listeners.get(name) || []), {fn, once:options.once}]); }
  removeEventListener(name, fn) { this.listeners.set(name, (this.listeners.get(name) || []).filter(x => x.fn !== fn)); }
  fire(name) { for (const {fn,once} of [...(this.listeners.get(name) || [])]) { if (once) this.removeEventListener(name,fn); fn({type:name}); } }
  getAttribute(name) { return this.attrs.get(name) || ""; }
  setAttribute(name,value) { this.attrs.set(name,String(value)); }
  removeAttribute(name) { this.attrs.delete(name); if(name === "title") this.title=""; }
}
class Audio extends Target {
  constructor() { super(); this.currentSrc=""; this.paused=true; this.ended=false; this.error=null; this.duration=120; this.currentTime=0; this.readyState=0; this.seeking=false; this.loads=0; this.plays=0; this.seekable={length:1,start:()=>0,end:()=>120}; }
  set src(value) { this.setAttribute("src",value); }
  get src() { return this.getAttribute("src"); }
  load() { this.loads++; this.currentSrc=this.src; this.readyState=0; this.ended=false; this.error=null; this.currentTime=0; this.paused=true; this.seeking=false; }
  pause() { this.paused=true; }
  async play() { this.plays++; if(this.nextPlay) { const result=this.nextPlay;this.nextPlay=null;await result; } this.currentSrc=this.src;this.readyState=2;this.paused=false;this.fire("play");queueMicrotask(()=>this.fire("playing")); }
}
const mediaUrl = "https://podcast.example/episode.mp3?private=SECRET";
function makePlayback(id, restart=false) {return {episode_id:id, token:id.toString(16).padStart(32,"0"), sequence:0, title:`<episode ${id}>`,url:mediaUrl,resume:restart?null:30};}
function fixture() {
  const audio=new Audio(), win=new Target(), doc=new Target();win.setTimeout=setTimeout;win.clearTimeout=clearTimeout;doc.visibilityState="visible";
  const title=new Target(),status=new Target(),toggle=new Target(),stop=new Target(),open=new Target();
  const handlers={},logs=[],history=[],metadata=[],requests=[],events=[],transport=[],progress=[];let clock=0,scope=true;
  const api={isCurrent:()=>scope,async play(id,restart){requests.push(id);return makePlayback(id,restart);},async event(token,event){events.push({token,...event});return {sequence:event.sequence,replayed:false,closed:["stop","ended","interrupted"].includes(event.kind),completed:event.kind==="ended",position:event.position??0,seek_to:event.kind==="seek"?event.target:null};}};
  Object.defineProperty(globalThis,"navigator",{value:{mediaSession:{setActionHandler(key,fn){handlers[key]=fn;}}},configurable:true});
  globalThis.window={location:{href:"https://local.example/"},MediaMetadata:true};globalThis.MediaMetadata=class{constructor(data){Object.assign(this,data);}};
  const runtime=createPlayerRuntime();
  const media=createMediaSessionController({getCurrentStation:runtime.getCurrentStation,getLocalTrack:runtime.getLocalTrack,getPodcast:runtime.getPodcast,resumePodcastPlayback:runtime.resumePodcastPlayback,resumeLocalPlayback:runtime.resumeLocalPlayback,pauseCurrentStationPlayback:runtime.pauseCurrentStationPlayback,startCurrentStationPlayback:runtime.startCurrentStationPlayback,stopPlayback:runtime.stopPlayback,logPlayerEvent:(...args)=>logs.push(args)});
  let counter=0;
  const controller=createPlayerController({audioNode:audio,playerBar:{dataset:{}},titleNode:title,statusNode:status,toggleButton:toggle,stopButton:stop,openLink:open,stationUrl:s=>s.url,logPlayerEvent:(...args)=>logs.push(args),mediaSessionController:media,metadataController:{clear(){},setStation(...args){metadata.push(args);},updatePlaybackState(...args){metadata.push(args);}},recordHistory:async s=>history.push(s),resetRecordedHistory(){},windowRef:win,documentRef:doc,createPodcastEventChannel,createPodcastStartGate,createLocalSourceState:options=>createLocalSourceState({...options,urlApi:{createObjectURL:()=>`blob:test/${++counter}`,revokeObjectURL(){}}}),onPodcastTransportChange:s=>transport.push(s),onPodcastProgress:s=>progress.push(s),now:()=>clock});
  runtime.attach(controller);controller.initialize();media.setupMediaSessionHandlers();
  return {audio,win,doc,title,status,toggle,stop,open,handlers,logs,history,metadata,requests,events,transport,progress,api,controller,runtime,advance(ms){clock+=ms;},invalidate(){scope=false;}};
}
const station={name:"Radio",url:"https://radio.example/live"};
const tracks=[{name:"track.mp3",path:"track.mp3",file:{}}];
async function start(f,id=1,restart=false) { assert.equal(await f.runtime.playPodcast(f.api,id,restart),true);await tick();assert.equal(f.controller.getPodcast().id,id); }
function kinds(f){return f.events.map(x=>x.kind);}

test("single source and media-session metadata; no radio history or URL in debug",async()=>{
  const f=fixture();await f.runtime.playStation(station);const previous=f.history.length;await start(f);assert.equal(f.runtime.getCurrentStation(),null);assert.equal(f.title.textContent,"<episode 1>");assert.equal(navigator.mediaSession.metadata.title,"<episode 1>");assert(f.open.hidden);assert(!f.toggle.disabled&&!f.stop.disabled);assert.equal(f.history.length,previous);assert(!JSON.stringify(f.controller.debugSnapshot()).includes("SECRET"));assert(!JSON.stringify(f.logs).includes("SECRET"));assert.deepEqual(kinds(f),["ready"]);await f.controller.stopPlayback();assert.equal(f.controller.getPodcast(),null);assert(!JSON.stringify(f.logs).includes("SECRET"));
});
test("pause and system resume preserve source and position without reload",async()=>{
  const f=fixture();await start(f);const loads=f.audio.loads;f.audio.currentTime=17;f.handlers.pause();await tick();assert(f.audio.paused);assert.equal(f.events.at(-1).position,17);f.handlers.play();await tick();assert(!f.audio.paused);assert.equal(f.audio.loads,loads);assert.equal(f.audio.currentTime,17);await f.controller.stopPlayback();
});
test("resume command and manual seek mutate only the current source",async()=>{
  const f=fixture();const original=f.api.event;f.api.event=async(t,e)=>{const reply=await original(t,e);if(e.kind==="ready")reply.seek_to=30;return reply;};await start(f);assert.equal(f.audio.currentTime,30);f.audio.fire("seeked");await tick();const episode=f.runtime.getPodcast();assert.equal(await f.controller.seekPodcast(episode,50),true);assert.equal(f.audio.currentTime,50);assert.equal(f.events.at(-1).kind,"seek_result");f.audio.fire("seeked");await tick();assert.equal(f.events.at(-1).position,50);assert.equal(await f.controller.seekPodcast({},20),false);await f.controller.stopPlayback();
});
test("checkpoint event cadence, visibility sample and no network reload",async()=>{
  const f=fixture();await start(f);f.audio.currentTime=10;f.audio.fire("timeupdate");await tick();assert.deepEqual(kinds(f),["ready"]);f.advance(10000);f.audio.fire("timeupdate");await tick();assert.deepEqual(kinds(f),["ready","sample"]);f.doc.visibilityState="hidden";f.doc.fire("visibilitychange");await tick();assert.equal(f.events.at(-1).kind,"sample");const loads=f.audio.loads;f.win.fire("offline");f.win.fire("online");assert.equal(f.audio.loads,loads);await f.controller.stopPlayback();
});
test("pending start cannot replace later radio or local intent",async()=>{
  for(const kind of ["radio","local","stop"]){const f=fixture();const wait=deferred();f.api.play=()=>wait.promise;const pending=f.runtime.playPodcast(f.api,1);await tick();if(kind==="radio")await f.runtime.playStation(station);else if(kind==="local")await f.runtime.playLocal(tracks,0);else f.controller.stopPlayback();wait.resolve(makePlayback(1));assert.equal(await pending,false);assert.equal(f.runtime.getPodcast(),null);assert.equal(f.events.at(-1).kind,"stop");assert.equal(f.events.at(-1).position,null);if(kind==="radio")assert.equal(f.runtime.getCurrentStation(),station);if(kind==="local")assert(f.runtime.hasLocalPlayback());f.controller.stopPlayback();}
});
test("old token final observation captured before replacing with local or radio",async()=>{
  for(const kind of ["local","radio"]){const f=fixture();await start(f);f.audio.currentTime=24;if(kind==="local")await f.runtime.playLocal(tracks,0);else await f.runtime.playStation(station);await tick();assert.equal(f.events.at(-1).kind,"stop");assert.equal(f.events.at(-1).position,24);assert.equal(f.runtime.getPodcast(),null);f.controller.stopPlayback();}
});
test("new podcast waits for old terminal event; latest intent wins",async()=>{
  const f=fixture();await start(f);const original=f.api.event;const wait=deferred();f.api.event=async(t,e)=>{if(e.kind==="stop")await wait.promise;return original(t,e);};const second=f.runtime.playPodcast(f.api,2);await tick();assert.deepEqual(f.requests,[1]);const third=f.runtime.playPodcast(f.api,3);await tick();assert.deepEqual(f.requests,[1]);wait.resolve();assert.equal(await second,false);assert.equal(await third,true);await tick();assert.deepEqual(f.requests,[1,3]);assert.equal(f.runtime.getPodcast().id,3);await f.controller.stopPlayback();
});
test("stale seek reply does not mutate replacement radio",async()=>{
  const f=fixture();await start(f);const original=f.api.event;const wait=deferred();f.api.event=async(t,e)=>{if(e.kind==="seek")await wait.promise;return original(t,e);};const seeking=f.controller.seekPodcast(f.runtime.getPodcast(),90);await tick();await f.runtime.playStation(station);wait.resolve();assert.equal(await seeking,false);await tick();assert.equal(f.audio.currentTime,0);assert.equal(f.runtime.getCurrentStation(),station);assert.equal(f.events.find(e=>e.kind==="seek_result").outcome,"rejected");f.controller.stopPlayback();
});
test("only actual EOF emits terminal ended; unknown position stays null",async()=>{
  const f=fixture();await start(f);f.audio.fire("ended");assert(f.runtime.getPodcast());f.audio.currentTime=120;f.audio.ended=true;f.audio.paused=true;f.audio.fire("ended");await tick();assert.equal(f.events.at(-1).kind,"ended");assert.equal(f.events.at(-1).position,120);assert.equal(f.runtime.getPodcast(),null);await start(f,2);f.audio.seeking=true;await f.controller.stopPlayback();assert.equal(f.events.at(-1).position,null);
});
test("auth replacement closes media locally without new-login writes",async()=>{
  const f=fixture();await start(f);const count=f.events.length;f.invalidate();f.controller.resetPodcastPlayback();await tick();assert.equal(f.runtime.getPodcast(),null);assert.equal(f.audio.src,"");assert.equal(f.events.length,count);
});
test("autoplay denial retains owned media for explicit resume",async()=>{
  const f=fixture();f.audio.nextPlay=Promise.reject(new DOMException("denied","NotAllowedError"));await start(f);assert.equal(f.controller.debugSnapshot().state,"paused");const loads=f.audio.loads;assert.equal(await f.controller.togglePlayback(),true);await tick();assert.equal(f.audio.loads,loads);assert(!f.audio.paused);await f.controller.stopPlayback();
});
test("failed probe preserves radio and event rejection stops podcast",async()=>{
  const f=fixture();await f.runtime.playStation(station);const original=f.api.play;f.api.play=async()=>{throw Error("probe failed");};await assert.rejects(f.runtime.playPodcast(f.api,1));assert.equal(f.runtime.getCurrentStation(),station);f.api.play=original;await start(f);const confirmed=f.progress.length;f.api.event=async()=>{throw Error("event rejected");};f.advance(10000);f.audio.fire("timeupdate");await tick();assert.equal(f.runtime.getPodcast(),null);assert.equal(f.controller.debugSnapshot().state,"error");assert.equal(f.audio.src,"");assert.equal(f.progress.length,confirmed);
});

test("explicit logout flushes actual position and blocks further podcast starts",async()=>{
  const f=fixture();await start(f);f.audio.currentTime=41;const original=f.api.event;const wait=deferred();f.api.event=async(t,e)=>{if(e.kind==="stop")await wait.promise;return original(t,e);};const closing=f.controller.preparePodcastLogout();assert.equal(f.runtime.getPodcast(),null);assert.equal(await f.runtime.playPodcast(f.api,2),false);wait.resolve();assert.equal(await closing,true);assert.equal(f.events.at(-1).position,41);assert.deepEqual(f.requests,[1]);f.controller.resetPodcastPlayback();await start(f,3);await f.controller.stopPlayback();
});

test("player publishes acknowledged observations and terminal progress without additional network",async()=>{
  const f=fixture();await start(f);const original=f.api.event;const wait=deferred();
  f.api.event=async(t,e)=>{if(e.kind==="sample")await wait.promise;return original(t,e);};
  f.audio.currentTime=41;f.advance(10000);f.audio.fire("timeupdate");await tick();assert(!f.progress.some(p=>p.position===41));
  wait.resolve();await tick();assert.deepEqual(f.progress.at(-1),{episodeId:1,position:41,completed:false});
  f.audio.currentTime=55;f.handlers.pause();await tick();assert.deepEqual(f.progress.at(-1),{episodeId:1,position:55,completed:false});
  f.audio.currentTime=120;f.audio.ended=true;f.audio.paused=true;f.audio.fire("ended");await tick();assert.deepEqual(f.progress.at(-1),{episodeId:1,position:120,completed:true});assert.deepEqual(kinds(f),["ready","sample","pause","ended"]);
});
test("stale login does not publish late progress",async()=>{
  const f=fixture();await start(f);const original=f.api.event;const wait=deferred();const n=f.progress.length;
  f.api.event=async(t,e)=>{if(e.kind==="sample")await wait.promise;return original(t,e);};
  f.audio.currentTime=70;f.advance(10000);f.audio.fire("timeupdate");await tick();f.invalidate();f.controller.resetPodcastPlayback();wait.resolve();await tick();assert.equal(f.progress.length,n);
});
