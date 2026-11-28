const { test } = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');

test('a moved popup retains its real opener without exporting URLs', async () => {
  const listeners = {};
  const messages = [];
  const intervals = [];
  const closed = [];
  let connections = 0;
  let tabs = [{ id: 100, windowId: 10, url: 'https://example.test/?private=value' }];
  const event = name => ({ addListener: callback => { listeners[name] = callback; } });
  const port = { postMessage: message => messages.push(message),
    onMessage: event('message'), onDisconnect: event('disconnect') };
  const chrome = {
    tabs: { query: async () => tabs, get: async id => tabs.find(t => t.id === id),
      remove: async id => { closed.push(id); tabs = tabs.filter(t => t.id !== id); },
      onCreated: event('created'), onUpdated: event('updated'),
      onAttached: event('attached'), onRemoved: event('removed') },
    windows: { onCreated: event('window') },
    storage: { local: { get: async () => ({ profileInstance: 'a'.repeat(32) }), set: async () => {} } },
    runtime: { onStartup: event('startup'), onInstalled: event('installed'), connectNative: name => {
      connections++;
      assert.equal(name, 'com.expertpartners.browser_tab_observer'); return port;
    } },
  };
  vm.runInNewContext(fs.readFileSync(path.resolve(__dirname,
    '../../plugins/operating-doctrine/skills/browser-automation/observer/background.js'), 'utf8'), {
    chrome, Map, Set, URL, crypto: { randomUUID: () => 'a'.repeat(32) },
    setTimeout: () => 1, clearTimeout: () => {}, setInterval: callback => intervals.push(callback),
  });
  listeners.installed();
  listeners.startup();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(connections, 1);
  listeners.created({ id: 200, windowId: 10, openerTabId: 100, url: 'about:blank' });
  tabs = [tabs[0], { id: 200, windowId: 20, url: 'https://example.test/?private=another' }];
  await intervals[0]();
  const child = messages.at(-1).tabs.find(tab => tab.tabId === 200);
  assert.equal(child.windowId, 20);
  assert.equal(child.openerTabId, 100);
  assert.equal(child.birthWindowId, 10);
  assert.equal(child.urlClass, 'https');
  assert.equal(JSON.stringify(messages).includes('private'), false);
  assert.equal(JSON.stringify(messages).includes('example.test'), false);
  listeners.message({ ok: true, close_tabs: [
    { tabId: 100, windowId: 99, urlClass: 'https' },
    { tabId: 200, windowId: 20, urlClass: 'blank' },
  ] });
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(closed, []);
  listeners.message({ ok: true, close_tabs: [{ tabId: 200, windowId: 20, urlClass: 'https' }] });
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(closed, [200]);
  assert.equal(tabs[0].id, 100);
});

test('an owned refresh page reloads once per nonce without a reload loop', async () => {
  let reloads = 0;
  const saved = {};
  const context = {
    location: { hash: '#' + 'a'.repeat(32) }, document: {},
    chrome: { storage: { local: {
      get: async () => saved, set: async data => Object.assign(saved, data),
    } }, runtime: { reload: () => reloads++ } },
  };
  const source = fs.readFileSync(path.resolve(__dirname,
    '../../plugins/operating-doctrine/skills/browser-automation/observer/refresh.js'), 'utf8');
  vm.runInNewContext(source, context);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(reloads, 1);
  vm.runInNewContext(source, context);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(reloads, 1);
  assert.equal(context.document.title, 'AI tab cleanup refreshed');
  context.location.hash = '#invalid';
  vm.runInNewContext(source, context);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(reloads, 1);
});
