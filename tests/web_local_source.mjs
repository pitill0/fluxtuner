/* SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC */
import assert from "node:assert/strict";
import { mkdtemp, copyFile, writeFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
const tmp = await mkdtemp(join(tmpdir(), "local-source-"));
try {
  for (const name of ["local-source.js", "local-queue.js"]) {
    await copyFile(new URL(`../fluxtuner/web/static/js/${name}`, import.meta.url), join(tmp, name));
  }
  await writeFile(join(tmp, "package.json"), '{"type":"module"}');
  const {createLocalSourceState} = await import(pathToFileURL(join(tmp, "local-source.js")));
  const track = name => Object.freeze({name, file: new Blob([name], {type:"audio/mpeg"})});
  const tracks = [track("one"), track("two"), track("three")];
  const operations = [], live = new Set();
  let serial = 0, failDetach = false, failCreate = false;
  const api = {
    createObjectURL(file) {
      if (failCreate || !(file instanceof Blob)) throw new TypeError("invalid file");
      const url = `blob:test/${++serial}`;
      live.add(url); operations.push(["create", url]); return url;
    },
    revokeObjectURL(url) {
      assert(live.delete(url)); operations.push(["revoke", url]);
    },
  };
  const owner = createLocalSourceState({urlApi:api, detachSource(session) {
    assert(live.has(session.url)); operations.push(["detach", session.url]);
    if (failDetach) throw new Error("detach failed");
  }});
  assert.equal(owner.getSession(), null);
  assert.equal(owner.clear(), false);
  assert.throws(() => owner.start(tracks, 3), RangeError);
  const first = owner.start(tracks, 0);
  assert.equal(first.track, tracks[0]); assert(Object.isFrozen(first));
  assert.equal(live.size, 1); assert(owner.matches(first));
  const saved = owner.getQueue();
  assert(owner.setModes(first, false, "one"));
  assert.equal(owner.getSession(), first); assert.notEqual(owner.getQueue(), saved);
  assert.equal(operations.length, 1);
  const repeat = owner.advance(first, {automatic:true}).session;
  assert.notEqual(repeat, first); assert.notEqual(repeat.url, first.url);
  assert.equal(repeat.track, first.track); assert.equal(live.size, 1);
  assert.deepEqual(operations.slice(-3), [["create", repeat.url], ["detach", first.url], ["revoke", first.url]]);
  assert.equal(owner.advance(first,{automatic:true}).outcome,"stale");
  assert.equal(owner.previous(first).outcome,"stale"); assert(!owner.setModes(first,true,"off")); assert(!owner.clear(first));
  assert.equal(owner.getSession(), repeat);
  assert(owner.setModes(repeat,false,"off"));
  const second=owner.advance(repeat).session;
  assert.equal(second.track, tracks[1]);
  const back=owner.previous(second).session; assert.equal(back.track,tracks[0]);
  const last=owner.start(tracks,2); assert.equal(last.track,tracks[2]);
  assert.equal(owner.advance(last).outcome,"boundary"); assert(owner.matches(last));
  assert.equal(owner.advance(last,{automatic:true}).outcome,"ended");
  assert.equal(owner.getQueue(),null); assert.equal(live.size,0);
  const active=owner.start(tracks,0);
  failCreate=true; assert.throws(()=>owner.start(tracks,1),TypeError); failCreate=false;
  assert(owner.matches(active)); assert.equal(live.size,1);
  failDetach=true; assert.throws(()=>owner.start(tracks,1),/detach failed/);
  assert(owner.matches(active)); assert.equal(live.size,1);
  assert.throws(()=>owner.clear(active),/detach failed/); assert(owner.matches(active));
  failDetach=false; assert(owner.clear()); assert.equal(live.size,0); assert.equal(owner.clear(),false);
  // Long churn: identities are never reused; detach precedes every old revoke.
  const identities=new Set();
  for(let i=0;i<1000;i++){
    const s=owner.start(tracks,i%3); assert(!identities.has(s)); identities.add(s); assert.equal(live.size,1);
    assert(owner.setModes(s,i%2===0,"all",()=>0.5));
    const n=owner.advance(s,{automatic:true}).session; assert(!identities.has(n)); identities.add(n);
    assert.equal(live.size,1); assert(owner.clear(n)); assert.equal(live.size,0);
  }
  console.log("LOCAL_SOURCE_LIFETIME=PASS CHURN=1000");
  // Node's real Blob URL registry: revoked URLs can no longer be fetched.
  const real=createLocalSourceState({detachSource:()=>{}});
  const a=real.start(tracks,0); assert.equal(await (await fetch(a.url)).text(),"one");
  const b=real.advance(a).session; await assert.rejects(fetch(a.url));
  assert.equal(await (await fetch(b.url)).text(),"two");
  real.clear(); await assert.rejects(fetch(b.url));
  console.log("LOCAL_SOURCE_REAL_BLOB=PASS");
} finally { await rm(tmp,{recursive:true,force:true}); }
