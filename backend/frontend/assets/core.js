/* Nore: requests, login, router, shell and shared helpers. Loaded after texts.js. */

// Opened straight from disk the page has no server of its own
const API = window.location.protocol === 'file:' ? 'http://localhost:8000/api' : window.location.origin + '/api';

function escHtml(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}
function safeUrl(u) {
  try { const p = new URL(u, window.location.origin); return (p.protocol === 'https:' || p.protocol === 'http:') ? u : '#'; }
  catch { return '#'; }
}
function imageUrl(src) {
  if (!src) return '';
  if (src.startsWith('/')) return src;
  return `/api/image?url=${encodeURIComponent(src)}`;
}
function firstImage(p = {}) {
  const candidates = [p.images, p.image_urls, p.image_url, p.photo_link, p.raw_data?.images, p.raw_data?.image_url];
  for (const value of candidates) {
    if (Array.isArray(value)) { const found = value.find(Boolean); if (found) return String(found); }
    else if (typeof value === 'string' && value.trim()) {
      const t = value.trim();
      if (t.startsWith('[')) { try { const parsed = JSON.parse(t); const f = Array.isArray(parsed) ? parsed.find(Boolean) : ''; if (f) return String(f); } catch(e) {} }
      return t;
    }
  }
  return '';
}
// Chrome has no Georgian day and month names of its own
const KA_DAYS = ['კვირა', 'ორშაბათი', 'სამშაბათი', 'ოთხშაბათი', 'ხუთშაბათი', 'პარასკევი', 'შაბათი'];
const KA_MONTHS = ['იანვარი', 'თებერვალი', 'მარტი', 'აპრილი', 'მაისი', 'ივნისი', 'ივლისი', 'აგვისტო', 'სექტემბერი', 'ოქტომბერი', 'ნოემბერი', 'დეკემბერი'];
function _kaDate(d, o) {
  const cut = (name, how) => how === 'long' ? name : name.slice(0, 3);
  const day = [o.weekday && cut(KA_DAYS[d.getDay()], o.weekday), [o.day && d.getDate(), o.month && cut(KA_MONTHS[d.getMonth()], o.month)].filter(Boolean).join(' ')].filter(Boolean).join(', ');
  return [day, o.hour && `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`].filter(Boolean).join(', ');
}
function fmtDate(iso, options = { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }) {
  if (!iso) return '';
  try { return lang === 'ka' ? _kaDate(new Date(iso), options) : new Date(iso).toLocaleString('en-GB', options); } catch(e) { return iso; }
}
function fmtTime(iso) { return fmtDate(iso, { hour: '2-digit', minute: '2-digit' }); }
function isToday(iso) { return new Date(iso).toDateString() === new Date().toDateString(); }
function shortTime(iso) { return isToday(iso) ? fmtTime(iso) : fmtDate(iso, { month: 'short', day: 'numeric' }); }
function money(v) { const n = Number(v || 0); return `${n.toLocaleString('en-US', { minimumFractionDigits: Number.isInteger(n) ? 0 : 2, maximumFractionDigits: 2 })} ₾`; }
function ago(iso) {
  const min = Math.max(1, Math.round((Date.now() - new Date(iso)) / 60000));
  if (min < 60) return t('ago.min', { n: min });
  return min < 1440 ? t('ago.hour', { n: Math.round(min / 60) }) : t('ago.day', { n: Math.round(min / 1440) });
}
function debounce(fn, ms) { let timer; return (...a) => { clearTimeout(timer); timer = setTimeout(() => fn(...a), ms); }; }
const $ = id => document.getElementById(id);

