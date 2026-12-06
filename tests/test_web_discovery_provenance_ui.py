# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
"""Exercise generic source labels and action payload separation in JavaScript."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_discovery_markup_and_action_payload():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is not installed")
    script = r"""
import assert from 'node:assert/strict';
import {createStationRenderer, discoveryMarkup} from './fluxtuner/web/static/js/station-renderer.js';
import {descriptionButtonPayload, stationButtonPayload} from './fluxtuner/web/static/js/stations.js';
const options = [{value:'example',dataset:{i18n:'search.example',sourceLabel:'<Example>'}}];
const station = {name:'Station', discovery_sources:['example','<img>'], catalog_memberships:['example'], description_missing:true, unverified_history_name:'<img src=x>'};
const html = discoveryMarkup(station, options);
assert.ok(html.includes('Found in'));
assert.ok(html.includes('Catalog membership'));
assert.ok(html.includes('&lt;Example&gt;'));
assert.ok(!html.includes('<img>'));
assert.ok(html.includes('data-station-i18n="search.example"'));
const payload = stationButtonPayload(station);
assert.ok(!payload.includes('discovery_sources'));
assert.ok(!payload.includes('catalog_memberships'));
assert.ok(!payload.includes('unverified_history_name'));
const editPayload = descriptionButtonPayload(station);
assert.ok(editPayload.includes('catalog_name_fixed'));
assert.ok(editPayload.includes('unverified_history_name'));
assert.ok(editPayload.includes('&lt;img src=x&gt;'));
assert.ok(!editPayload.includes('<img'));
assert.ok(!descriptionButtonPayload({...station, description_missing:false}).includes('unverified_history_name'));
assert.equal(discoveryMarkup({discovery_sources:['unregistered']}, options), '');
let view = 'favorites';
let currentUser = {id: 1};
const renderer = createStationRenderer({renderState: () => ({currentUser, currentView: view})});
const unknown = {name:'Unknown station', url:'https://radio.example/live', station_id: 1,
  unverified_history_name:'<img src=x>', description_missing:true, publication_eligible:false};
for (view of ['favorites', 'playlist']) {
  const card = renderer.renderStation(unknown);
  assert.ok(card.includes('<h3>&lt;img src=x&gt;</h3>'));
  assert.ok(card.includes('data-history-display-warning'));
  assert.ok(!card.includes('<img src=x>'));
  assert.ok(!card.match(/data-play-station="[^"]*unverified_history_name/));
  assert.ok(card.match(/data-play-station="[^"]*Unknown station/));
}
view = 'favorites';
const blocked = renderer.renderStation({...unknown, url_publishable:false});
assert.ok(blocked.includes('disabled aria-describedby="publication-reason-1"'));
assert.ok(blocked.includes('id="publication-reason-1" data-publication-reasons'));
assert.ok(blocked.includes('station.publication_missing_description'));
assert.ok(blocked.includes('station.not_public'));
const onlyDescription = renderer.renderStation({...unknown, url_publishable:true});
assert.ok(onlyDescription.includes('station.publication_missing_description'));
assert.ok(!onlyDescription.includes('station.not_public'));
const onlyUrl = renderer.renderStation({...unknown, name:'Verified FM', description_missing:false, url_publishable:false});
assert.ok(!onlyUrl.includes('station.publication_missing_description'));
assert.ok(onlyUrl.includes('station.not_public'));
assert.ok(!renderer.renderStation({...unknown, published:true}).includes('data-publication-reasons'));
assert.ok(!renderer.renderStation({...unknown, name:'Verified FM'}).includes('data-history-display-warning'));
assert.ok(!renderer.renderStation({...unknown, custom_name:'My FM'}).includes('data-history-display-warning'));
view = 'search';
assert.ok(!renderer.renderStation(unknown).includes('data-history-display-warning'));
view = 'favorites'; currentUser = null;
assert.ok(!renderer.renderStation(unknown).includes('data-history-display-warning'));
"""
    subprocess.run(
        [node, "--input-type=module", "--eval", script], cwd=ROOT, check=True, timeout=30
    )
