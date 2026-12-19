// Expected never enters the page. Only per-call salted digests leave its main world.
async ({ salt, surface }) => {
  const PINS = {
    alexa_web: { origin: 'https://alexa.amazon.com', paths: null, hosts: ['alexa.amazon.com', 'www.amazon.com'] },
    alexa_history: { origin: 'https://www.amazon.com', paths: ['/alexa-privacy', '/alexaprivacysettings'], hosts: ['www.amazon.com'] },
  };
  const ACCOUNT_PATHS = ['/gp/css/homepage', '/gp/css/homepage.html', '/gp/your-account', '/your-account', '/gp/css/account-info', '/ax/account/manage', '/ap/cnep'];
  const TRUSTED_TAGS = new Set(['HEADER', 'NAV']);
  const TRUSTED_ROLES = new Set(['banner', 'navigation']);
  const EXCLUDED_TAGS = new Set(['MAIN', 'ARTICLE', 'ASIDE', 'FORM', 'DIALOG', 'TEMPLATE', 'IFRAME', 'TEXTAREA', 'SCRIPT', 'STYLE', 'NOSCRIPT']);
  const EXCLUDED_ROLES = new Set(['main', 'article', 'log', 'feed', 'dialog', 'complementary', 'textbox', 'document']);
  const EMAIL = /^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+$/;
  const GREETING = /^(?:hello|hi|hey|welcome)(?:,\s*|\s+)(.+?)[.!]?$/i;
  const under = (path, roots) => roots.some((r) => path === r || path.startsWith(r + '/'));
  const pin = PINS[surface];
  if (!pin) return { pinned: false };
  if (window.top !== window) return { pinned: true, top: false };
  if (location.origin !== pin.origin || (pin.paths && !under(location.pathname, pin.paths))) return { pinned: false };
  const norm = (s) => String(s || '').normalize('NFKC').replace(/\s+/g, ' ').trim();
  const role = (el) => String(el.getAttribute('role') || '').toLowerCase().trim();
  const editable = (el) => {
    const v = el.getAttribute('contenteditable');
    return v !== null && String(v).toLowerCase() !== 'false';
  };
  const inTrustedChrome = (anchor) => {
    let trusted = false;
    for (let el = anchor; el; el = el.parentElement) {
      if (EXCLUDED_TAGS.has(el.tagName) || EXCLUDED_ROLES.has(role(el)) || editable(el)) return false;
      if (el.getAttribute('aria-hidden') === 'true' || el.getAttribute('hidden') !== null) return false;
      const style = window.getComputedStyle(el);
      if (style.display === 'none' || style.visibility !== 'visible' || Number(style.opacity) === 0) return false;
      if (TRUSTED_TAGS.has(el.tagName) || TRUSTED_ROLES.has(role(el))) trusted = true;
    }
    return trusted && anchor.getClientRects().length > 0;
  };
  const accountControl = (anchor) => {
    let url;
    try {
      url = new URL(anchor.getAttribute('href'), location.href);
    } catch {
      return false;
    }
    return url.protocol === 'https:' && !url.username && !url.password && !url.port && pin.hosts.includes(url.hostname) && under(url.pathname, ACCOUNT_PATHS);
  };
  let overflow = false;
  const leaves = (root) => {
    const pending = [[root, 0]], out = [];
    let visited = 0;
    while (pending.length) {
      const [el, depth] = pending.pop();
      if (++visited > 128 || depth > 8) { overflow = true; break; }
      if (!inTrustedChrome(el)) continue;
      if (!el.children.length) out.push(el);
      else for (const child of el.children) pending.push([child, depth + 1]);
    }
    return out;
  };
  const bytes = new Uint8Array(salt.match(/../g).map((h) => parseInt(h, 16)));
  const key = await crypto.subtle.importKey('raw', bytes, { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
  const encoder = new TextEncoder();
  const digest = async (value) =>
    [...new Uint8Array(await crypto.subtle.sign('HMAC', key, encoder.encode(value.toLowerCase())))]
      .map((b) => b.toString(16).padStart(2, '0'))
      .join('');
  const seen = new Map();
  let controls = 0;
  let signedOut = false;
  const anchors = new Set();
  const roots = document.querySelectorAll('header,nav,[role="banner"],[role="navigation"]');
  if (roots.length > 16) overflow = true;
  for (const root of roots) {
    if (overflow) break;
    if (!inTrustedChrome(root)) continue;
    for (const anchor of root.querySelectorAll('a[href]')) {
      if (anchors.size === 128 && !anchors.has(anchor)) { overflow = true; break; }
      anchors.add(anchor);
    }
  }
  for (const anchor of anchors) {
    if (!inTrustedChrome(anchor) || !accountControl(anchor)) continue;
    if (controls === 128) { overflow = true; break; }
    controls += 1;
    for (const leaf of leaves(anchor)) {
      const text = norm(leaf.textContent);
      if (!text || text.length > 254) continue;
      let kind = null;
      let value = null;
      if (EMAIL.test(text)) {
        kind = 'email';
        value = text;
      } else {
        const greeting = text.match(GREETING);
        if (!greeting) continue;
        const name = norm(greeting[1]);
        if (/^sign\s*in\b/i.test(name)) {
          signedOut = true;
          continue;
        }
        if (!name || name.length > 80 || name.includes('@')) continue;
        kind = 'display_name';
        value = name;
      }
      const d = await digest(value);
      seen.set(kind + ':' + d, { kind, digest: d });
      if (seen.size > 128) { overflow = true; break; }
    }
    if (overflow) break;
  }
  return { pinned: true, top: true, controls, signedOut, overflow, candidates: [...seen.values()].slice(0, 128) };
}
