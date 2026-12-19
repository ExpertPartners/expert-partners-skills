const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { webcrypto, createHmac } = require('node:crypto');
const source = fs.readFileSync(path.join(__dirname, '../../plugins/operating-doctrine/skills/browser-automation/scripts/identity_probe.js'), 'utf8');
const salt = '12'.repeat(32);
const digest = value => createHmac('sha256', Buffer.from(salt, 'hex')).update(value).digest('hex');
class Element {
  constructor(tag, attrs = {}, text = '', children = []) {
    this.tagName = tag.toUpperCase(); this.attrs = attrs; this.text = text; this.children = children;
    for (const child of children) child.parentElement = this;
  }
  getAttribute(key) { return Object.hasOwn(this.attrs, key) ? this.attrs[key] : null; }
  get textContent() { if (this.attrs.forbidText) throw Error('unrelated content read'); return this.text; }
  getClientRects() { return this.attrs.noRect ? [] : [{}]; }
  querySelectorAll(selector) {
    assert.equal(selector, 'a[href]');
    const out = [];
    const visit = el => { for (const child of el.children) { if (child.tagName === 'A' && child.getAttribute('href') !== null) out.push(child); visit(child); } };
    visit(this); return out;
  }
}
const el = (tag, attrs, text, children) => new Element(tag, attrs, text, children);
const account = (text, attrs = {}, children = []) => el('a', { href: '/gp/css/homepage.html', ...attrs }, text, children);
const control = (text, attrs = {}, children = []) => account(text, { href: '/gp/your-account', ...attrs }, children);
const nav = children => el('nav', {}, '', children);
async function probe(roots, options = {}) {
  const win = { getComputedStyle: e => ({ display: e.attrs.display || 'block', visibility: e.attrs.visibility || 'visible', opacity: e.attrs.opacity ?? '1' }) };
  win.top = options.frame ? {} : win;
  const location = new URL(options.url || 'https://alexa.amazon.com/');
  const document = { querySelectorAll(selector) { assert.equal(selector, 'header,nav,[role="banner"],[role="navigation"]'); return roots; } };
  const fn = vm.runInNewContext('(' + source + ')', { window: win, document, location, crypto: webcrypto, TextEncoder, URL });
  return JSON.parse(JSON.stringify(await fn({ salt, surface: options.surface || 'alexa_web' })));
}
test('verified account fields produce digests only, not text or expected', async () => {
  const out = await probe([nav([control('owner@example.invalid'), control('Hello, Fixture Person')])]);
  assert.deepEqual(out.candidates.sort((a,b) => a.kind.localeCompare(b.kind)), [
    { kind: 'display_name', digest: digest('fixture person') },
    { kind: 'email', digest: digest('owner@example.invalid') },
  ]);
  assert.equal(out.controls, 2);
  assert.equal(JSON.stringify(out).includes('Fixture'), false);
  assert.equal(JSON.stringify(out).includes('@'), false);
});
test('normalizes field text and deduplicates identical controls', async () => {
  const out = await probe([nav([control('Hello, Ｆixture   Person'), control('Hello, Fixture Person')])]);
  assert.deepEqual(out.candidates, [{ kind: 'display_name', digest: digest('fixture person') }]);
});
test('different verified fields remain ambiguous and signed-out is explicit', async () => {
  const out = await probe([nav([control('Hello, First'), control('Hello, Second'), control('Hello, sign in')])]);
  assert.equal(out.candidates.length, 2);
  assert.equal(out.signedOut, true);
});
test('rejects spoofed, content, form, hidden and non-account controls', async () => {
  for (const tag of ['main', 'article', 'aside', 'form', 'dialog', 'textarea']) {
    const root = nav([control('Hello, Spoof')]); el(tag, {}, '', [root]);
    assert.deepEqual((await probe([root])).candidates, []);
  }
  for (const attrs of [
    { href: 'https://www.amazon.com.evil.invalid/gp/your-account' },
    { href: 'https://www.amazon.com:444/gp/your-account' },
    { href: 'https://evil@www.amazon.com/gp/your-account' },
    { href: '/unrelated' }, { href: '/gp/your-account-spoof' },
    { contenteditable: 'true' }, { 'aria-hidden': 'true' }, { hidden: '' },
    { display: 'none' }, { visibility: 'hidden' }, { opacity: '0' }, { noRect: true },
    { role: 'log' }, { role: 'feed' },
  ]) {
    assert.deepEqual((await probe([nav([control('Hello, Spoof', attrs)])])).candidates, [], JSON.stringify(attrs));
  }
  for (const attrs of [{ hidden: '' }, { contenteditable: '' }, { display: 'none' }, { role: 'textbox' }]) {
    const child = el('span', attrs, '', [el('span', {}, 'Hello, Spoof')]);
    assert.deepEqual((await probe([nav([control('', {}, [child])])])).candidates, []);
  }
  assert.deepEqual((await probe([nav([control('History says Hello, Spoof'), control('owner@example.invalid extra')])])).candidates, []);
});
test('never reads text in unrelated chrome or in page content', async () => {
  const unrelated = control('', { href: '/history', forbidText: true });
  const main = nav([control('', { forbidText: true })]); el('main', {}, '', [main]);
  assert.deepEqual((await probe([nav([unrelated]), main])).candidates, []);
});
test('pins origin, surface path and top frame before DOM discovery', async () => {
  const poisoned = { getClientRects() { throw Error('DOM accessed'); } };
  for (const options of [
    { url: 'https://alexa.amazon.com.evil.invalid/' },
    { url: 'http://alexa.amazon.com/' },
    { url: 'https://www.amazon.com/', surface: 'alexa_history' },
    { url: 'https://www.amazon.com/alexa-privacy-spoof', surface: 'alexa_history' },
  ]) assert.deepEqual(await probe([poisoned], options), { pinned: false });
  assert.deepEqual(await probe([poisoned], { frame: true }), { pinned: true, top: false });
  assert.equal((await probe([nav([control('owner@example.invalid')])], { url: 'https://www.amazon.com/alexaprivacysettings', surface: 'alexa_history' })).candidates.length, 1);
});
test('fails closed at bounded discovery limits rather than accepting a prefix', async () => {
  assert.equal((await probe(Array.from({ length: 17 }, () => nav([])))).overflow, true);
  assert.equal((await probe([nav(Array.from({ length: 129 }, () => control('Hello, Same')))])).overflow, true);
  let child = el('span', {}, 'Hello, Deep');
  for (let i=0; i<10; i++) child = el('span', {}, '', [child]);
  assert.equal((await probe([nav([control('', {}, [child])])])).overflow, true);
});
