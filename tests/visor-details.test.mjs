// From the plugin root: node --experimental-vm-modules --test tests/visor-details.test.mjs
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { createContext, SourceTextModule, SyntheticModule } from 'node:vm';

const source = readFileSync(new URL('../webui/visor-store.js', import.meta.url), 'utf8');
const preference = 'neon_intelligence.visor.detailsExpanded';

function memoryStorage(initial = []) {
  const values = new Map(initial);
  return {
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, String(value)),
  };
}

async function loadVisor(localStorage) {
  const calls = [];
  const timers = new Map();
  let timerId = 0;
  const context = createContext({
    localStorage,
    setTimeout(callback, delay) {
      timers.set(++timerId, { callback, delay });
      return timerId;
    },
    clearTimeout: (id) => timers.delete(id),
  });
  const alpine = new SyntheticModule(['createStore'], function () {
    this.setExport('createStore', (_name, options) => {
      options.init();
      return options;
    });
  }, { context });
  const api = new SyntheticModule(['callJsonApi'], function () {
    this.setExport('callJsonApi', async (url, payload) => {
      calls.push({ url, payload });
      return { ok: true, enabled: true, range: payload.range ?? '7d' };
    });
  }, { context });
  const module = new SourceTextModule(source, { context });
  await module.link((specifier) => {
    if (specifier === '/js/AlpineStore.js') return alpine;
    assert.equal(specifier, '/js/api.js');
    return api;
  });
  await module.evaluate();
  return { store: module.namespace.store, calls, timers };
}

test('starts expanded and restores both saved states across reloads', async () => {
  const storage = memoryStorage();
  let { store } = await loadVisor(storage);
  assert.equal(store.detailsExpanded, true);

  store.toggleDetails();
  assert.equal(storage.getItem(preference), 'false');
  ({ store } = await loadVisor(storage));
  assert.equal(store.detailsExpanded, false);

  store.toggleDetails();
  assert.equal(storage.getItem(preference), 'true');
  ({ store } = await loadVisor(storage));
  assert.equal(store.detailsExpanded, true);
});

test('ignores malformed saved preferences', async () => {
  const { store } = await loadVisor(memoryStorage([[preference, 'not-a-boolean']]));
  assert.equal(store.detailsExpanded, true);
});

test('still toggles on the current page when reads and writes are blocked', async () => {
  const blocked = () => { throw new Error('Storage blocked'); };
  const { store } = await loadVisor({ getItem: blocked, setItem: blocked });
  assert.equal(store.detailsExpanded, true);
  store.toggleDetails();
  assert.equal(store.detailsExpanded, false);
  store.toggleDetails();
  assert.equal(store.detailsExpanded, true);
});

test('toggling preserves the selected range, response and scheduled polling', async () => {
  const { store, calls, timers } = await loadVisor(memoryStorage());
  store.selectedRange = '30d';
  await store.refresh();
  assert.equal(calls.length, 1);
  assert.equal(timers.size, 1);
  const response = store.response;
  const timer = store.pollTimer;

  store.toggleDetails();
  assert.equal(store.detailsExpanded, false);
  store.toggleDetails();
  assert.equal(store.detailsExpanded, true);
  assert.equal(store.currentRange(), '30d');
  assert.equal(store.response, response);
  assert.equal(calls.length, 1);
  assert.deepEqual([...timers.keys()], [timer]);

  store.toggleDetails();
  await timers.get(timer).callback();
  assert.equal(store.detailsExpanded, false);
  assert.equal(calls.length, 2);
  assert.equal(calls[1].url, 'plugins/neon_intelligence/visor');
  assert.equal(calls[1].payload.range, '30d');
  assert.notEqual(store.pollTimer, timer);
  assert.deepEqual([...timers.keys()], [store.pollTimer]);
});
