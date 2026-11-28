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
  const tabs = new Map([[1, {id: 1, windowId: 5, groupId: 7}]]);
  const pages = [];
  const commands = [];
  const context = {pages: () => pages, newPage: () => {throw Error("not used");}};
  function page(id) {
    const p = {context: () => context, isClosed: () => false, opener: async () => null,
      url: () => "https://sandbox.example.test/checkout",
      evaluate: async (fn, arg) => {current = id; return fn(arg);},
      _connection: {toImpl: () => ({delegate: {_targetId: "target-" + id}})}};
    pages.push(p); return p;
  }
  global.chrome = {
    tabs: {getCurrent: async () => tabs.get(current), get: async id => tabs.get(id),
      query: async q => [...tabs.values()].filter(t =>
        (q.windowId === undefined || t.windowId === q.windowId) &&
        (q.groupId === undefined || t.groupId === q.groupId))},
    tabGroups: {get: async () => ({title: "fixture"})},
    debugger: {getTargets: async () => [...tabs.values()].map(t => ({
      id: "target-" + t.id, tabId: t.id, type: "page",
      attached: t.id !== 3 || !change.detached})),
      sendCommand: async (target, method) => {
        commands.push(method); assert.equal(method, "Target.getTargetInfo");
        assert.equal(target.tabId, 3);
        if (change.unavailable) throw Error("unavailable");
        return {targetInfo: {type: "page", targetId: change.target || "target-3",
          openerId: change.opener || "target-2"}};
      }}
  };
  const connector = page(1);
  const s = await newOwnedState(connector);
  tabs.set(2, {id: 2, windowId: 5, groupId: 7});
  const parent = page(2);
  s.created.add(parent); s.ids.set(parent, 2); s.tabIds.add(2); s.task = parent;
  tabs.set(3, {id: 3, windowId: change.window || 5, groupId: change.group || 7});
  const popup = page(3); // No SDK or Chrome openerTabId, as with the native PayPal iframe.
  if (Object.keys(change).length) {
    await assert.rejects(() => s.snapshot(), /unproven_page_arrival/);
    assert.equal(s.ids.has(popup), false);
    assert.equal(s.tabIds.has(3), false);
  } else {
    assert.deepEqual((await s.snapshot()).tabIds, [1, 2, 3]);
    assert.equal(s.ids.get(popup), 3);
    assert.equal(s.created.has(popup), true);
    assert.deepEqual((await s.snapshot()).tabIds, [1, 2, 3]);
    assert.deepEqual(commands, ["Target.getTargetInfo"]);
  }
}
(async () => {
  await scenario();
  for (const change of [{opener: "foreign-target"}, {opener: "target-1"},
    {target: "wrong-target"}, {window: 8}, {group: 9}, {detached: true}, {unavailable: true}])
    await scenario(change);
  console.log("Native popup ownership: owned opener accepted; seven unproven cases refused.");
})().catch(e => {console.error(e); process.exitCode = 1;});
