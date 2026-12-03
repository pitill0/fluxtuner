"""Static translation coverage and non-destructive language switching."""

from __future__ import annotations

import json
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

from fluxtuner.core.discovery_registry import discovery_sources
from fluxtuner.web.static_routes import discovery_options_html

WEB = Path(__file__).resolve().parents[1] / "fluxtuner/web"

LOCALES = (
    "en",
    "es",
    "ca",
    "fr",
    "de",
    "zh-CN",
    "zh-TW",
    "ko",
    "ja",
    "gl",
    "eu",
    "it",
    "pl",
    "ru",
)


class TemplateParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.keys = set()
        self.selector_hidden = False
        self.options = []
        self.in_selector = False

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        for name, value in attributes.items():
            if name == "data-i18n" or name.startswith("data-i18n-"):
                self.keys.add(value)
        if "data-language-control" in attributes:
            self.selector_hidden = "hidden" in attributes
        if tag == "select" and "data-language-select" in attributes:
            self.in_selector = True
        if tag == "option" and self.in_selector:
            self.options.append((attributes["value"], attributes["lang"]))

    def handle_endtag(self, tag):
        if tag == "select":
            self.in_selector = False


def test_template_catalog_contract():
    parser = TemplateParser()
    template = (WEB / "templates/index.html").read_text(encoding="utf-8")
    parser.feed(template.replace("<!-- DISCOVERY_OPTIONS -->", discovery_options_html()))
    parser.keys.update(source.running_key for source in discovery_sources())
    assert not parser.selector_hidden
    assert parser.options == [(lang, lang) for lang in LOCALES]
    assert len(parser.keys) >= 180
    for locale in LOCALES:
        catalog = json.loads((WEB / f"static/locales/{locale}.json").read_text(encoding="utf-8"))
        assert all(isinstance(catalog[key], str) for key in parser.keys)


def test_language_switch_preserves_dynamic_content(tmp_path):
    node = shutil.which("node")
    assert node is not None
    (tmp_path / "package.json").write_text('{"type":"module"}', encoding="utf-8")
    for name in ("i18n.js", "i18n-ui.js"):
        shutil.copyfile(WEB / "static/js" / name, tmp_path / name)
    script = r"""
import assert from 'node:assert/strict';
const {createI18n} = await import(new URL('./i18n.js', process.argv[1]));
const {createLanguageController, initializeLanguageUi} = await import(process.argv[1]);
const catalogs = {en: {hello: 'Hello', label: 'Play'}, es: {hello: 'Hola', label: 'Reproducir'}};
const i18n = createI18n({loader: async l => catalogs[l], preferences: ['es']});
function element(text, attrs) {
  return {textContent: text, children: [], getAttribute: k => attrs[k],
    setAttribute: (k,v) => {attrs[k] = v;}};
}
const title = element('Hello', {'data-i18n': 'hello'});
const status = element('Hello', {'data-i18n': 'hello'});
const button = element('', {'data-i18n-aria-label': 'label', 'aria-label': 'Play'});
const root = {documentElement: {lang: 'en'}, querySelectorAll: s =>
  s === '[data-i18n]' ? [title,status] : s === '[data-i18n-aria-label]' ? [button] : []};
const selector = {value: 'en', addEventListener: () => {}};
status.textContent = 'External track title';
const controller = createLanguageController({root, selector, i18n});
await controller.initialize();
assert.equal(root.documentElement.lang, 'es');
assert.equal(title.textContent, 'Hola');
assert.equal(status.textContent, 'External track title');
assert.equal(button.getAttribute('aria-label'), 'Reproducir');
await controller.change('en');
assert.equal(root.documentElement.lang, 'en');
assert.equal(title.textContent, 'Hello');
assert.equal(status.textContent, 'External track title');
assert.equal(button.getAttribute('aria-label'), 'Play');
assert.equal(initializeLanguageUi({querySelector: () => ({hidden:true})}, {}), undefined);
// A single bounded retry refreshes the UI, without persisting an initial preference.
let attempts = 0;
const callbacks = [];
const retryStore = new Map();
const retryEngine = createI18n({preferences: ['es'], storage: {
  getItem: k => retryStore.get(k), setItem: (k,v) => retryStore.set(k,v)},
  loader: async l => {
    if (l === 'es' && ++attempts === 1) throw Error('transient');
    return catalogs[l];
  }});
const retryRoot = {documentElement: {lang: 'en'}, querySelectorAll: () => []};
const retrySelector = {value: 'en', addEventListener: () => {}};
const retry = createLanguageController({root: retryRoot, selector: retrySelector,
  i18n: retryEngine, scheduleRetry: callback => callbacks.push(callback)});
await retry.initialize();
assert.equal(retrySelector.value, 'en');
assert.equal(callbacks.length, 1);
await callbacks.shift()();
assert.equal(retrySelector.value, 'es');
assert.equal(retryRoot.documentElement.lang, 'es');
assert.equal(attempts, 2);
assert.equal(retryStore.size, 0);
assert.equal(callbacks.length, 0);
// An explicit selection supersedes a scheduled retry, even if it is English.
for (const startRetry of [false, true]) {
  const queued = [];
  let calls = 0, release;
  const engine = createI18n({preferences: ['es'], loader: async l => {
    if (l === 'en') return catalogs.en;
    if (++calls === 1) throw Error('transient');
    return new Promise(resolve => { release = resolve; });
  }});
  const ui = createLanguageController({root: retryRoot, selector: retrySelector,
    i18n: engine, scheduleRetry: callback => queued.push(callback)});
  await ui.initialize();
  assert.equal(queued.length, 1);
  const callback = queued.shift();
  let pending;
  if (startRetry) {
    pending = callback();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(typeof release, 'function');
  }
  await ui.change('en');
  if (startRetry) { release(catalogs.es); await pending; }
  else await callback();
  assert.equal(engine.locale, 'en');
  assert.equal(retrySelector.value, 'en');
  assert.equal(calls, startRetry ? 2 : 1);
  assert.equal(queued.length, 0);
}
// A permanent failure is bounded; there is no recursive retry loop.
const permanentCallbacks = [];
const permanentEngine = createI18n({preferences: ['es'], loader: async l => {
  if (l === 'en') return catalogs.en;
  throw Error('unavailable');
}});
const permanent = createLanguageController({root: retryRoot, selector: retrySelector,
  i18n: permanentEngine, scheduleRetry: callback => permanentCallbacks.push(callback)});
await permanent.initialize();
await permanentCallbacks.shift()();
assert.equal(permanentEngine.locale, 'en');
assert.equal(permanentCallbacks.length, 0);

// A second, event-driven attempt is bounded and keeps the initial choice unpersisted.
for (const supersede of [false, true]) {
  const events = new Map(), scheduled = [], saved = new Map();
  let calls = 0, available = false;
  const engine = createI18n({preferences: ['es'], storage: {
    getItem: k => saved.get(k), setItem: (k,v) => saved.set(k,v)}, loader: async l => {
      if (l === 'en') return catalogs.en;
      calls++;
      if (!available) throw Error('offline');
      return catalogs.es;
    }});
  const ui = createLanguageController({root: retryRoot, selector: retrySelector,
    i18n: engine, browser: {addEventListener: (event, fn) => events.set(event, fn)},
    scheduleRetry: fn => scheduled.push(fn)});
  await ui.initialize(); await scheduled.shift()();
  assert.equal(calls, 2); assert.equal(engine.locale, 'en');
  if (supersede) await ui.change('en');
  available = true;
  events.get('online')(); events.get('online')();
  for (let i=0; i<20; i++) await Promise.resolve();
  assert.equal(calls, supersede ? 2 : 3);
  assert.equal(engine.locale, supersede ? 'en' : 'es');
  assert.equal(retrySelector.value, engine.locale);
  assert.equal(saved.size, supersede ? 1 : 0);
  events.get('online')();
  assert.equal(calls, supersede ? 2 : 3);
}

"""
    subprocess.run(
        [node, "--input-type=module", "--eval", script, (tmp_path / "i18n-ui.js").as_uri()],
        check=True,
    )


