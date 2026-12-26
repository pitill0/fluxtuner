/* SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC */
import assert from "node:assert/strict";
import { readFile, mkdtemp, cp, writeFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
const tmp = await mkdtemp(join(tmpdir(), "local-music-view-"));
try {
  const staticRoot = new URL("../fluxtuner/web/static/", import.meta.url);
  await cp(new URL("js/", staticRoot), join(tmp, "js"), {recursive:true});
  await writeFile(join(tmp,"package.json"), '{"type":"module"}');
  const load = name => import(pathToFileURL(join(tmp,"js",name)));
  const {createAppState} = await load("app-state.js");
  const {createLocalMusicView} = await load("local-music-view.js");
  const {createDynamicPresentation} = await load("i18n-presentation.js");
  const {createI18n} = await load("i18n.js");
  const {createBrowserNavigationController, readNavigationUrl} = await load("browser-navigation.js");
  const {createNavigationPresentation} = await load("navigation-presentation.js");
  class Node {
    constructor(tag, doc) { this.tag=tag; this.ownerDocument=doc; this.children=[]; this.events={}; this.attrs={}; this.value=""; this.textContent=""; this.hidden=false; if(tag==="input") this.webkitdirectory=false; }
    append(...nodes) { for(const n of nodes){n.parent=this;this.children.push(n);} }
    replaceChildren(...nodes) { this.children=[];this.append(...nodes); }
    remove(){this.parent.children=this.parent.children.filter(n=>n!==this);}
    addEventListener(name,fn){this.events[name]=fn;}
    setAttribute(k,v){this.attrs[k]=v;}
    getAttribute(k){return this.attrs[k]??null;}
    removeAttribute(k){delete this.attrs[k];}
    toggleAttribute(k,enabled){if(enabled)this.setAttribute(k,"");else this.removeAttribute(k);}
    fire(name){this.events[name]?.({currentTarget:this});}
  }
  const doc={createElement:tag=>new Node(tag,doc)};
  const panel=new Node("panel",doc), root=new Node("root",doc), radio=new Node("radio",doc), nav=new Node("button",doc);
  panel.append(radio,root);
  const all=node=>[node,...node.children.flatMap(all)];
  const find=fn=>all(root).find(fn);
  const state=createAppState(), presentation=createDynamicPresentation();
  const engine=createI18n({loader: async locale=>JSON.parse(await readFile(new URL(`locales/${locale}.json`,staticRoot),"utf8"))});
  const refresh=async locale=>{await engine.setLocale(locale);presentation.refresh({querySelectorAll:()=>all(root)},engine);};
  await refresh("en");
  const played=[];
  const unbind=createLocalMusicView({appState:state,searchPanel:panel,root,presentation,onPlayLocal:(tracks,index)=>played.push({tracks,index})}).bind();
  createNavigationPresentation({appState:state,root:{querySelector:s=>s==="[data-nav-local-music]"?nav:null}}).bind();
  state.setCurrentView("local-music"); assert(root.hidden); assert.equal(root.children.length,0);
  state.setCurrentUser({id:1,is_admin:false});state.setCsrfToken("one");
  assert.equal(root.hidden,false);assert.equal(nav.getAttribute("aria-current"),"page");
  assert.equal(panel.getAttribute("aria-labelledby"),"local-music-title");
  const input=find(n=>n.type==="file"); const loadFiles=(node,files)=>{node.files=files;node.fire("change");};
  const files=[{name:"<img>.mp3",size:1},{name:"z.mp3",size:1}];loadFiles(input,files);
  const list=find(n=>n.tag==="ol");assert.equal(list.children.length,2);
  const track=list.children[0].children[0];track.fire("click");assert.match(root.children.at(-1).textContent,/Selected track 1 of 2/);assert.equal(played.length,1);assert.equal(played[0].tracks.length,2);assert.equal(played[0].index,0);assert.equal(played[0].tracks[0].file,files[0]);
  await refresh("es");assert.equal(find(n=>n.tag==="h2").textContent,"Música local");assert.match(root.children.at(-1).textContent,/Pista 1 de 2/);assert.equal(track.textContent,"<img>.mp3");
  state.setCurrentView("favorites");assert(root.hidden);assert.equal(panel.getAttribute("aria-labelledby"),"search-title");
  const priorFeedback=root.children.at(-1).textContent;track.fire("click");assert.equal(root.children.at(-1).textContent,priorFeedback);assert.equal(played.length,1);
  radio.replaceChildren(new Node("stale-radio",doc));state.setCurrentView("local-music");assert.equal(find(n=>n.tag==="ol"),list);assert.equal(list.children.length,2);
  state.setCurrentSection("account");assert(root.hidden);state.setCurrentSection("explore");assert.equal(find(n=>n.tag==="ol"),list);
  state.setCurrentUser({id:1,is_admin:false,display_name:"Updated"});assert.equal(find(n=>n.tag==="ol"),list);
  find(n=>n.textContent==="Vaciar biblioteca").fire("click");assert.equal(list.children.length,0);assert.equal(root.children.at(-1).textContent,"");
  loadFiles(input,files);state.setCsrfToken("two");assert.equal(find(n=>n.tag==="ol").children.length,0);track.fire("click");loadFiles(input,files);assert.equal(find(n=>n.tag==="ol").children.length,0);
  const newInput=find(n=>n.type==="file");loadFiles(newInput,files);state.setCurrentUser({id:2,is_admin:false});assert.equal(find(n=>n.tag==="ol").children.length,0);
  assert.equal(played.length,1);state.setCurrentUser(null);assert(root.hidden);assert.equal(root.children.length,0);assert.equal(nav.getAttribute("aria-current"),null);
  assert.equal(readNavigationUrl("http://localhost/?view=local-music").view,"local-music");
  state.setCurrentUser({id:3});state.setCsrfToken("three");
  let href="http://localhost/?view=local-music", pop; const history=[];
  const browser={location:{get href(){return href;}},history:{replaceState(_s,_t,path){href=new URL(path,href).href;},pushState(_s,_t,path){history.push(path);href=new URL(path,href).href;}},addEventListener(_n,fn){pop=fn;},removeEventListener(){}};
  const controller=createBrowserNavigationController({appState:state,browser,navigation:{"local-music":()=>state.setCurrentView("local-music"),favorites:()=>state.setCurrentView("favorites"),dashboard:()=>state.setCurrentSection("dashboard")}});
  controller.bind();await controller.onAuthReady();assert.equal(root.hidden,false);loadFiles(find(n=>n.type==="file"),files);state.setCurrentView("favorites");await Promise.resolve();assert.equal(history.length,1);href="http://localhost/?view=local-music";await pop();assert.equal(find(n=>n.tag==="ol").children.length,2);
  state.setCurrentUser(null);controller.onLogout();await pop();assert(root.hidden);assert.equal(root.children.length,0);
  unbind();console.log("LOCAL_MUSIC_SESSION_NAVIGATION=PASS");console.log("LOCAL_MUSIC_LIVE_I18N=PASS");
} finally { await rm(tmp,{recursive:true,force:true}); }
