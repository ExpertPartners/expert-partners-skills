void (async () => {
  const root = await chrome.tabs.getCurrent();
  const child = await chrome.tabs.create({ windowId: root.windowId,
    openerTabId: root.id, url: 'about:blank', active: false });
  await chrome.windows.create({ tabId: child.id, focused: false });
  document.title = 'AI tab ownership proof ready';
})();
