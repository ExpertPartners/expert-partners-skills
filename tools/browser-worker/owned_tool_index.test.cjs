"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const source = fs.readFileSync(path.join(__dirname,
  "../../plugins/operating-doctrine/skills/browser-automation/scripts/owned_pages.js"), "utf8");
const newOwnedState = vm.runInThisContext(source + ";newOwnedState");
(async () => {
  const pages = [], context = {pages: () => pages};
  const connector = {context: () => context, isClosed: () => false,
    evaluate: async (fn, arg) => fn(arg)};
  pages.push(connector);
  global.chrome = {
    tabs: {getCurrent: async () => ({id: 1, windowId: 5, groupId: 7}),
      query: async () => [{id: 1, windowId: 5, groupId: 7}]},
    tabGroups: {get: async () => ({title: "fixture"})}
  };
  const s = await newOwnedState(connector);
  const task = {isClosed: () => false};
  pages.push(task); s.created.add(task); s.ids.set(task, 2); s.tabIds.add(2);
  const foreign = {isClosed: () => false};
  // MCP ordering differs from SDK ordering after a reannounced target.
  let toolTabs = [{page: task}, {page: connector}, {page: foreign}];
  connector[Symbol("Tab")] = {captureSnapshot() {}, context: {tabs: () => toolTabs}};
  assert.equal(pages.indexOf(task), 1);
  assert.equal(s.toolIndex(task), 0);
  assert.equal(s.toolIndex(connector), 1);
  assert.throws(() => s.toolIndex(foreign), /owned_page_selection_failed/);
  toolTabs = [{page: task}, {page: task}, {page: connector}];
  assert.throws(() => s.toolIndex(task), /owned_page_selection_failed/);
  toolTabs = [{page: connector}];
  assert.throws(() => s.toolIndex(task), /owned_page_selection_failed/);
  console.log("Tool selection follows exact owned Page identity; foreign, duplicate and missing wrappers refused.");
})().catch(e => {console.error(e); process.exitCode = 1;});