// ── Icons ───────────────────────────────────────────────────────────────────
const _svg = (d, extra = '') => `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" ${extra}>${d}</svg>`;
const IC = {
  out:       _svg('<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/>'),
  back:      _svg('<path d="M19 12H5M12 19l-7-7 7-7"/>'),
  send:      _svg('<path d="M12 19V5M5 12l7-7 7 7"/>'),
  plus:      _svg('<path d="M12 5v14M5 12h14"/>'),
  photo:     _svg('<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="1.8"/><path d="m4 18 5-4 4 3 3-2 4 3"/>'),
  tag:       _svg('<path d="M20.6 13.4 13.4 20.6a2 2 0 0 1-2.8 0L3 13V3h10l7.6 7.6a2 2 0 0 1 0 2.8z"/><circle cx="7.5" cy="7.5" r="1.2"/>'),
  cook:      _svg('<path d="M6 13.9A4 4 0 1 1 7.4 6.1a5 5 0 0 1 9.2 0A4 4 0 1 1 18 13.9V20H6z"/><path d="M6 17h12"/>'),
  globe:     _svg('<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.5 2.7 3.8 5.7 3.8 9s-1.3 6.3-3.8 9c-2.5-2.7-3.8-5.7-3.8-9S9.5 5.7 12 3z"/>'),
  dots:      _svg('<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>'),
  bag:       _svg('<path d="M5 8h14l1 13H4z"/><path d="M8.5 11V7a3.5 3.5 0 0 1 7 0v4"/>'),
  box:       _svg('<path d="m12 3 8 4.5v9L12 21l-8-4.5v-9z"/><path d="m4 7.5 8 4.5 8-4.5M12 12v9M8 5.2l8 4.6"/>'),
  search:    _svg('<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/>'),
  chat:      _svg('<path d="M12 3a9 9 0 1 1-4.3 16.9L3 21l1.2-4.6A9 9 0 0 1 12 3z"/><path d="M8.5 10.5h7M8.5 14h4"/>'),
  clock:     _svg('<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>'),
  calendar:  _svg('<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>'),
  next:      _svg('<path d="M5 12h14M13 6l6 6-6 6"/>'),
  up:        _svg('<path d="M7 17 17 7M8 7h9v9"/>'),
  down:      _svg('<path d="m7 7 10 10M17 8v9H8"/>'),
  chevron:   _svg('<path d="m6 9 6 6 6-6"/>'),
  phone:     _svg('<path d="M5 3h4l2 5-2.5 1.5a12 12 0 0 0 6 6L16 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 5a2 2 0 0 1 2-2z"/>'),
  instagram: _svg('<rect x="3" y="3" width="18" height="18" rx="5"/><circle cx="12" cy="12" r="4"/><path d="M17 7h.01"/>'),
  home:      _svg('<path d="M3 11.5 12 4l9 7.5"/><path d="M5 10v10h14V10"/>'),
  review:    _svg('<rect x="3" y="4" width="18" height="16" rx="2"/><path d="m8 12 3 3 5-6"/>'),
  posts:     _svg('<path d="M22 2 11 13"/><path d="m22 2-7 20-4-9-9-4 20-7z"/>'),
  inbox:     _svg('<path d="M22 12h-6l-2 3h-4l-2-3H2"/><path d="M5.5 5.1 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.5-6.9A2 2 0 0 0 16.7 4H7.3a2 2 0 0 0-1.8 1.1z"/>'),
  brands:    _svg('<path d="M12 2 2 7l10 5 10-5-10-5z"/><path d="m2 17 10 5 10-5"/><path d="m2 12 10 5 10-5"/>'),
  scans:     _svg('<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/>'),
  analytics: _svg('<path d="M18 20V10M12 20V4M6 20v-6"/>'),
  assistant: _svg('<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>'),
  settings:  _svg('<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 0 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 0 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 0 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 0 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>'),
  check:     `<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>`,
  bolt:      _svg('<path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z"/>'),
  spark:     _svg('<path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M5.6 18.4l2.1-2.1M16.3 7.7l2.1-2.1"/>'),
  // stage icons
  st_scan:   _svg('<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/>'),
  st_score:  _svg('<path d="M12 3l2.6 5.3 5.9.9-4.3 4.1 1 5.9L12 16.4 6.8 19.2l1-5.9L3.5 9.2l5.9-.9z"/>'),
  st_approve:_svg('<path d="m4 12 5 5L20 6"/>'),
  st_clean:  _svg('<path d="M15 3 5 13l-1 5 5-1L19 7z"/><path d="m14 4 6 6"/>'),
  st_post:   _svg('<path d="M22 2 11 13"/><path d="m22 2-7 20-4-9-9-4 20-7z"/>'),
  st_reply:  _svg('<path d="M21 11.5a8.4 8.4 0 0 1-9 8.4 8.6 8.6 0 0 1-3.8-.9L3 21l2-4.8A8.4 8.4 0 1 1 21 11.5z"/>'),
  warn:      _svg('<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4M12 17h.01"/>'),
  x:         _svg('<path d="M18 6 6 18M6 6l12 12"/>'),
  ext:       _svg('<path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><path d="M15 3h6v6M10 14 21 3"/>'),
};


