void (async () => {
  const nonce = location.hash.slice(1);
  if (!/^[a-f0-9]{32}$/.test(nonce)) return;
  const prior = await chrome.storage.local.get('lastRefreshNonce');
  if (prior.lastRefreshNonce === nonce) {
    document.title = 'AI tab cleanup refreshed';
    return;
  }
  // Local storage survives extension reload, preventing a reopened page loop.
  await chrome.storage.local.set({ lastRefreshNonce: nonce });
  chrome.runtime.reload();
})();