def test_active_language_ui_real_catalogs(tmp_path):
    node = shutil.which("node")
    assert node is not None
    (tmp_path / "package.json").write_text('{"type":"module"}', encoding="utf-8")
    for name in ("i18n.js", "i18n-ui.js", "i18n-presentation.js"):
        shutil.copyfile(WEB / "static/js" / name, tmp_path / name)
    script = r"""
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
const {initializeLanguageUi} = await import(process.argv[1]);
const {createDynamicPresentation} = await import(new URL('./i18n-presentation.js', process.argv[1]));
const catalogs = Object.fromEntries(['en','es','ca','fr','de','zh-CN','zh-TW','ko','ja','gl','eu','it','pl','ru'].map(locale => [locale,
  JSON.parse(readFileSync(join(process.argv[2], `${locale}.json`), 'utf8'))]));
const storage = new Map();
const requests = [];
let unavailable;
globalThis.fetch = async url => {
  const locale = url.pathname.split('/').at(-1).replace('.json', '');
  requests.push(locale);
  return {ok: locale !== unavailable, json: async () => catalogs[locale]};
};
function start(languages) {
  const label = {textContent: catalogs.en['brand.subtitle'], children: [],
    getAttribute: () => 'brand.subtitle'};
  const dynamic = {textContent: ''};
  const selector = {value: 'en', addEventListener: () => {}};
  const control = {hidden: false};
  const root = {documentElement: {lang: 'en'},
    querySelector: s => s === '[data-language-control]' ? control : selector,
    querySelectorAll: s => s === '[data-i18n]' ? [label] : s === '*' ? [label,dynamic] : []};
  const browser = {navigator: {languages}, localStorage: {
    getItem: k => storage.get(k), setItem: (k,v) => storage.set(k,v)}};
  const presentation = createDynamicPresentation();
  presentation.present(dynamic, 'settings.language', 'Language');
  const ui = initializeLanguageUi(root, browser, presentation);
  return {ui, root, label, dynamic, selector};
}
const a = start(['pt-PT','ca-ES-valencia']);
await a.ui.ready;
assert.equal(a.root.documentElement.lang, 'ca');
for (const locale of ['ca','en','es','fr','de','zh-CN','zh-TW','ko','ja','gl','eu','it','pl','ru','ca']) {
  await a.ui.controller.change(locale);
  assert.equal(a.root.documentElement.lang, locale);
  assert.equal(a.selector.value, locale);
  assert.equal(a.label.textContent, catalogs[locale]['brand.subtitle']);
  assert.equal(a.dynamic.textContent, catalogs[locale]['settings.language']);
}
assert.deepEqual(requests, ['en','ca','es','fr','de','zh-CN','zh-TW','ko','ja','gl','eu','it','pl','ru']);
assert.equal(storage.get('fluxtuner.language'), 'ca');
const b = start(['fr']);
await b.ui.ready;
assert.equal(b.root.documentElement.lang, 'ca');
unavailable = 'fr';
await b.ui.controller.change('fr');
assert.equal(b.root.documentElement.lang, 'en');
assert.equal(b.selector.value, 'en');
assert.equal(storage.get('fluxtuner.language'), 'ca');
"""
    subprocess.run(
        [
            node,
            "--input-type=module",
            "--eval",
            script,
            (tmp_path / "i18n-ui.js").as_uri(),
            str(WEB / "static/locales"),
        ],
        check=True,
    )