// ── State ───────────────────────────────────────────────────────────────────
let currentPage = '';
let currentTab  = null;
let settingsData = {};
let inboxCounts = {};
let bestSeller = null;
let _isLoggedOut = false;

// ── Messages on top of the page ─────────────────────────────────────────────
function toast(msg, type = 'success', ms = 3200) {
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  el.setAttribute('role', type === 'error' ? 'alert' : 'status');
  el.textContent = msg;
  const box = $('toast-container');
  box.appendChild(el);
  try { if (box.matches(':popover-open')) box.hidePopover(); box.showPopover(); } catch(e) {}   // above an open panel
  setTimeout(() => { el.classList.add('out'); setTimeout(() => el.remove(), 250); }, ms);
}
function apiErrorMessage(text, status) {
  if (!text) return t('error.server');
  try {
    const parsed = JSON.parse(text);
    const detail = parsed.detail ?? parsed.message ?? parsed.error;
    if (typeof detail === 'string') return tServer(detail);
    if (detail?.message) return tServer(detail.message);
    if (Array.isArray(detail)) return t('error.fields');
  } catch(e) {}
  return status >= 500 ? t('error.server') : text;
}

// A panel over the page. On a phone it covers the whole screen.
function openSheet(title, html, onclose, { stay = false } = {}) {
  closeSheet();
  const el = document.createElement('dialog');
  el.id = 'sheet';
  el.innerHTML = `<div class="sheet-hd"><h2>${escHtml(title)}</h2><button class="icon-btn" onclick="closeSheet()" aria-label="${t('close')}">${IC.x}</button></div><div class="sheet-body">${html}</div>`;
  el.addEventListener('close', () => { el.remove(); onclose?.(); });
  el.addEventListener('click', e => { if (e.target === el && !stay) closeSheet(); });
  document.body.appendChild(el);
  el.showModal();
  return el;
}
function closeSheet() { const el = $('sheet'); if (el) { el.close(); el.remove(); } }

// ── Requests ────────────────────────────────────────────────────────────────
const _cache = {};
const CACHE_TTL = { stats: 30000, products: 60000, analytics: 45000, default: 30000 };
function _cacheTtl(path) {
  if (path.includes('/stats')) return CACHE_TTL.stats;
  if (path.includes('/products')) return CACHE_TTL.products;
  if (path.includes('/analytics')) return CACHE_TTL.analytics;
  return CACHE_TTL.default;
}
function _cacheGet(path) { const e = _cache[path]; if (!e) return null; if (Date.now() - e.ts > _cacheTtl(path)) { delete _cache[path]; return null; } return e.data; }
function _cacheSet(path, data) { _cache[path] = { ts: Date.now(), data }; }
function _cacheInvalidate(...patterns) { for (const pat of patterns) Object.keys(_cache).forEach(k => { if (k.includes(pat)) delete _cache[k]; }); }
async function cachedApi(path) { const hit = _cacheGet(path); if (hit !== null) return hit; const data = await api(path); _cacheSet(path, data); return data; }

const TOKEN_KEY = 'dropos_admin_token';
function loadScript(src) { return new Promise((ok, bad) => { const el = document.createElement('script'); el.src = src; el.onload = ok; el.onerror = bad; document.body.appendChild(el); }); }
function getToken() { return localStorage.getItem(TOKEN_KEY); }
function setToken(value) { localStorage.setItem(TOKEN_KEY, value); }
function clearToken() { localStorage.removeItem(TOKEN_KEY); }

async function request(path, opts = {}) {
  const token = getToken();
  let r;
  try { r = await fetch(API + path, { ...opts, headers: { ...opts.headers, ...(token ? { Authorization: `Bearer ${token}` } : {}) } }); }
  catch(e) { throw new Error(t('error.offline')); }
  if (r.status === 401) {
    clearToken();
    if (!_isLoggedOut) { _isLoggedOut = true; currentPage = 'login'; renderPage(); }
    throw new Error('Unauthorized');
  }
  if (!r.ok) throw Object.assign(new Error(apiErrorMessage(await r.text().catch(() => ''), r.status)), { status: r.status });
  return r;
}
// quiet: for refreshes the user did not ask for
async function api(path, method = 'GET', body = null, { quiet = false } = {}) {
  try {
    const r = await request(path, { method, ...(body === null ? {} : { body: JSON.stringify(body), headers: { 'Content-Type': 'application/json' } }) });
    return await r.json();
  } catch(e) {
    if (e.message !== 'Unauthorized' && !_isLoggedOut && !quiet) toast(e.message, 'error', 5000);
    throw e;
  }
}

