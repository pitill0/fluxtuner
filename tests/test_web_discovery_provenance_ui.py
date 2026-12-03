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
import {discoveryMarkup} from './fluxtuner/web/static/js/station-renderer.js';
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
"""
    subprocess.run(
        [node, "--input-type=module", "--eval", script], cwd=ROOT, check=True, timeout=30
    )
