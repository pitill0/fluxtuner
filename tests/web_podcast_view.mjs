/* SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC */
import assert from "node:assert/strict";
import {readFile,mkdtemp,cp,writeFile,rm} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {pathToFileURL} from "node:url";
import test from "node:test";
const dir = await mkdtemp(join(tmpdir(),"podcast-view-"));
const staticRoot = new URL("../fluxtuner/web/static/",import.meta.url);
await cp(new URL("js/",staticRoot),join(dir,"js"),{recursive:true});
await writeFile(join(dir,"package.json"),'{"type":"module"}');
const load = name => import(pathToFileURL(join(dir,"js",name)));
const {createAppState}=await load("app-state.js");
const {createPodcastView}=await load("podcast-view.js");
const {mountPodcastTransport}=await load("podcast-transport.js");
const {createDynamicPresentation}=await load("i18n-presentation.js");
const {createI18n}=await load("i18n.js");
const {createNavigationPresentation}=await load("navigation-presentation.js");
const {readNavigationUrl}=await load("browser-navigation.js");
const {createAuthController}=await load("auth.js");
class Node {
  constructor(tag,doc){Object.assign(this,{tag,ownerDocument:doc,children:[],events:{},attrs:{},textContent:"",value:"",hidden:false,disabled:false});}
  append(...nodes){this.children.push(...nodes);}
  replaceChildren(...nodes){this.children=nodes;}
  setAttribute(k,v){this.attrs[k]=v;}
  getAttribute(k){return this.attrs[k]??null;}
  removeAttribute(k){delete this.attrs[k];}
  toggleAttribute(k,enabled){if(enabled)this.setAttribute(k,"");else this.removeAttribute(k);}
  addEventListener(k,fn){this.events[k]=fn;}
  fire(k){this.events[k]?.({currentTarget:this,preventDefault(){}});}
}
const doc={createElement:tag=>new Node(tag,doc)};
const all=n=>[n,...n.children.flatMap(all)];
const tick=()=>new Promise(resolve=>setImmediate(resolve));
const deferred=()=>{let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve};};
function view(overrides={}, playOverride=null){
  const state=createAppState(), panel=doc.createElement("panel"), root=doc.createElement("root"), radio=doc.createElement("radio"), nav=doc.createElement("button");
  panel.append(radio,root);const calls=[];const presentation=createDynamicPresentation();
  let followed=true;
  const factory=()=>{const generation=state.getSessionGeneration();return {isCurrent:()=>generation===state.getSessionGeneration(),
    discoveryProviders:async()=>[],
    discover:async(provider,query,country,limit)=>{calls.push(["discover",provider,query,country,limit]);return {status:"ok",hits:[{provider,title:"<script> Catalog",author:"Author",feed_url:"https://example.test/discovered"}]};},
    subscriptions:async(limit,offset)=>{calls.push(["subscriptions",limit,offset]);return {subscriptions:followed?[{id:1,title:"<img> Podcast",stale:true}]:[],next_offset:null};},
    episodes:async(id,limit,offset)=>{calls.push(["episodes",id,limit,offset]);return {episodes:[{id:2,title:"<script> Episode",present:true,position_seconds:15,duration_seconds:100,listened:false}],next_offset:null};},
    preview:async url=>{calls.push(["preview",url]);return {title:"<img> Preview",receipt:"receipt",episode_count:1,unsupported_items:0,episodes:[{title:"<img> sample"}]};},
    follow:async receipt=>{calls.push(["follow",receipt]);followed=true;},refresh:async id=>calls.push(["refresh",id]),
    unfollow:async(id,confirmed)=>{calls.push(["unfollow",id,confirmed]);followed=false;},listened:async(id,value)=>calls.push(["listened",id,value]),...overrides};};
  const controller=createPodcastView({appState:state,searchPanel:panel,root,presentation,createApi:factory,playPodcast:async(api,id,restart)=>{assert(api.isCurrent());calls.push(["play",id,restart]);return playOverride ? playOverride() : true;}});
  const unbind=controller.bind();
  createNavigationPresentation({appState:state,root:{querySelector:s=>s==="[data-nav-podcasts]"?nav:null}}).bind();
  const find=f=>all(root).find(f), button=text=>find(n=>n.tag==="button"&&n.textContent===text);
  const login=async()=>{state.setCurrentUser({id:1});state.setCsrfToken("one");state.setCurrentView("podcasts");await tick();};
  return {state,root,panel,radio,nav,calls,presentation,find,button,login,unbind,updateProgress:controller.updateProgress,updateTransport:controller.updateTransport};
}
test("authenticated navigation and independent radio results",async()=>{
  const v=view();v.state.setCurrentView("podcasts");assert(v.root.hidden);assert.equal(v.calls.length,0);await v.login();assert(!v.root.hidden);assert.equal(v.nav.getAttribute("aria-current"),"page");assert.equal(v.panel.getAttribute("aria-labelledby"),"podcasts-title");assert(v.find(n=>n.textContent==="<img> Podcast"));v.radio.replaceChildren(doc.createElement("stale"));v.state.setCurrentView("favorites");assert(v.root.hidden);assert.equal(v.root.children.length,0);assert.equal(v.panel.getAttribute("aria-labelledby"),"search-title");assert.equal(readNavigationUrl("http://localhost/?view=podcasts").view,"podcasts");v.unbind();
});
test("preview exact receipt, explicit follow and cancel",async()=>{
  const v=view();await v.login();const input=v.find(n=>n.type==="url"), form=v.find(n=>n.tag==="form");input.value="https://example.test/rss";form.fire("submit");await tick();assert(v.find(n=>n.textContent==="<img> Preview"));input.value="https://example.test/other";input.fire("input");assert(!v.button("Follow"));form.fire("submit");await tick();v.button("Follow").fire("click");await tick();assert(v.calls.some(c=>c[0]==="follow"&&c[1]==="receipt"));assert.equal(input.value,"");v.unbind();
});
test("episode actions, refresh, confirmation before unfollow",async()=>{
  const v=view();await v.login();v.button("Episodes").fire("click");await tick();assert(v.find(n=>n.textContent==="<script> Episode"));assert(v.find(n=>n.textContent==="0:15 / 1:40"));v.button("Play / resume").fire("click");await tick();v.button("Play from start").fire("click");await tick();v.button("Mark listened").fire("click");await tick();v.button("Reload episodes").fire("click");await tick();v.button("Check updates").fire("click");await tick();v.button("Unfollow").fire("click");assert(!v.calls.some(c=>c[0]==="unfollow"));v.button("Cancel").fire("click");v.button("Unfollow").fire("click");v.button("Unfollow").fire("click");await tick();assert.deepEqual(v.calls.filter(c=>["play","listened","refresh","unfollow"].includes(c[0])),[["play",2,false],["play",2,true],["listened",2,true],["refresh",1],["unfollow",1,true]]);v.unbind();
});
test("late response and detached actions cannot cross login",async()=>{
  const pending=deferred();const v=view({preview:()=>pending.promise});await v.login();const input=v.find(n=>n.type==="url"),form=v.find(n=>n.tag==="form");input.value="https://example.test/rss";form.fire("submit");v.state.setCurrentUser(null);pending.resolve({title:"PRIVATE",receipt:"old",episodes:[]});await tick();assert(v.root.hidden);assert.equal(v.root.children.length,0);form.fire("submit");assert(!v.calls.some(c=>c[0]==="follow"));v.unbind();
});
test("live language change translates labels, not RSS titles",async()=>{
  const v=view();await v.login();const engine=createI18n({loader:async locale=>JSON.parse(await readFile(new URL(`locales/${locale}.json`,staticRoot),"utf8"))});await engine.setLocale("es");v.presentation.refresh({querySelectorAll:()=>all(v.root)},engine);assert(v.button("Episodios"));assert(v.find(n=>n.textContent==="<img> Podcast"));v.unbind();
});
test("seek uses one command and rejects superseded media gestures",async()=>{
  const root=doc.createElement("root"),calls=[],p=deferred(),transport=mountPodcastTransport(root,{controller:{seekPodcast:(...args)=>{calls.push(args);return p.promise;}}});
  const slider=all(root).find(n=>n.type==="range"),one={id:1},two={id:2};transport.render({episode:one,position:10,duration:100,ready:true});slider.fire("pointerdown");slider.value="50";slider.fire("input");assert.equal(calls.length,0);slider.fire("change");assert.deepEqual(calls,[[one,50]]);assert(slider.disabled);p.resolve(true);await tick();assert(!slider.disabled);slider.fire("pointerdown");transport.render({episode:two,position:0,duration:100,ready:true});slider.fire("change");assert.equal(calls.length,1);transport.render(null);assert(root.children[0].hidden);
});
function auth(options){const events=[];const controller=createAuthController({apiFetch:async()=>{events.push("logout");return {ok:true};},publicStatsController:{reset(){}},renderAuthRequired(){},resetRadioBrowserView(){},setCsrfToken(){},showRecoveryCodes(){},setCurrentUser(){},stopPlayback(){},updateAuthUi(){},...options});return {controller,events};}
test("logout waits for bounded final write and stale operation does not revoke newer login",async()=>{
  const p=deferred(),a=auth({beforeLogout:()=>p.promise});const action=a.controller.logout();assert.deepEqual(a.events,[]);p.resolve(true);await action;assert.deepEqual(a.events,["logout"]);
  const q=deferred(),b=auth({beforeLogout:()=>q.promise});const old=b.controller.logout();b.controller.invalidate();q.resolve(true);await old;assert.deepEqual(b.events,[]);
});
test("failed final write does not block logout",async()=>{const a=auth({beforeLogout:()=>Promise.reject(Error("unconfirmed"))});await a.controller.logout();assert.deepEqual(a.events,["logout"]);});
test("disabled or failing catalog leaves RSS available",async()=>{
  for(const overrides of [{},{discoveryProviders:async()=>{throw Error("unavailable");}}]){
    const v=view(overrides);await v.login();const catalog=v.find(n=>n.tag==="section"&&n.children.some(c=>c.tag==="form"));
    assert(catalog.hidden);assert(v.find(n=>n.type==="url"));assert(v.button("Episodes"));assert(!v.calls.some(c=>c[0]==="discover"));v.unbind();
  }
});
function searchCatalog(v){
  const field=v.find(n=>n.type==="search");field.value="linux";
  const form=v.find(n=>n.tag==="form"&&all(n).includes(field));
  form.fire("submit");
}
test("explicit catalog search previews RSS and requires separate Follow",async()=>{
  const v=view({discoveryProviders:async()=>["apple"]});await v.login();
  assert(!v.calls.some(c=>c[0]==="discover"));searchCatalog(v);await tick();
  assert.deepEqual(v.calls.find(c=>c[0]==="discover"),["discover","apple","linux","US",20]);
  assert(v.find(n=>n.textContent==="<script> Catalog"));assert(!v.calls.some(c=>c[0]==="preview"));
  const catalog=v.find(n=>n.tag==="section"&&n.children.some(c=>c.tag==="form"));
  all(catalog).find(n=>n.tag==="button"&&n.textContent==="Preview").fire("click");await tick();
  assert(v.calls.some(c=>c[0]==="preview"&&c[1]==="https://example.test/discovered"));
  assert(!v.calls.some(c=>c[0]==="follow"));v.button("Follow").fire("click");await tick();assert(v.calls.some(c=>c[0]==="follow"));v.unbind();
});
test("catalog empty and rate-limited results are distinct",async()=>{
  for(const [status,label] of [["ok","No podcasts found."],["rate_limited","Too many requests. Try again later."],["unavailable","Search unavailable."]]){
    const v=view({discoveryProviders:async()=>["apple"],discover:async()=>({status,hits:[]})});await v.login();searchCatalog(v);await tick();assert(v.find(n=>n.textContent===label));v.unbind();
  }
});
test("late catalog response discarded on navigation and login",async()=>{
  for(const leave of [v=>v.state.setCurrentView("favorites"),v=>v.state.setCurrentUser(null)]){
    const p=deferred(),v=view({discoveryProviders:async()=>["apple"],discover:()=>p.promise});await v.login();searchCatalog(v);leave(v);
    p.resolve({status:"ok",hits:[{title:"PRIVATE",feed_url:"https://example.test/rss"}]});await tick();assert(v.root.hidden);assert.equal(v.root.children.length,0);v.unbind();
  }
});
test("editing catalog query discards prior results and detached preview actions",async()=>{
  const v=view({discoveryProviders:async()=>["apple"]});await v.login();searchCatalog(v);await tick();
  const catalog=v.find(n=>n.tag==="section"&&n.children.some(c=>c.tag==="form"));
  const old=all(catalog).find(n=>n.tag==="button"&&n.textContent==="Preview");
  const field=v.find(n=>n.type==="search");field.value="other";field.fire("input");
  assert(!v.find(n=>n.textContent==="<script> Catalog"));old.fire("click");await tick();assert(!v.calls.some(c=>c[0]==="preview"));v.unbind();
});
test("return keeps selected episode page, but a new login does not",async()=>{
  const v=view();await v.login();v.button("Episodes").fire("click");await tick();
  v.state.setCurrentView("favorites");v.state.setCurrentView("podcasts");await tick();
  assert(v.find(n=>n.textContent==="<script> Episode"));assert.equal(v.calls.filter(c=>c[0]==="episodes").length,2);
  v.state.setCurrentView("favorites");v.state.setCurrentUser(null);v.state.setCsrfToken(null);
  await v.login();assert(v.button("Episodes"));assert(!v.find(n=>n.textContent==="<script> Episode"));v.unbind();
});
test("explicit return to subscriptions clears remembered episode selection",async()=>{
  const v=view();await v.login();v.button("Episodes").fire("click");await tick();v.button("Subscriptions").fire("click");await tick();
  v.state.setCurrentView("favorites");v.state.setCurrentView("podcasts");await tick();assert(v.button("Episodes"));v.unbind();
});
test("missing remembered subscription falls back to current subscription list",async()=>{
  let removed=false;const v=view({episodes:async()=>{if(removed)throw Object.assign(Error(),{status:404});return {episodes:[],next_offset:null};}});
  await v.login();v.button("Episodes").fire("click");await tick();removed=true;v.state.setCurrentView("favorites");v.state.setCurrentView("podcasts");await tick();assert(v.button("Episodes"));v.unbind();
});
test("collapsed add form, grouped actions, progress and hidden unnecessary pagination",async()=>{
  const v=view();await v.login();const add=v.find(n=>n.className==="podcast-add");assert(!add.open);
  assert(v.find(n=>n.className==="local-library-controls podcast-pager").hidden);v.button("Episodes").fire("click");await tick();
  const row=v.find(n=>n.className==="podcast-row");const menu=all(row).find(n=>n.className==="podcast-actions-menu");
  assert(all(menu).some(n=>n.textContent==="Play from start"));const progress=all(row).find(n=>n.tag==="progress");assert.equal(progress.value,15);assert.equal(progress.max,100);v.unbind();
});
test("empty library opens Add podcast",async()=>{
  const v=view({subscriptions:async()=>({subscriptions:[],next_offset:null})});await v.login();assert(v.find(n=>n.className==="podcast-add").open);v.unbind();
});
test("already followed has actionable local feedback",async()=>{
  const v=view({preview:async()=>{throw Object.assign(Error("private"),{status:409,code:"already_followed"});}});await v.login();
  v.find(n=>n.type==="url").value="https://example.test/rss";v.find(n=>n.tag==="form").fire("submit");await tick();
  assert(v.find(n=>n.textContent==="Already subscribed. Open the podcast from your subscriptions."));assert(v.button("Episodes"));assert(!v.find(n=>n.textContent==="private"));v.unbind();
});
test("play shows immediate local loading feedback while preparation is pending",async()=>{
  const pending=deferred(),v=view({},()=>pending.promise);await v.login();v.button("Episodes").fire("click");await tick();v.button("Play / resume").fire("click");
  assert(v.button("Loading podcast…").disabled);pending.resolve(true);await tick();assert(!v.button("Play / resume").disabled);v.unbind();
});
test("acknowledged progress updates the existing episode row without fetch or losing actions",async()=>{
  const v=view();await v.login();v.button("Episodes").fire("click");await tick();
  const row=v.find(n=>n.className==="podcast-row"),progress=all(row).find(n=>n.tag==="progress");
  const menu=all(row).find(n=>n.className==="podcast-actions-menu");menu.open=true;
  const calls=v.calls.length;v.updateProgress({episodeId:2,position:42,completed:false});
  assert.equal(v.find(n=>n.className==="podcast-row"),row);assert(menu.open);assert.equal(progress.value,42);
  assert(v.find(n=>n.textContent==="0:42 / 1:40"));assert.equal(v.calls.length,calls);
  v.updateProgress({episodeId:99,position:90,completed:true});assert.equal(progress.value,42);
  v.updateProgress({episodeId:2,position:100,completed:true});assert(!v.find(n=>n.textContent==="Listened").hidden);assert(v.button("Mark unlistened"));
  v.updateProgress({episodeId:2,position:0,completed:false});assert(!progress.hidden);assert.equal(progress.value,0);assert(!v.find(n=>n.textContent==="Listened").hidden);v.unbind();
});
test("progress arriving during a page load is not overwritten by an older snapshot",async()=>{
  const pending=deferred();const v=view({episodes:()=>pending.promise});await v.login();v.button("Episodes").fire("click");await tick();
  v.updateProgress({episodeId:2,position:37,completed:false});pending.resolve({episodes:[{id:2,title:"Episode",present:true,position_seconds:15,duration_seconds:100,listened:false}],next_offset:null});await tick();
  assert(v.find(n=>n.textContent==="0:37 / 1:40"));v.unbind();
});
test("no updates to detached views or invalid episode values",async()=>{
  const v=view();await v.login();v.button("Episodes").fire("click");await tick();
  v.updateProgress({episodeId:2,position:NaN,completed:true});assert(v.find(n=>n.textContent==="0:15 / 1:40"));
  v.state.setCurrentView("favorites");v.updateProgress({episodeId:2,position:80,completed:true});assert.equal(v.root.children.length,0);
  v.state.setCurrentView("podcasts");await tick();assert(v.find(n=>n.textContent==="0:15 / 1:40"));v.state.setCurrentUser(null);v.updateProgress({episodeId:2,position:90,completed:true});assert.equal(v.root.children.length,0);v.unbind();
});
test("completion with a shorter observed duration preserves elapsed position and RSS duration",async()=>{
  const v=view({episodes:async()=>({episodes:[{id:2,title:"Episode",present:true,position_seconds:5700,duration_seconds:6086,listened:false}],next_offset:null})});
  await v.login();v.button("Episodes").fire("click");await tick();
  const row=v.find(n=>n.className==="podcast-row"),progress=all(row).find(n=>n.tag==="progress");
  assert.equal(row.getAttribute("data-podcast-episode"),"");const menu=all(row).find(n=>n.className==="podcast-actions-menu");menu.open=true;
  v.updateProgress({episodeId:2,position:5780,completed:true});
  assert.equal(progress.max,6086);assert.equal(progress.value,5780);assert(v.find(n=>n.textContent==="96:20 / 101:26"));
  assert(!v.find(n=>n.textContent==="Listened").hidden);assert(v.button("Mark unlistened"));assert(menu.open);assert.equal(v.find(n=>n.className==="podcast-row"),row);
  v.updateProgress({episodeId:2,position:0,completed:false});assert(!progress.hidden);assert.equal(progress.value,0);
  v.updateProgress({episodeId:2,position:12,completed:false});assert.equal(progress.value,12);assert.equal(progress.max,6086);assert(!progress.hidden);v.unbind();
});
test("elapsed bar clamps overshoot and hides unknown duration without inventing time",async()=>{
  for(const duration of [100,null]){
    const v=view({episodes:async()=>({episodes:[{id:2,title:"Episode",present:true,position_seconds:15,duration_seconds:duration,listened:false}],next_offset:null})});
    await v.login();v.button("Episodes").fire("click");await tick();const progress=v.find(n=>n.tag==="progress");
    v.updateProgress({episodeId:2,position:105,completed:true});
    assert(!v.find(n=>n.textContent==="Listened").hidden);
    if(duration===null){assert(progress.hidden);assert(v.find(n=>n.textContent==="1:45 / --:--"));}
    else{assert.equal(progress.max,100);assert.equal(progress.value,100);assert(v.find(n=>n.textContent==="1:45 / 1:40"));}
    v.unbind();
  }
});
test("active row uses the same media timing as the player without writes or rerender",async()=>{
  const v=view({episodes:async()=>({episodes:[{id:2,title:"690",present:true,position_seconds:0,duration_seconds:4302,listened:false},{id:3,title:"689",present:true,position_seconds:0,duration_seconds:4711,listened:false}],next_offset:null})});
  await v.login();v.button("Episodes").fire("click");await tick();
  const row=v.find(n=>n.className==="podcast-row"),progress=all(row).find(n=>n.tag==="progress"),menu=all(row).find(n=>n.className==="podcast-actions-menu");menu.open=true;
  assert(!progress.hidden);assert.equal(progress.value,0);assert.equal(progress.max,4302);
  const count=v.calls.length;v.updateTransport({episode:{id:2},position:5,duration:3971,ready:true});
  assert(v.find(n=>n.textContent==="0:05 / 66:11"));assert.equal(progress.max,3971);assert.equal(progress.value,5);assert(v.find(n=>n.textContent==="0:00 / 78:31"));
  v.updateProgress({episodeId:2,position:1,completed:false});assert.equal(progress.value,5);
  v.updateTransport({episode:{id:2},position:7,duration:3980,ready:true});assert.equal(progress.value,7);assert.equal(progress.max,3980);
  assert(menu.open);assert.equal(v.find(n=>n.className==="podcast-row"),row);assert.equal(v.calls.length,count);
  v.updateTransport(null);v.updateProgress({episodeId:2,position:7,completed:false});assert.equal(progress.value,7);assert.equal(progress.max,3980);v.unbind();
});
test("measured duration survives navigation but not logout, invalid metadata is ignored",async()=>{
  const v=view();await v.login();v.button("Episodes").fire("click");await tick();
  v.updateTransport({episode:{id:2},position:5,duration:90});v.state.setCurrentView("favorites");
  v.updateTransport({episode:{id:2},position:12,duration:89});v.state.setCurrentView("podcasts");await tick();assert(v.find(n=>n.textContent==="0:12 / 1:29"));
  v.updateTransport({episode:{id:2},position:NaN,duration:Infinity});assert(v.find(n=>n.textContent==="0:15 / 1:29"));
  v.updateTransport(null);v.state.setCurrentUser(null);v.updateTransport({episode:{id:2},position:80,duration:88});await v.login();v.button("Episodes").fire("click");await tick();assert(v.find(n=>n.textContent==="0:15 / 1:40"));v.unbind();
});
test.after(async()=>{await rm(dir,{recursive:true,force:true});});
