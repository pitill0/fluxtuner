"""Exercise the actual public renderer without a browser dependency."""

import shutil
import subprocess
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "fluxtuner/web/static"


def test_featured_source_browse_and_save_are_distinct(tmp_path):
    node = shutil.which("node")
    assert node is not None
    shutil.copytree(STATIC / "js", tmp_path / "js")
    (tmp_path / "package.json").write_text('{"type":"module"}', encoding="utf-8")
    script = r"""
import assert from 'node:assert/strict';
import {pathToFileURL} from 'node:url';
const {createPublicStatsController} = await import(
  new URL('js/public-stats.js', pathToFileURL(process.argv[1] + '/')));
const token = 'v1.1234567890.' + 'a'.repeat(43);
for (const source of ['independent', undefined, null, 'disabled']) {
  const content = {innerHTML:'', querySelectorAll:()=>[],
    addEventListener(_name, listener) {this.click = listener;}};
  let browse=0, saves=[];
  const featured = source === 'disabled' ? {station:null,browse_independent:false} : source === null ? {station:null,browse_independent:true} : {
    station:{name:'<img onerror=alert(1)>'}, selection:token, source,browse_independent:true};
  const controller = createPublicStatsController({contentNode:content,
    fetchImpl:async path=>({ok:true,json:async()=>path.endsWith('/featured') ? featured : {}}),
    onSelect:v=>saves.push(v), onBrowse:()=>browse++});
  await controller.loadPublicStats();
  if (source === "disabled") {
    assert.doesNotMatch(content.innerHTML,/data-featured-browse/);
    content.click({target:{closest:s=>s==='[data-featured-browse]'}});
    assert.equal(browse,0);
    continue;
  }
  assert.match(content.innerHTML,/data-featured-browse/);
  assert.doesNotMatch(content.innerHTML,/<img onerror=/);
  if (source !== null) {
    assert.match(content.innerHTML,/&lt;img onerror=alert\(1\)&gt;/);
    assert.match(content.innerHTML, source === 'independent'
      ? /public-featured-source[^>]*search.independent/ : /public-featured-source[^>]*public.featured_community/);
    assert.match(content.innerHTML,/data-featured-save/);
  } else assert.doesNotMatch(content.innerHTML,/data-featured-save/);
  const click = selector => content.click({target:{closest:s=>s===selector}});
  click('[data-featured-browse]'); assert.equal(browse,1); assert.equal(saves.length,0);
  if (source !== null) {click('[data-featured-save]'); assert.deepEqual(saves,[token]);}
  controller.reset(); assert.equal(content.innerHTML, ""); click('[data-featured-save]');
  click('[data-featured-browse]'); assert.equal(browse,1);
  assert.equal(saves.length,source === null ? 0 : 1);
}
const node = {innerHTML:'', querySelectorAll:()=>[], attrs:{},
  setAttribute(k,v){this.attrs[k]=v;}, removeAttribute(k){delete this.attrs[k];},
  addEventListener(_name, listener){this.click=listener;}};
let release, requests=0;
const stale = {station:{name:'OLD'},selection:token,browse_independent:true};
const fresh = {station:{name:'NEW'},selection:token,browse_independent:true};
const ctl = createPublicStatsController({contentNode:node,fetchImpl:async path=>{
  const featured=path.endsWith('/featured');
  const payload=featured ? (++requests===1?stale:fresh) : {};
  if(featured && requests===1) await new Promise(r=>release=r);
  return {ok:true,json:async()=>payload};
}});
const first=ctl.loadPublicStats();
while(!release) await Promise.resolve();
ctl.reset(); assert.equal(node.innerHTML,''); assert.equal(node.attrs['aria-busy'],'true');
await ctl.loadPublicStats(); assert.match(node.innerHTML,/NEW/);
release(); await first; assert.match(node.innerHTML,/NEW/); assert.equal(node.attrs['aria-busy'],undefined);
"""
    subprocess.run(
        [node, "--input-type=module", "--eval", script, str(tmp_path)],
        check=True,
        timeout=30,
    )
