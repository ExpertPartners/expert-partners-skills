// Browser metadata only. No debugger, content scripts, cookies or website data.
const host = 'com.expertpartners.browser_tab_observer';
const openers = new Map();
const births = new Map();
const bornWindows = new Set();
const aiWindows = new Set();
let port;
let profile;
let timer;
let reconnect;
let connecting = false;

function shape(tab) {
  if (Number.isInteger(tab.openerTabId)) openers.set(tab.id, tab.openerTabId);
  const scheme = (tab.url || tab.pendingUrl || '').split(':', 1)[0];
  let anchor;
  let aiClient;
  const url = tab.url || tab.pendingUrl || '';
  if (/^(?:about:blank#|https:\/\/example\.com\/#)ep-native-[a-f0-9]{32}$/.test(url)) anchor = url;
  try {
    const parsed = new URL(url);
    if (parsed.protocol === 'chrome-extension:' && parsed.hostname === 'mmlmfjhmonkocbjadbfplnigmagldckm'
      && parsed.pathname === '/connect.html') {
      const client = JSON.parse(parsed.searchParams.get('client'));
      if (/^EP .+\[[a-f0-9]{8}\]$/.test(client?.name)) aiClient = client.name;
    }
  } catch { /* Other URLs never enter ownership records. */ }
  return { tabId: tab.id, windowId: tab.windowId, anchor, aiClient,
    aiWindow: aiWindows.has(tab.windowId),
    openerTabId: openers.get(tab.id) ?? null,
    birthWindowId: births.get(tab.id) ?? null,
    urlClass: ['https', 'http'].includes(scheme) ? scheme
      : scheme === 'chrome-extension' ? 'extension'
        : scheme === 'about' ? 'blank' : 'other' };
}

async function snapshot() {
  if (!port || !profile) return;
  try {
    const tabs = (await chrome.tabs.query({})).map(shape);
    for (const tab of tabs) {
      if (tab.aiClient && bornWindows.has(tab.windowId)
        && tabs.filter(other => other.windowId === tab.windowId).length === 1) aiWindows.add(tab.windowId);
      tab.aiWindow = aiWindows.has(tab.windowId);
    }
    const live = new Set(tabs.map(tab => tab.tabId));
    for (const id of openers.keys()) if (!live.has(id)) openers.delete(id);
    for (const id of births.keys()) if (!live.has(id)) births.delete(id);
    port.postMessage({ profile, tabs, protocol: 2 });
  } catch { /* A disconnect schedules a fresh complete census. */ }
}

function schedule() {
  clearTimeout(timer);
  timer = setTimeout(snapshot, 80);
}

async function closeOwned(message) {
  if (!message?.ok || !Array.isArray(message.close_tabs)) return;
  for (const command of message.close_tabs.slice(0, 256)) {
    if (!Number.isInteger(command.tabId) || !Number.isInteger(command.windowId)) continue;
    try {
      const tab = await chrome.tabs.get(command.tabId);
      if (tab.windowId === command.windowId && shape(tab).urlClass === command.urlClass) {
        await chrome.tabs.remove(tab.id);
      }
    } catch { /* Already absent or changed tabs are reconciled in a fresh census. */ }
  }
  if (message.close_tabs.length) await snapshot();
}

async function connect() {
  if (port || connecting) return;
  connecting = true;
  try {
  clearTimeout(reconnect);
  const stored = await chrome.storage.local.get('profileInstance');
  profile = stored.profileInstance || crypto.randomUUID().replaceAll('-', '');
  if (!stored.profileInstance) await chrome.storage.local.set({ profileInstance: profile });
  port = chrome.runtime.connectNative(host);
  port.onMessage.addListener(message => { void closeOwned(message); });
  port.onDisconnect.addListener(() => {
    void chrome.runtime.lastError;
    port = undefined;
    reconnect = setTimeout(connect, 3000);
  });
  await snapshot();
  } finally {
    connecting = false;
  }
}

chrome.tabs.onCreated.addListener(tab => { births.set(tab.id, tab.windowId); shape(tab); schedule(); });
chrome.tabs.onUpdated.addListener((_id, _change, tab) => { shape(tab); schedule(); });
chrome.tabs.onAttached.addListener(schedule);
chrome.tabs.onRemoved.addListener(schedule);
chrome.windows.onCreated.addListener(window => { bornWindows.add(window.id); schedule(); });
chrome.runtime.onStartup.addListener(() => { void connect(); });
chrome.runtime.onInstalled.addListener(() => { void connect(); });
setInterval(snapshot, 30000);
void connect();
