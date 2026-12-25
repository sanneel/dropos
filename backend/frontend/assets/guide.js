/* The first run, a popup in four steps: connect and sync, products, shop, ready. */

const GUIDE = ['connect', 'products', 'shop', 'ready'];
let guide = null;

function needsGuide() { return !settingsData.welcome_done && !(settingsData.advanced_mode && settingsData.instagram?.connected); }

// only: a single step on its own, for prices that are missing later
function openGuide(step = 'connect', only = false) {
  const mine = { sync: null, added: [], items: [], only };
  openSheet(t('guide.connect'), '', () => { if (guide === mine) closeGuide(); }, { stay: true }).classList.add('guide');
  guide = mine;
  guideStep(step);
  watchSync(guide);
}
async function closeGuide() {
  guide = null;
  loadBestSeller(); refreshStats();
  if (['overview', 'settings', 'products', 'posts'].includes(currentPage)) renderPage();
  if (settingsData.welcome_done) return;
  settingsData.welcome_done = true;
  try { await api('/settings', 'PATCH', { welcome_done: true }, { quiet: true }); } catch(e) { settingsData.welcome_done = false; }
}
async function syncAgain(btn) {
  try { await withBusy(btn, () => api('/instagram/sync', 'POST', {})); openGuide(); } catch(e) {}
}

function guideStep(step) {
  if (!guide) return;
  guide.step = step;
  const at = GUIDE.indexOf(step);
  $('sheet').querySelector('h2').textContent = t(`guide.${step}`);
  $('sheet').querySelector('.sheet-body').innerHTML = `${guide.only ? '' : `<div class="steps" role="img" aria-label="${at + 1} / ${GUIDE.length}">${GUIDE.map((_, i) => `<i class="${i <= at ? 'on' : ''}"></i>`).join('')}</div>`}<div id="guide"></div>`;
  ({ connect: guideConnect, products: guideProducts, shop: guideShop, ready: guideReady })[step]();
}
function guideNext() { guideStep(GUIDE[GUIDE.indexOf(guide.step) + 1]); }
function guideFoot(next, back = true) {
  return `<div class="sheet-actions">${back ? `<button type="button" class="btn" onclick="guideStep(GUIDE[GUIDE.indexOf(guide.step) - 1])">${t('back')}</button>` : ''}${next}</div>`;
}
const guideNextButton = (label = t('next')) => `<button type="button" class="btn btn-primary" onclick="guideNext()">${label}</button>`;

// ── Connect and sync ────────────────────────────────────────────────────────
const syncing = s => s && ['waiting', 'running'].includes(s.status);

async function watchSync(mine) {
  if (!settingsData.instagram?.connected) return;
  while (guide === mine) {
    const before = guide.sync;
    try { guide.sync = await api('/instagram/sync', 'GET', null, { quiet: true }); } catch(e) {}
    if (guide !== mine) return;
    if (guide.step === 'connect') guideConnect();
    if (guide.step === 'products' && before?.posts !== guide.sync?.posts) guideProducts();
    if (guide.step === 'shop' && before?.facts !== guide.sync?.facts) guideLearning();
    if (guide.sync && !syncing(guide.sync)) return;
    await new Promise(ok => setTimeout(ok, 1200));
  }
}
function guideConnect() {
  const s = settingsData.instagram, sync = guide.sync, on = s.connected;
  const row = (icon, name, n, part) => {
    const busy = on && (!sync || sync[part] === 'waiting'), bad = on && sync && !['waiting', 'done', 'none'].includes(sync[part]);
    return `<li>${IC[icon]}<span>${t(name)}</span>${on && sync ? `<b>${n}</b>` : ''}${busy ? '<i class="spin"></i>' : bad ? `<i class="err-txt">${IC.warn}</i>` : on ? `<i class="good">${IC.check}</i>` : ''}</li>`;
  };
  const failed = sync && ['chats', 'posts', 'facts'].find(p => !['waiting', 'done', 'none'].includes(sync[p]));
  const c = sync?.counts || {};
  $('guide').innerHTML = `${igConnectBox(s, true)}
    <ul class="incoming" aria-live="polite">${row('chat', 'guide.chats', c.chats, 'chats')}${row('st_reply', 'guide.messages', c.messages, 'chats')}${row('photo', 'nav.posts', c.posts, 'posts')}${row('box', 'nav.products', c.products, 'posts')}${row('spark', 'guide.facts', c.facts, 'facts')}</ul>
    ${failed && !syncing(sync) ? `<div class="note warn"><div>${t(sync[failed] === 'refused' ? `guide.refused.${failed}` : 'guide.failed')}</div><button class="btn" onclick="guideRetry(this)">${t('retry')}</button></div>` : ''}
    ${guideFoot(on ? guideNextButton() : `<button type="button" class="btn btn-ghost" onclick="guideNext()">${t('guide.later')}</button>`, false)}`;
}
async function guideRetry(btn) {
  try { guide.sync = await withBusy(btn, () => api('/instagram/sync', 'POST', {})); guideConnect(); watchSync(guide); } catch(e) {}
}

