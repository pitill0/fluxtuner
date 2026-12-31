/* SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC */
import assert from "node:assert/strict";
import { test, after } from "node:test";
import { mkdtemp, copyFile, writeFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const tmp = await mkdtemp(join(tmpdir(), "podcast-api-"));
try {
  for (const name of ["podcast-api.js", "api.js"]) {
    await copyFile(new URL(`../fluxtuner/web/static/js/${name}`, import.meta.url), join(tmp, name));
  }
  await writeFile(join(tmp, "package.json"), '{"type":"module"}');
} catch (error) { await rm(tmp, {recursive: true, force: true}); throw error; }
after(() => rm(tmp, {recursive: true, force: true}));
const {createPodcastApi, createPodcastEventChannel, createPodcastStartGate} = await import(pathToFileURL(join(tmp, "podcast-api.js")));
const {createApiFetch} = await import(pathToFileURL(join(tmp, "api.js")));
const TOKEN = "a".repeat(32), TOKEN2 = "b".repeat(32), RECEIPT = "c".repeat(43);
const play = (episode_id = 1, token = TOKEN) => ({episode_id, token, sequence: 0,
  title: "[b]<script>literal</script>", url: "https://example.org/p.mp3", resume: 90});
const response = (value, status = 200) => ({ok: status >= 200 && status < 300, status, json: async () => value});
const sample = {position: 120, duration: 200, seekable: true};
const reply = (event, patch = {}) => ({sequence: event.sequence, replayed: false,
  closed: ["stop", "ended", "interrupted"].includes(event.kind), completed: false,
  position: 90, seek_to: event.kind === "seek" ? event.target : null, ...patch});
const defer = () => { let resolve, reject; const promise = new Promise((a,b) => {resolve=a; reject=b;}); return {promise,resolve,reject}; };
const tick = () => new Promise(resolve => setImmediate(resolve));
function transport(fn, profile = null) {
  let generation = 1;
  const calls = [];
  const api = createPodcastApi({profile, getSessionGeneration: () => generation, apiFetch: async (url, opts) => {
    const body = opts.body === undefined ? undefined : JSON.parse(opts.body);
    calls.push({url, method: opts.method, body, raw: opts.body, headers: opts.headers});
    return fn(url, body, opts, calls.length);
  }});
  return {api, calls, change: () => {generation += 1;}};
}
function channel(fn, {current = () => true, applySeek = () => "accepted"} = {}) {
  const t = transport((_url, event, _opts, n) => fn ? fn(event, n) : response(reply(event)));
  return {...t, channel: createPodcastEventChannel({api: t.api, playback: play(), isCurrent: current, applySeek})};
}

test("all nine HTTP methods use exact paths, bodies and scoped profile", async () => {
  const {api,calls} = transport((url, body) => url.includes("/play") && !url.includes("/events") ? response(play(2)) :
    url.includes("/events") ? response(reply(body)) : response({ok:true}), "test & español");
  await api.subscriptions(20,40); await api.episodes(3,10,0); await api.preview("https://example.org/feed");
  await api.follow(RECEIPT); await api.refresh(3); await api.unfollow(3,true); await api.listened(2,false);
  const p = await api.play(2,true); assert.equal(p.title, play(2).title); assert(Object.isFrozen(p));
  await api.event(TOKEN,{sequence:1,kind:"ready",...sample});
  assert.deepEqual(calls.map(c=>[c.method,c.url.split("?")[0],c.body]), [
    ["GET","/api/podcasts/subscriptions",undefined], ["GET","/api/podcasts/subscriptions/3/episodes",undefined],
    ["POST","/api/podcasts/preview",{url:"https://example.org/feed"}], ["POST","/api/podcasts/subscriptions",{receipt:RECEIPT}],
    ["POST","/api/podcasts/subscriptions/3/refresh",{}], ["DELETE","/api/podcasts/subscriptions/3",{confirmed:true}],
    ["POST","/api/podcasts/episodes/2/listened",{listened:false}], ["POST","/api/podcasts/episodes/2/play",{restart:true}],
    ["POST",`/api/podcasts/playback/${TOKEN}/events`,{sequence:1,kind:"ready",...sample}],
  ]);
  for (const c of calls) {
    assert.equal(new URL(c.url,"https://local.test").searchParams.get("profile"),"test & español");
    if (c.method !== "GET") assert.equal(c.headers["Content-Type"],"application/json");
  }
  assert.equal(new URL(calls[0].url,"https://local.test").searchParams.get("offset"),"40");
});
test("reuse existing apiFetch CSRF and unauthorized behavior", async () => {
  const original = globalThis.fetch;
  const calls=[]; let unauthorized=0;
  try {
    globalThis.fetch = async (url, opts) => { calls.push({url,opts}); return response({},401); };
    const apiFetch = createApiFetch({getCsrfToken:()=>"test-csrf",getSessionGeneration:()=>1,onUnauthorized:()=>unauthorized++});
    const api = createPodcastApi({apiFetch,getSessionGeneration:()=>1});
    await assert.rejects(api.follow(RECEIPT), {code:"http",status:401});
    assert.equal(calls[0].opts.headers["X-FluxTuner-CSRF"],"test-csrf");
    assert.equal(unauthorized,1); assert.equal(calls.length,1);
  } finally { globalThis.fetch=original; }
});
test("invalid input is rejected without transport", async () => {
  const {api,calls} = transport(()=>response({}));
  assert.throws(()=>api.episodes("1"),{code:"invalid"});
  assert.throws(()=>api.subscriptions(201),{code:"invalid"});
  assert.throws(()=>api.follow("invalid"),{code:"invalid"});
  assert.throws(()=>api.unfollow(1,false),{code:"invalid"});
  assert.throws(()=>api.listened(1,"true"),{code:"invalid"});
  await assert.rejects(api.play(0),{code:"invalid"});
  await assert.rejects(api.event("bad",{sequence:1,kind:"sample"}),{code:"invalid"});
  assert.equal(calls.length,0);
});
test("play never retries an uncertain response and rejects unsafe media URL", async () => {
  const t = transport(()=>{throw Error("secret feed URL");});
  await assert.rejects(t.api.play(1),{code:"transport",message:"Podcast request transport."});
  assert.equal(t.calls.length,1);
  for (const url of ["http://example.org/p.mp3","https://user:pass@example.org/p.mp3","file:///tmp/x"]) {
    const t = transport(()=>response({...play(),url}));
    await assert.rejects(t.api.play(1),{code:"protocol"}); assert.equal(t.calls.length,1);
  }
});
test("login replacement invalidates pending result and old API before send", async () => {
  const wait=defer(); const t=transport(()=>wait.promise);
  const p=t.api.play(1); t.change(); wait.resolve(response(play()));
  await assert.rejects(p,{code:"stale"}); await assert.rejects(t.api.subscriptions(),{code:"stale"});
  assert.equal(t.calls.length,1);
});
test("one ambiguous retry sends byte-identical body; resume applied once", async () => {
  const effects=[];
  const t=channel((e,n)=>{if(n===1)throw Error("lost response");return response(reply(e,{seek_to:90,replayed:true}));},
    {applySeek:(target,kind)=>{effects.push([target,kind]);return "accepted";}});
  const result=await t.channel.observe("ready",sample);
  assert.equal(result.seekOutcome,"accepted"); assert.equal(t.calls.length,2);
  assert.equal(t.calls[0].raw,t.calls[1].raw); assert.deepEqual(effects,[[90,"resume"]]);
});
test("ambiguous malformed response retries once, never an HTTP conflict", async () => {
  const t=channel((e,n)=>response(n===1?{sequence:999}:reply(e)));
  await t.channel.observe("sample",sample); assert.equal(t.calls.length,2);
  const c=channel(()=>response({detail:"secret"},409));
  await assert.rejects(c.channel.observe("sample",sample),{code:"http",status:409});
  await assert.rejects(c.channel.finish(),{code:"http",status:409}); assert.equal(c.calls.length,1);
});
test("5xx retries exactly once and unreconciled stream fails closed", async () => {
  const t=channel(()=>response({},503));
  await assert.rejects(t.channel.observe("ready",sample),{code:"http",status:503});
  assert(t.channel.isFaulted()); await assert.rejects(t.channel.observe("sample",sample),{code:"http"});
  assert.equal(t.calls.length,2); assert.equal(t.calls[0].raw,t.calls[1].raw);
});
test("one sample outstanding; pause and seek are serialized with no gaps", async () => {
  const wait=defer(), effects=[];
  const t=channel((e,n)=>n===1?wait.promise:response(reply(e)),{applySeek:(v,k)=>{effects.push([v,k]);return "accepted";}});
  const a=t.channel.observe("sample",sample), b=t.channel.observe("sample",{...sample,position:130});
  assert.equal(a,b); const pause=t.channel.observe("pause",sample); const seek=t.channel.seek(40);
  assert.equal(await t.channel.seek(50),null);
  await tick(); assert.equal(t.calls.length,1); wait.resolve(response(reply(t.calls[0].body)));
  await Promise.all([a,pause,seek]);
  assert.deepEqual(t.calls.map(c=>[c.body.sequence,c.body.kind]),[[1,"sample"],[2,"pause"],[3,"seek"],[4,"seek_result"]]);
  assert.equal(t.calls[3].body.command_sequence,3); assert.equal(t.calls[3].body.outcome,"accepted");
  assert.deepEqual(effects,[[40,"manual"]]);
});
test("manual seek uncertain acknowledgement is not an observed position", async () => {
  const t=channel(null,{applySeek:()=>{throw Error("device");}});
  await t.channel.seek(40); await t.channel.observe("sample",{position:12,duration:200,seekable:true});
  assert.deepEqual(t.calls.map(c=>c.body),[{sequence:1,kind:"seek",target:40},
    {sequence:2,kind:"seek_result",command_sequence:1,outcome:"uncertain"},
    {sequence:3,kind:"sample",position:12,duration:200,seekable:true}]);
});
test("source replacement while resume is pending never mutates new source", async () => {
  let current=true, effects=0; const wait=defer();
  const t=channel((e,n)=>n===1?wait.promise:response(reply(e)),{current:()=>current,applySeek:()=>{effects++;return "accepted";}});
  const ready=t.channel.observe("ready",sample); await tick(); current=false;
  const stop=t.channel.finish("stop",sample); wait.resolve(response(reply(t.calls[0].body,{seek_to:90})));
  assert.equal((await ready).seekOutcome,"rejected"); await stop;
  assert.equal(effects,0); assert.deepEqual(t.calls.map(c=>c.body.kind),["ready","stop"]);
  assert.equal(await t.channel.observe("sample",sample),null); assert.equal(t.channel.finish(),stop);
});
test("terminal while manual seek pending acknowledges rejected before closing", async () => {
  const wait=defer(); let effects=0;
  const t=channel((e,n)=>n===1?wait.promise:response(reply(e)),{applySeek:()=>{effects++;return "accepted";}});
  const seek=t.channel.seek(10); await tick(); const queued=t.channel.observe("pause",sample);
  const stop=t.channel.finish("stop",sample); wait.resolve(response(reply(t.calls[0].body)));
  await seek; assert.equal(await queued,null); await stop;
  assert.equal(effects,0); assert.deepEqual(t.calls.map(c=>c.body.kind),["seek","seek_result","stop"]);
  assert.equal(t.calls[1].body.outcome,"rejected");
});
test("unknown or invalid telemetry sent as unknown, never false completion", async () => {
  const t=channel(); await t.channel.observe("ready",{position:NaN,duration:Infinity,seekable:true});
  await t.channel.finish("ended",{position:20,duration:undefined,seekable:true});
  assert.deepEqual(t.calls[0].body,{sequence:1,kind:"ready",position:null,duration:null,seekable:false});
  assert.deepEqual(t.calls[1].body,{sequence:2,kind:"ended",position:20,duration:null,seekable:false});
  assert.equal((await t.channel.finish()).completed,false);
});
test("new login prevents retry, seek application and terminal write", async () => {
  const wait=defer(); let effects=0;
  const t=channel(()=>wait.promise,{applySeek:()=>{effects++;return "accepted";}});
  const p=t.channel.observe("ready",sample); await tick(); t.change(); wait.resolve(response(reply(t.calls[0].body,{seek_to:90})));
  await assert.rejects(p,{code:"stale"}); await assert.rejects(t.channel.finish(),{code:"stale"});
  assert.equal(effects,0); assert.equal(t.calls.length,1);
});
test("late successful probe closes its own token before latest start", async () => {
  const wait=defer(), accepted=[];
  const t=transport((url,e)=>url.includes("/1/play")?wait.promise:url.includes("/3/play")?response(play(3,TOKEN2)):response(reply(e)));
  const gate=createPodcastStartGate({api:t.api,accept:p=>{accepted.push(p.episode_id);return true;}});
  const first=gate.start(1); const middle=gate.start(2); const latest=gate.start(3);
  assert.deepEqual(await middle,{status:"superseded",cleanup:"not-needed"});
  assert.equal(t.calls.length,1); wait.resolve(response(play()));
  assert.deepEqual(await first,{status:"superseded",cleanup:"confirmed"});
  assert.deepEqual(await latest,{status:"accepted"}); assert.deepEqual(accepted,[3]);
  assert.equal(t.calls[1].url,`/api/podcasts/playback/${TOKEN}/events`);
  assert.deepEqual(t.calls[1].body,{sequence:1,kind:"stop",position:null,duration:null,seekable:false});
  assert.equal(t.calls[2].url,"/api/podcasts/episodes/3/play");
});
test("radio/local/stop invalidation rejects late media attachment", async () => {
  const wait=defer(); let attached=0;
  const t=transport((url,e)=>url.endsWith("/play")?wait.promise:response(reply(e)));
  const gate=createPodcastStartGate({api:t.api,accept:()=>{attached++;return true;}});
  const pending=gate.start(1); gate.invalidate(); wait.resolve(response(play()));
  assert.deepEqual(await pending,{status:"superseded",cleanup:"confirmed"}); assert.equal(attached,0);
  assert.equal(t.calls.length,2); assert.equal(gate.isBusy(),false);
});
test("cleanup uncertainty explicit, never attaches obsolete token", async () => {
  const wait=defer(); let attached=0;
  const t=transport((url)=>url.endsWith("/play")?wait.promise:response({},503));
  const gate=createPodcastStartGate({api:t.api,accept:()=>{attached++;return true;}});
  const p=gate.start(1); gate.invalidate(); wait.resolve(response(play()));
  assert.deepEqual(await p,{status:"superseded",cleanup:"unconfirmed"}); assert.equal(attached,0); assert.equal(t.calls.length,3);
});
test("replaced login never attaches or sends cleanup under new credentials", async () => {
  const wait=defer(); let attached=0;
  const t=transport(()=>wait.promise);
  const gate=createPodcastStartGate({api:t.api,accept:()=>{attached++;return true;}});
  const p=gate.start(1); t.change(); wait.resolve(response(play()));
  await assert.rejects(p,{code:"stale"}); assert.equal(attached,0); assert.equal(t.calls.length,1);
});


test("observation queued before seek mutation cannot overwrite a later position", async () => {
  const wait=defer();
  const t=channel((e,n)=>n===1?wait.promise:response(reply(e)));
  const seek=t.channel.seek(40); await tick();
  const obsolete=t.channel.observe("sample",{...sample,position:120});
  wait.resolve(response(reply(t.calls[0].body))); await seek;
  assert.equal(await obsolete,null);
  await t.channel.observe("sample",{...sample,position:41});
  assert.deepEqual(t.calls.map(c=>[c.body.sequence,c.body.kind]),[[1,"seek"],[2,"seek_result"],[3,"sample"]]);
  assert.equal(t.calls[2].body.position,41);
});
test("request deadline aborts transport; exact event retries remain bounded", async () => {
  let calls=0;
  const api=createPodcastApi({getSessionGeneration:()=>1,requestTimeoutMs:5,apiFetch:(_url,{signal})=>{
    calls++;
    return new Promise((_resolve,reject)=>signal.addEventListener("abort",()=>reject(Error("aborted")),{once:true}));
  }});
  await assert.rejects(api.event(TOKEN,{sequence:1,kind:"ready",...sample}),{code:"transport"});
  assert.equal(calls,2);
});

test("discovery uses scoped GET and POST without query terms in URL", async () => {
  const hit = {provider:"apple", title:"Example", author:"Author", feed_url:"https://example.org/rss?a=1"};
  const t = transport(url=>response(url.includes("/providers") ? {providers:["apple"]} : {hits:[hit],status:"ok",filtered_count:0}), "profile");
  assert.deepEqual(await t.api.discoveryProviders(),["apple"]);
  assert.deepEqual((await t.api.discover("apple"," linux ","es")).hits,[hit]);
  assert.deepEqual(t.calls.map(c=>[c.method,c.url,c.body]), [
    ["GET","/api/podcasts/discovery/providers?profile=profile",undefined],
    ["POST","/api/podcasts/discovery/search?profile=profile",{provider:"apple",query:"linux",country:"ES",limit:20}]
  ]);
});
test("discovery rejects malformed results and distinguishes provider failure", async () => {
  const base={hits:[],status:"rate_limited",filtered_count:0};
  const t=transport(()=>response(base));
  assert.deepEqual(await t.api.discover("apple","linux","ES"),base);
  for(const hit of [
    {provider:"other",title:"A",author:"",feed_url:"https://example.org/rss"},
    {provider:"apple",title:"A",author:"",feed_url:"http://example.org/rss"},
    {provider:"apple",title:"A",author:"",feed_url:"https://user:pass@example.org/rss"}
  ]) {
    const bad=transport(()=>response({status:"ok",filtered_count:0,hits:[hit]}));
    await assert.rejects(bad.api.discover("apple","linux","ES"),{code:"protocol"});
    assert.equal(bad.calls.length,1);
  }
  const bad=transport(()=>response({providers:["apple","apple"]}));
  await assert.rejects(bad.api.discoveryProviders(),{code:"protocol"});
});
test("catalog invalid input and stale responses do not leak across login", async () => {
  const p=defer(),t=transport(()=>p.promise);
  await assert.rejects(t.api.discover("apple","x","ES"),{code:"invalid"});
  await assert.rejects(t.api.discover("apple","linux","ESP"),{code:"invalid"});
  assert.equal(t.calls.length,0);
  const search=t.api.discover("apple","linux","ES"); t.change();p.resolve(response({hits:[],status:"ok",filtered_count:0}));
  await assert.rejects(search,{code:"stale"});
  assert.equal(t.calls.length,1);
});

test("only exact preview conflict is classified, never raw server text", async () => {
  const t = transport(() => response({detail:"Podcast is already followed."},409));
  await assert.rejects(t.api.preview("https://example.org/feed"),{code:"already_followed",status:409});
  await assert.rejects(t.api.follow(RECEIPT),{code:"http",status:409});
  const other = transport(() => response({detail:"private feed URL"},409));
  await assert.rejects(other.api.preview("https://example.org/feed"),{code:"http",status:409,message:"Podcast request http."});
});