async function refreshStats() {
  try { inboxCounts = (await api('/inbox/counts', 'GET', null, { quiet: true })); } catch(e) { return; }
  if (ADVANCED_PAGES.length) await refreshAdvancedStats();
  renderSidebar();
}
async function loadBestSeller() {
  try { bestSeller = (await api('/best-seller', 'GET', null, { quiet: true })).best_seller; } catch(e) { return; }
  renderSidebar();
}

// ── Pages and router ────────────────────────────────────────────────────────
const PAGES = [
  { id: 'overview', icon: 'home' },
  { id: 'inbox',    icon: 'chat' },
  { id: 'orders',   icon: 'bag', tabs: ['open', 'shipped', 'all'] },
  { id: 'products', icon: 'box' },
  { id: 'cook',     icon: 'search', tabs: ['find', 'saved'] },
  { id: 'posts',    icon: 'photo' },
];
const ADVANCED_PAGES = [];   // filled by advanced.js when the shop has it
const HIDDEN_PAGES = [{ id: 'settings', icon: 'settings', tabs: ['shop', 'instagram', 'replies', 'account'] }];
const PAGE_RENDERERS = {};
function registerPage(id, fn) { PAGE_RENDERERS[id] = fn; }

// Old addresses. The second table is for shops without the advanced tools.
const VIEW_ALIASES = {
  dashboard: ['home'], tools: ['home'],
  queue: ['review', 'queue'], textEdit: ['review', 'textEdit'], REJECTED: ['review', 'rejected'],
  REVIEWED: ['catalog', 'queue'], LIVE: ['catalog', 'posted'],
  scan: ['scans', 'new'], pipeline: ['scans', 'history'], chat: ['assistant'],
};
const SIMPLE_ALIASES = {
  home: ['overview'], review: ['cook', 'find'], catalog: ['posts'], scans: ['cook', 'find'], brands: ['settings'], analytics: ['overview'],
  assistant: ['inbox'], curation: ['settings'], automation: ['settings', 'replies'], system: ['settings'],
};

function pageDef(id) { return PAGES.find(p => p.id === id) || ADVANCED_PAGES.find(p => p.id === id) || HIDDEN_PAGES.find(p => p.id === id); }
function pageLabel(def) { return def.label || t(`nav.${def.id}`); }
function tabIds(def) { return (def.tabs || []).map(x => Array.isArray(x) ? x[0] : x); }

function _resolve(page, tab) {
  if (typeof page === 'string' && page.includes(':')) [page, tab] = page.split(':');
  if (page === 'settings' && ['curation', 'automation'].includes(tab)) [page, tab] = [tab, null];
  if (page === 'posts' && tab === 'all') [page, tab] = ['catalog', 'all'];
  if (VIEW_ALIASES[page]) { const [p, x] = VIEW_ALIASES[page]; page = p; tab = tab || x; }
  if (!pageDef(page) && SIMPLE_ALIASES[page]) [page, tab] = SIMPLE_ALIASES[page];
  if (page === 'cook' && tab === 'on_sale') [page, tab] = ['products', null];
  if (typeof page !== 'string' || !page) page = 'overview';
  const def = pageDef(page) || PAGES[0], ids = tabIds(def);
  if (ids.length && !ids.includes(tab)) tab = ids[0];
  if (!ids.length && !def.free) tab = null;
  return [def.id, tab || null];
}