// ── Products ────────────────────────────────────────────────────────────────
async function guideProducts() {
  const mine = guide, wait = settingsData.instagram?.connected && (!mine.sync || mine.sync.posts === 'waiting');
  $('guide').innerHTML = loadingState(wait ? t('guide.reading_posts') : t('loading')) + (wait ? guideFoot(guideNextButton()) : '');
  if (wait) return;
  try { Object.assign(mine, await api('/instagram/found-products')); } catch(e) { mine.added = mine.items = []; }
  if (guide !== mine || guide.step !== 'products') return;
  const { added, items } = mine;
  if (!added.length && !items.length) {
    $('guide').innerHTML = `<div class="tiles">${[['plus', t('cook.own'), 'guideOwn()'], ['search', t('nav.cook'), "navigate('cook')"]].map(([icon, name, go]) => `<button onclick="${go}">${IC[icon]}<b>${name}</b></button>`).join('')}</div>${guideFoot(guideNextButton())}`;
    return;
  }
  $('guide').innerHTML = `<form onsubmit="guideSaveProducts(event)" oninput="guideCount()" novalidate>
    ${items.length ? `<h3>${t('found.no_price')}</h3><div class="found">${items.map((p, i) => `<div>${productPhoto(p.image)}
      <input type="text" id="g-name-${i}" maxlength="200" value="${escHtml(p.name)}" aria-label="${t('cook.name')}" placeholder="${t('cook.name')}"/>
      <span class="gel"><input type="number" id="g-price-${i}" min="0.01" max="99999" step="0.01" inputmode="decimal" value="${p.price ?? ''}" aria-label="${t('cook.price')}" placeholder="${t('guide.price')}"/>₾</span>
      <button type="button" class="icon-btn" onclick="guideSkip(this, ${i})" aria-label="${t('found.skip')}" title="${t('found.skip')}">${IC.x}</button></div>`).join('')}</div>` : ''}
    ${added.length && !mine.only ? `<h3>${counted(t('found.added', { n: added.length }), added.length)}</h3><div class="added">${added.map(p => `<div>${productPhoto(p.image)}<b>${escHtml(p.name)}</b><span>${money(p.price)}</span>
      <button type="button" class="icon-btn" onclick="guideRemove(this, ${p.id})" aria-label="${t('cook.remove')}" title="${t('cook.remove')}">${IC.x}</button></div>`).join('')}</div>` : ''}
    ${guideFoot('<button class="btn btn-primary" id="g-save"></button>', !mine.only)}</form>`;
  guideCount();
}
async function guideSkip(btn, i) {
  try { await withBusy(btn, () => api(`/instagram/found-products/${guide.items[i].id}/skip`, 'POST', {})); guide.items[i] = null; btn.parentElement.remove(); guideCount(); } catch(e) {}
}
async function guideRemove(btn, id) {
  try { await withBusy(btn, () => api(`/cook/products/${id}/remove`, 'POST', {})); btn.parentElement.remove(); } catch(e) {}
}
function _guideChosen() {
  return guide.items.map((p, i) => p && { i, id: p.id, name: $(`g-name-${i}`).value.trim(), price: Number($(`g-price-${i}`).value) }).filter(p => p?.price > 0);
}
function guideCount() {
  const n = _guideChosen().length;
  $('g-save').textContent = n ? counted(t('guide.add', { n }), n) : t(guide.only ? 'close' : 'next');
}
async function guideSaveProducts(ev) {
  ev.preventDefault();
  const items = _guideChosen(), nameless = items.find(p => !p.name);
  if (nameless) { $(`g-name-${nameless.i}`).focus(); toast(t('server.31'), 'error'); return; }
  try { if (items.length) await withBusy($('g-save'), () => api('/instagram/found-products', 'POST', { items })); if (guide.only) closeSheet(); else guideNext(); } catch(e) {}
}
function guideOwn() { navigate('products'); editProduct(null, renderPage); }

// ── Shop ────────────────────────────────────────────────────────────────────
function guideShop() {
  const s = settingsData;
  $('guide').innerHTML = `<form onsubmit="guideSaveShop(event)">${fieldRow(t('owner_name'), `<input type="text" id="g-owner_name" maxlength="60" autocomplete="given-name" value="${escHtml(s.owner_name)}"/>`)}
    <div id="g-learning"></div>${shopFields(s, '', 'g')}
    ${guideFoot(`<button class="btn btn-primary">${t(guide.only ? 'cook.save' : 'next')}</button>`, !guide.only)}</form>`;
  guideLearning();
}
function guideLearning() {
  $('g-learning').innerHTML = guide.sync?.facts === 'waiting' ? loadingState(t('guide.learning')) : '';
  loadFacts();
}
async function guideSaveShop(ev) {
  ev.preventDefault();
  const body = Object.fromEntries([$('g-owner_name'), ...$('guide').querySelectorAll('[data-shop]')].filter(el => el.value.trim() !== el.defaultValue.trim()).map(el => [el.id.slice(2), el.value.trim()]));
  try {
    if (Object.keys(body).length) { await withBusy(ev.submitter, () => api('/settings', 'PATCH', body)); Object.assign(settingsData, body); renderSidebar(); }
    if (guide.only) closeSheet(); else guideNext();
  } catch(e) {}
}

// ── Ready ───────────────────────────────────────────────────────────────────
async function guideReady() {
  const mine = guide;
  try { mine.sync = await api('/instagram/sync', 'GET', null, { quiet: true }); } catch(e) {}
  if (guide !== mine || guide.step !== 'ready') return;
  const c = mine.sync?.counts || {}, n = (key, n) => n ? counted(t(key, { n }), n) : '';
  const facts = { overview: t('guide.see.overview'), inbox: n('guide.n.chats', c.chats) || t('guide.see.inbox'), orders: t('guide.see.orders'),
    products: n('guide.n.products', c.products) || t('guide.see.products'), cook: t('guide.see.cook'), posts: n('guide.n.posts', c.posts) || t('guide.see.posts') };
  $('guide').innerHTML = `<div class="tiles">${PAGES.map(p => `<button onclick="navigate('${p.id}')">${IC[p.icon]}<b>${escHtml(pageLabel(p))}</b><span>${facts[p.id]}</span></button>`).join('')}</div>
    ${guideFoot(`<button type="button" class="btn btn-primary" onclick="navigate('overview')">${t('guide.open')}</button>`)}`;
}
