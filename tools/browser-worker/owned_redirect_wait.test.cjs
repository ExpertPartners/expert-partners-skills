"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const source = fs.readFileSync(path.join(__dirname,
  "../../plugins/operating-doctrine/skills/browser-automation/scripts/owned_pages.js"), "utf8");

async function scenario(readyAfter) {
  let current = 1, polls = 0, waits = 0;
  const tabs = new Map([[1, {id: 1, windowId: 5, groupId: 7}],
    [2, {id: 2, windowId: 5, groupId: 7, url: "https://sandbox.example.test/pay"}]]);
  const pages = [];
  const context = {pages: () => pages.filter(p => !p.closed)};
  function page(id, closed = false) {
    const p = {closed, context: () => context, isClosed: () => p.closed,
      url: () => tabs.get(id).url, opener: async () => null,
      evaluate: async (fn, arg) => {current = id; return fn(arg);},
      _connection: {toImpl: () => ({delegate: {_targetId: "target-" + id}})}};
    pages.push(p); return p;
  }
  const chrome = {
    tabs: {getCurrent: async () => tabs.get(current), get: async id => tabs.get(id),
      query: async () => {
        polls++;
        if (polls >= readyAfter) {
          tabs.get(2).status = "complete";
          if (!pages.some(p => p !== old && p._connection.toImpl().delegate._targetId === "target-2")) page(2);
        }
        return [...tabs.values()];
      }},
    tabGroups: {get: async () => ({title: "fixture"})},
    debugger: {getTargets: async () => [{id: "target-2", tabId: 2, type: "page", attached: true}]}
  };
  const sandbox = {chrome, URL, setTimeout: fn => {waits++; fn();}};
  const newOwnedState = vm.runInNewContext(source + ";newOwnedState", sandbox);
  const connector = page(1);
  // newOwnedState's initial window census must contain only its connector.
  const taskTab = tabs.get(2); tabs.delete(2);
  const s = await newOwnedState(connector);
  tabs.set(2, taskTab);
  const old = page(2, true);
  s.task = old; s.created.add(old); s.ids.set(old, 2); s.tabIds.add(2);
  polls = 0;
  const candidate = await s.navigationReplacement(null);
  assert.equal(s.task, old, "observation must not change the working page before policy");
  if (Number.isFinite(readyAfter)) {
    assert.equal(candidate.targetId, "target-2");
    assert.ok(waits >= 15, "must survive the previous ten-probe limit");
    await s.navigationReplacement(candidate);
    assert.notEqual(s.task, old);
    assert.equal(s.ids.get(s.task), 2);
    assert.deepEqual([...s.tabIds], [1, 2]);
  } else {
    assert.equal(candidate, null);
    assert.equal(waits, 50, "a missing reannouncement remains bounded");
    assert.equal(s.task, old);
  }
}
(async () => {
  await scenario(16);
  await scenario(Infinity);
  console.log("Owned redirect: delayed exact target recovered; missing target timed out without replay.");
})().catch(e => {console.error(e); process.exitCode = 1;});