function navigate(page, tab = null, { replace = false } = {}) {
  [page, tab] = _resolve(page, tab);
  const hash = `#${page}${tab ? '/' + tab : ''}`;
  if (location.hash !== hash) { try { history[replace ? 'replaceState' : 'pushState'](null, '', hash); } catch(e) {} }
  _show(page, tab);
}
function _show(page, tab) {
  closeSheet();
  if (typeof leaveAdvancedPage === 'function') leaveAdvancedPage();
  currentPage = page; currentTab = tab;
  renderSidebar();
  $('main').scrollTop = 0;
  renderPage();
}
function _fromHash() { return _resolve(...decodeURIComponent(location.hash.replace(/^#/, '') || 'overview').split('/')); }
window.addEventListener('popstate', () => { if (currentPage && currentPage !== 'login') _show(..._fromHash()); });
function switchTab(tab) { navigate(currentPage, tab); }

function setTitle(title, sub = '') { $('page-title').textContent = title; $('page-sub').textContent = sub || ''; }
function setActions(html) { $('topbar-actions').innerHTML = html || ''; }

function tabBar(pageId, counts = {}) {
  const def = pageDef(pageId); if (!def?.tabs) return '';
  return `<div class="tabs" role="tablist">${def.tabs.map(x => {
    const [id, label] = Array.isArray(x) ? x : [x, t(`${pageId}.tab.${x}`)];
    return `<button class="tab ${id === currentTab ? 'active' : ''}" role="tab" aria-selected="${id === currentTab}" onclick="switchTab('${id}')">${escHtml(label)}${counts[id] ? `<span class="tab-n">${counts[id]}</span>` : ''}</button>`;
  }).join('')}</div>`;
}

async function renderPage() {
  const content = $('content');
  document.body.classList.toggle('is-login', currentPage === 'login');
  if (currentPage === 'login') { await renderLogin(); return; }
  document.body.dataset.page = currentPage;
  $('topbar-back').hidden = !ADVANCED_PAGES.some(p => p.id === currentPage);
  try { await PAGE_RENDERERS[currentPage](currentTab); }
  catch(e) {
    if (e.message === 'Unauthorized') return;
    console.error(e);
    content.innerHTML = emptyState('', t('error.page'), escHtml(e.message || ''), `<button class="btn" onclick="renderPage()">${t('retry')}</button>`);
  }
}

// ── Shell ───────────────────────────────────────────────────────────────────
function renderSidebar() {
  const s = settingsData, account = s.instagram?.connected ? s.instagram.username : '', name = s.owner_name || s.store_name || t('shop_owner');
  $('nav').innerHTML = PAGES.map(p => `
    <button class="nav-item nav-${p.id} ${p.id === currentPage ? 'active' : ''}" ${p.id === currentPage ? 'aria-current="page"' : ''} onclick="navigate('${p.id}')">
      ${IC[p.icon]}<span class="lbl">${escHtml(pageLabel(p))}</span>
      ${p.id === 'inbox' && inboxCounts.needs_you ? `<span class="nav-n" aria-label="${t('inbox.waiting', { n: inboxCounts.needs_you })}">${inboxCounts.needs_you}</span>` : ''}
    </button>`).join('') + `<button class="nav-item nav-more ${pageDef(currentPage) && !['overview', 'inbox', 'orders', 'cook'].includes(currentPage) ? 'active' : ''}" onclick="toggleMenu(event)">${IC.dots}<span class="lbl">${t('more')}</span></button>`;
  $('shop').innerHTML = account ? `<a href="https://www.instagram.com/${encodeURIComponent(account)}/" target="_blank" rel="noopener noreferrer">${IC.instagram}<b>${escHtml(account)}</b></a>`
    : `<button onclick="navigate('settings', 'instagram')">${IC.instagram}<b>${t('ig.connect')}</b></button>`;
  $('best').innerHTML = !bestSeller ? '' : `<button onclick="navigate('products')"><small class="caps">${t('best_seller')}</small>${productPhoto(bestSeller.image)}<b>${escHtml(bestSeller.name)}</b><span>${t('best_seller.sold', { n: bestSeller.sold, total: money(bestSeller.total) })}</span></button>`;
  $('profile').innerHTML = `<button onclick="toggleMenu(event)" aria-haspopup="true"><i class="face">${escHtml(initial(name))}</i><span><b>${escHtml(name)}</b>${s.owner_name ? t('shop_owner') : ''}</span>${IC.chevron}</button>`;
}
// Settings, language and leaving. On a phone also the pages the bottom bar has no room for.
function toggleMenu(ev) {
  ev.stopPropagation();
  const box = $('menu');
  if (!box.hidden) { box.hidden = true; return; }
  box.innerHTML = ['products', 'posts', 'settings'].map(id => `<button class="menu-${id}" onclick="navigate('${id}')">${IC[pageDef(id).icon]}${t(`nav.${id}`)}</button>`).join('')
    + `${langSwitch()}<button onclick="logout()">${IC.out}${t('logout')}</button>`;
  box.hidden = false;
}
document.addEventListener('click', ev => { if (!$('menu').hidden) $('menu').hidden = true; });
document.addEventListener('keydown', ev => { if (ev.key === 'Escape') $('menu').hidden = true; });

function initial(name) { return [...String(name).trim()][0]?.toUpperCase() || ''; }
function productPhoto(src) { return src ? `<img src="${imageUrl(src)}" alt="" loading="lazy"/>` : `<i class="nopic">${IC.photo}</i>`; }
function face(person) { return `<i class="face">${escHtml(initial(person.title))}${person.photo ? `<img data-face="${person.id}" alt="" hidden/>` : ''}</i>`; }
const _faces = {};
async function loadFaces(root) {
  for (const img of root.querySelectorAll('img[data-face]')) {
    const id = img.dataset.face;
    try {
      _faces[id] = _faces[id] || request(`/inbox/conversations/${id}/photo`).then(r => r.blob()).then(b => URL.createObjectURL(b));
      img.src = await _faces[id];
      img.hidden = false;
    } catch(e) { img.remove(); }
  }
}
function langSwitch() {
  return `<div class="lang" role="group" aria-label="Language">${[['en', 'English'], ['ka', 'ქართული']].map(([id, name]) =>
    `<button class="${lang === id ? 'active' : ''}" aria-pressed="${lang === id}" onclick="setLanguage('${id}')">${name}</button>`).join('')}</div>`;
}
async function setLanguage(id) {
  if (id === lang) return;
  useLanguage(id);
  if (currentPage === 'login') { renderLogin(authMode); return; }
  renderSidebar(); renderPage();
  try { await api('/settings', 'PATCH', { language: id }); settingsData.language = id; } catch(e) {}
}

// ── Log in, sign up, first owner ────────────────────────────────────────────
let authMode = 'login';

async function renderLogin(mode) {
  if (mode) authMode = mode;
  else {
    if (location.hash === '#signup') authMode = 'signup';
    try { const st = await fetch(API + '/auth/status').then(r => r.ok ? r.json() : null); if (st?.needs_setup) authMode = 'setup'; else if (authMode === 'setup') authMode = 'login'; } catch(e) {}
  }
  const isNew = authMode !== 'login';
  $('content').innerHTML = `
    <div class="login-box">
      <div class="logo">Nore</div>
      <h1>${t(`auth.${authMode}.title`)}</h1>
      <form id="login-form" onsubmit="submitAuth(event)">
        ${authMode === 'signup' ? `<div class="form-group"><label for="login-shop">${t('auth.shop')}</label><input type="text" id="login-shop" required maxlength="80" autocomplete="organization"/></div>` : ''}
        <div class="form-group"><label for="login-email">${t('auth.email')}</label><input type="email" id="login-email" required autocomplete="username"/></div>
        <div class="form-group"><label for="login-password">${t('auth.password')}</label><input type="password" id="login-password" required ${isNew ? 'minlength="8" autocomplete="new-password"' : 'autocomplete="current-password"'}/></div>
        <div id="login-error" class="login-error" role="alert" hidden></div>
        <button type="submit" class="btn btn-primary btn-wide" id="login-btn">${t(`auth.${authMode}.button`)}</button>
      </form>
      ${authMode === 'setup' ? '' : `<p class="login-switch">${t(isNew ? 'auth.have' : 'auth.new')}
        <a href="#" onclick="renderLogin('${isNew ? 'login' : 'signup'}');return false">${t(isNew ? 'auth.login.title' : 'auth.create')}</a></p>`}
      <div class="login-foot">${langSwitch()}</div>
      <p class="login-switch legal">${['terms', 'privacy'].map(p => `<a href="${lang === 'ka' ? '/ka' : ''}/${p}" target="_blank" rel="noopener">${t(`legal.${p}`)}</a>`).join('')}</p>
    </div>`;
}
async function submitAuth(ev) {
  ev.preventDefault();
  const btn = $('login-btn'), err = $('login-error');
  btn.disabled = true; err.hidden = true;
  let problem = '';
  try {
    const r = await fetch(`${API}/auth/${authMode}`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email: $('login-email').value.trim(), password: $('login-password').value, shop_name: $('login-shop')?.value || '', language: lang }) });
    const text = await r.text();
    if (r.ok) { setToken(JSON.parse(text).token); if (await bootApp()) return; problem = t('error.server'); }
    else problem = r.status === 429 ? t('auth.too_many') : apiErrorMessage(text, r.status);
  } catch(e) { problem = t('error.offline'); }
  if (btn.isConnected) { btn.disabled = false; err.textContent = problem; err.hidden = false; }
}
async function logout(tellServer = true) {
  if (tellServer) { try { await api('/auth/logout', 'POST', {}); } catch(e) {} }
  clearToken(); _isLoggedOut = true;
  // A full reload, so nothing of this shop stays in memory for the next login
  location.replace(location.pathname);
}

// ── Start ───────────────────────────────────────────────────────────────────
// Two round trips come back with a flag in the address: Meta's approval page
// (?ig=) and the "Add to nore" browser button (?imported=).
const IG_RETURN = { cancelled: 'info', taken: 'error', no_account: 'error', expired: 'error', failed: 'error' };
function _handleReturnFlags() {
  const q = new URLSearchParams(location.search);
  const ig = q.get('ig'), imported = q.get('imported');
  if (!ig && !imported) return;
  try { history.replaceState(null, '', location.pathname + location.hash); } catch(e) {}
  if (ig && !['connected', 'choose'].includes(ig)) { const code = IG_RETURN[ig] ? ig : 'failed'; toast(t(`ig.return.${code}`), IG_RETURN[code], 6000); }
  if (imported) toast(t(/^\d+$/.test(imported) ? 'import.done' : 'import.none'), imported === 'none' ? 'error' : 'success', 6000);
}

async function loadSettings() {
  settingsData = await api('/settings');
  if (settingsData.advanced_mode && settingsData.show_advanced && !ADVANCED_PAGES.length) await loadScript('assets/advanced.js?v=44').then(() => loadAdvanced());
  return settingsData;
}
async function bootApp() {
  if (!getToken()) {
    // With AUTH_DISABLED on the server any token is accepted
    try { const st = await fetch(API + '/auth/status').then(r => r.ok ? r.json() : null); if (st?.auth_disabled) setToken('open'); } catch(e) {}
  }
  if (!getToken()) { currentPage = 'login'; await renderPage(); return false; }
  _isLoggedOut = false;
  try { await loadSettings(); }
  catch(e) {
    if (e.message !== 'Unauthorized') $('content').innerHTML = emptyState('', t('error.page'), escHtml(e.message), `<button class="btn" onclick="bootApp()">${t('retry')}</button>`);
    return false;
  }
  useLanguage(settingsData.language);
  await refreshStats();
  loadBestSeller();
  const back = new URLSearchParams(location.search).get('ig'), first = needsGuide();
  if (first && back) history.replaceState(null, '', `${location.pathname}${location.search}#overview`);
  currentPage = '';
  navigate(..._fromHash(), { replace: true });
  if (first || ['connected', 'choose'].includes(back)) openGuide();
  _handleReturnFlags();
  if (!window._statsTimer) window._statsTimer = setInterval(() => { if (currentPage !== 'login' && !document.hidden) refreshStats(); }, 20000);
  return true;
}

// ── Small components ────────────────────────────────────────────────────────
function emptyState(icon, title, text = '', action = '') {
  return `<div class="empty">${String(icon).startsWith('<svg') ? `<div class="empty-icon">${icon}</div>` : ''}<h3>${escHtml(title)}</h3>${text ? `<p>${text}</p>` : ''}${action ? `<div class="empty-actions">${action}</div>` : ''}</div>`;
}
function loadingState(text = t('loading')) { return `<div class="loading" role="status">${escHtml(text)}</div>`; }
function toggleHtml(id, on, onchange, small = false) {
  return `<label class="switch ${small ? 'sm' : ''}"><input type="checkbox" id="${id}" ${on ? 'checked' : ''} onchange="${onchange}"/><span class="slider"></span></label>`;
}
const fieldRow = (label, input, help = '') => `<div class="form-group"><label ${/id="([^"]+)"/.test(input) ? `for="${input.match(/id="([^"]+)"/)[1]}"` : ''}>${label}</label>${input}${help ? `<div class="help">${help}</div>` : ''}</div>`;
async function withBusy(btn, work) {
  if (btn) btn.disabled = true;
  try { return await work(); } finally { if (btn) btn.disabled = false; }
}
