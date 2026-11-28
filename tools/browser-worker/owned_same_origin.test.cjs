"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const source = fs.readFileSync(path.join(__dirname,
  "../../plugins/operating-doctrine/skills/browser-automation/scripts/owned_pages.js"), "utf8");
const newOwnedState = vm.runInThisContext(source + ";newOwnedState");

async function scenario(change = {}) {
  let current = 1;
  const tabs = new Map([[1, {id: 1, windowId: 5, groupId: 7, url: "about:blank"}]]);
  const pages = [];
  const context = {pages: () => pages.filter(p => !p.closed)};
  function page(id, target, origin = "https://sandbox.example.test") {
    const p = {closed: false, isClosed: () => p.closed, opener: async () => null,
      context: () => context, url: () => origin + "/checkout",
      evaluate: async (fn, arg) => {current = id; return fn(arg);},
      _connection: {toImpl: () => ({delegate: {_targetId: target}})}};
    pages.push(p); return p;
  }
  global.chrome = {
    tabs: {getCurrent: async () => tabs.get(current), get: async id => tabs.get(id),
      query: async q => [...tabs.values()].filter(t =>
        q.windowId === undefined || t.windowId === q.windowId)},
    tabGroups: {get: async () => ({title: "fixture"})},
    debugger: {getTargets: async () => [2, 3].map(id => ({id: "new-" + id,
      type: "page", attached: !change.detached, tabId: change.foreign ? id + 100 : id})),
      sendCommand: async () => {throw Error("no new popup ownership");}}
  };
  const connector = page(1, "connector");
  const s = await newOwnedState(connector);
  const old = [2, 3].map(id => {
    tabs.set(id, {id, windowId: 5, groupId: 7, url: "https://sandbox.example.test/old"});
    const p = page(id, "old-" + id); s.created.add(p); s.ids.set(p, id); s.tabIds.add(id); return p;
  });
  s.task = old[1]; await s.snapshot(); // Checkpoint origins before replacement.
  for (const p of old) p.closed = !change.liveOld;
  const origin = change.crossOrigin ? "https://other.example.test" : "https://sandbox.example.test";
  const replacements = [3, 2].map(id => {
    tabs.get(id).url = origin + "/new";
    return page(id, "new-" + id, origin);
  });
  if (Object.keys(change).length) {
    await assert.rejects(() => s.snapshot(), /unproven_page_arrival/);
    assert.equal(s.created.has(replacements[0]), false);
    assert.equal(s.task, old[1]);
  } else {
    const snapshot = await s.snapshot();
    assert.equal(snapshot.workingPage, "live");
    assert.equal(s.task, replacements[0]);
    assert.equal(s.ids.get(replacements[0]), 3);
    assert.equal(s.ids.get(replacements[1]), 2);
    assert.equal(s.created.has(old[0]), false);
    assert.equal(s.created.has(old[1]), false);
    assert.deepEqual([...s.tabIds], [1, 2, 3]);
  }
}
(async () => {
  await scenario();
  for (const change of [{crossOrigin: true}, {foreign: true}, {detached: true}, {liveOld: true}]) await scenario(change);
  console.log("Simultaneous exact same-origin replacements accepted; cross-origin, foreign, detached and live-old cases refused.");
})().catch(e => {console.error(e); process.exitCode = 1;});
