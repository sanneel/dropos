/* The first run, a popup in four steps: the shop arrives from Instagram, prices, a talk about the shop, ready. */

const GUIDE = ['connect', 'products', 'shop', 'ready'];
let guide = null;

function needsGuide() { return !settingsData.welcome_done && !(settingsData.advanced_mode && settingsData.instagram?.connected); }

// only: a single step on its own, for prices and facts that are missing later
function openGuide(step = 'connect', only = false) {
  const mine = { sync: null, added: [], items: [], only };
  openSheet(t('guide.connect'), `${only ? '' : `<div class="steps" role="img">${GUIDE.map(() => '<i></i>').join('')}</div>`}<div id="guide"></div>`,
    () => { if (guide === mine) closeGuide(); }, { stay: true }).classList.add('guide');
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
  const at = GUIDE.indexOf(step), from = GUIDE.indexOf(guide.step), bar = $('sheet').querySelector('.steps');
  guide.step = step;
  guide.visit = {};
  $('sheet').querySelector('h2').textContent = t(`guide.${step}`);
  bar?.setAttribute('aria-label', `${at + 1} / ${GUIDE.length}`);
  bar?.querySelectorAll('i').forEach((el, i) => el.classList.toggle('on', i <= at));
  $('guide').outerHTML = `<div id="guide" class="${from < 0 ? '' : at > from ? 'from-right' : 'from-left'}"></div>`;
  $('sheet').querySelector('.sheet-body').scrollTop = 0;
  ({ connect: guideConnect, products: guideProducts, shop: guideShop, ready: guideReady })[step]();
}
function guideNext() { guideStep(GUIDE[GUIDE.indexOf(guide.step) + 1]); }
function guideFoot(next, back = true) {
  return `<div class="sheet-actions">${back ? `<button type="button" class="btn" onclick="guideStep(GUIDE[GUIDE.indexOf(guide.step) - 1])">${t('back')}</button>` : ''}${next}</div>`;
}
const guideNextButton = (label = t('next')) => `<button type="button" class="btn btn-primary" id="g-next" onclick="guideNext()">${label}</button>`;
// True while the owner is still on the step that asks
function onThisStep() { const mine = guide, visit = mine.visit; return () => guide === mine && mine.visit === visit; }

// ── Movement ────────────────────────────────────────────────────────────────
const calm = matchMedia('(prefers-reduced-motion: reduce)');
const pause = ms => new Promise(ok => setTimeout(ok, calm.matches ? 0 : ms));
const DOTS = '<span class="dots"><i></i><i></i><i></i></span>';

function flyFrom(el, from, delay = 0) {
  const to = el.getBoundingClientRect();
  if (calm.matches || !to.width || !from.width) return;
  const x = from.x + from.width / 2 - to.x - to.width / 2, y = from.y + from.height / 2 - to.y - to.height / 2;
  el.animate([{ transform: `translate(${x}px, ${y}px) scale(${from.width / to.width}) rotate(-12deg)`, opacity: 0 }, { opacity: 1, offset: .3 }, { transform: 'none', opacity: 1 }],
    { duration: 700, delay, easing: 'cubic-bezier(.2, .8, .2, 1)', fill: 'backwards' });
}
function countUp(el, to) {
  if (Number(el.dataset.to || 0) === to) return;
  const from = Number(el.textContent) || 0, start = performance.now();
  el.dataset.to = to;
  const tick = now => {
    if (Number(el.dataset.to) !== to) return;
    const part = calm.matches ? 1 : Math.min(1, Math.max(0, now - start) / 700);
    el.textContent = Math.round(from + (to - from) * (1 - (1 - part) ** 3));
    if (part < 1) requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}

// ── Connect and sync ────────────────────────────────────────────────────────
const syncing = s => s && ['waiting', 'running'].includes(s.status);
const SYNC_PARTS = ['posts', 'chats', 'facts'];
const ARRIVED = [['posts', 'posts', 'nav.posts'], ['products', 'posts', 'nav.products'], ['chats', 'chats', 'guide.chats'], ['facts', 'facts', 'guide.facts']];
const WALL = 12;

async function watchSync(mine) {
  if (!settingsData.instagram?.connected) return;
  while (guide === mine) {
    const before = guide.sync;
    try { guide.sync = await api('/instagram/sync', 'GET', null, { quiet: true }); } catch(e) {}
    if (guide !== mine) return;
    if (guide.step === 'connect') drawSync();
    if (guide.step === 'products' && before?.posts !== guide.sync?.posts) guideProducts();
    if (guide.sync && !syncing(guide.sync)) return;
    await new Promise(ok => setTimeout(ok, 900));
  }
}
const LAMP = `<svg viewBox="0 0 120 120"><path d="M34 96h52M44 96l8-14M76 96l-8-14" fill="none" stroke="#7d5a4a" stroke-width="5" stroke-linecap="round"/><circle cx="60" cy="50" r="34" fill="#f6e3b4"/><g fill="#e8cf95"><circle cx="48" cy="40" r="7"/><circle cx="70" cy="58" r="9"/><circle cx="72" cy="34" r="4"/><circle cx="50" cy="64" r="4"/></g></svg>`;

function guideConnect() {
  const s = settingsData.instagram;
  if (!s.connected) {
    $('guide').innerHTML = `<div class="story" aria-hidden="true"><div class="story-post">${LAMP}<span class="price-tag">59 ₾</span></div>
        <div class="story-talk"><div class="bubble"><div class="body">${t('story.ask')}</div></div>
          <div class="bubble mine"><div class="body">${t('story.answer')}</div>${DOTS}</div><div class="story-order">${IC.bag}${t('story.order')}</div></div></div>
      ${igConnectBox(s)}${guideFoot(`<button type="button" class="btn btn-ghost" onclick="guideNext()">${t('guide.later')}</button>`, false)}`;
    return;
  }
  guide.tiles = new Map();
  $('guide').innerHTML = `${igMissing(s)}<div class="source">${IC.instagram}<b>@${escHtml(s.username)}</b></div>
    <div id="wall">${'<i></i>'.repeat(WALL)}</div><p id="sync-line" role="status"></p><div id="sync-failed"></div>
    <div class="arrived">${ARRIVED.map(([key, , name]) => `<div id="n-${key}"><b>0</b><span>${t(name)}</span></div>`).join('')}</div>
    <div id="sync-facts" class="talk"></div>${guideFoot(guideNextButton(), false)}`;
  drawSync();
}
function drawSync() {
  const { sync } = guide, busy = !sync || syncing(sync);
  if (!$('wall')) { guideConnect(); return; }
  const bad = part => sync && !['waiting', 'done', 'none'].includes(sync[part]);
  const now = busy ? SYNC_PARTS.find(p => !sync || sync[p] === 'waiting') || 'facts' : 'done', failed = !busy && SYNC_PARTS.find(bad);
  if ($('sync-line').dataset.now !== (failed || now)) {
    $('sync-line').dataset.now = failed || now;
    $('sync-line').innerHTML = failed ? '' : `<span>${now === 'done' ? `<svg class="tick" viewBox="0 0 24 24"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>` : ''}${t(`sync.${now}`)}</span>${now === 'done' ? '' : DOTS}`;
    $('sync-failed').innerHTML = failed ? `<div class="note warn"><div>${t(sync[failed] === 'refused' ? `guide.refused.${failed}` : 'guide.failed')}</div><button class="btn" onclick="guideRetry(this)">${t('retry')}</button></div>` : '';
  }
  $('guide').classList.toggle('busy', busy);
  if (!sync) return;
  landPhotos(sync.photos);
  for (const [key, part] of ARRIVED) {
    countUp($(`n-${key}`).querySelector('b'), sync.counts[key]);
    $(`n-${key}`).className = busy && sync[part] === 'waiting' ? 'waits' : bad(part) ? 'bad' : 'here';
  }
  if (sync.facts !== 'waiting' && !$('sync-facts').innerHTML) $('sync-facts').innerHTML = sync.learned.map((fact, i) => `<div class="bubble mine" style="animation-delay:${i * 260}ms"><div class="body">${escHtml(fact)}</div></div>`).join('');
  if (!busy) { $('wall').querySelectorAll('i:empty').forEach(el => el.remove()); $('wall').hidden = !$('wall').children.length; }
}
function landPhotos(photos) {
  const wall = $('wall'), from = $('guide').querySelector('.source svg').getBoundingClientRect(), free = [...wall.querySelectorAll('i:empty')];
  let n = 0;
  for (const p of photos) {
    let tile = guide.tiles.get(p.id);
    if (!tile && (tile = free.shift())) {
      guide.tiles.set(p.id, tile);
      tile.innerHTML = `<img src="${imageUrl(p.image)}" alt=""/>`;
      flyFrom(tile.firstChild, from, n++ * 110);
    }
    if (!tile) continue;
    tile.classList.toggle('out', p.out);
    if (p.price && !tile.querySelector('.price-tag')) tile.insertAdjacentHTML('beforeend', `<span class="price-tag" style="animation-delay:${n * 110 + 500}ms">${money(p.price)}</span>`);
  }
}
async function guideRetry(btn) {
  try { guide.sync = await withBusy(btn, () => api('/instagram/sync', 'POST', {})); guideConnect(); watchSync(guide); } catch(e) {}
}

// ── Products ────────────────────────────────────────────────────────────────
async function guideProducts() {
  const mine = guide, here = onThisStep(), wait = settingsData.instagram?.connected && (!mine.sync || mine.sync.posts === 'waiting');
  $('guide').innerHTML = `<div class="hold">${DOTS}</div>${mine.only ? '' : guideFoot(guideNextButton())}`;
  if (wait) return;
  try { Object.assign(mine, await api('/instagram/found-products')); } catch(e) { mine.added = mine.items = []; }
  if (!here()) return;
  const { added, items } = mine;
  if (!added.length && !items.length) {
    $('guide').innerHTML = `<div class="tiles">${[['plus', t('cook.own'), 'guideOwn()'], ['search', t('nav.cook'), "navigate('cook')"]].map(([icon, name, go]) => `<button onclick="${go}">${IC[icon]}<b>${name}</b></button>`).join('')}</div>${guideFoot(guideNextButton())}`;
    return;
  }
  $('guide').innerHTML = `<form id="deck" onsubmit="priceCard(event)" novalidate></form><div id="shelf">${mine.only ? '' : added.map(shelfTile).join('')}</div>${mine.only ? '' : guideFoot(guideNextButton())}`;
  dealCard();
}
function shelfTile(p, i = 0) {
  return `<div style="animation-delay:${Math.min(i, 12) * 60}ms"><i>${productPhoto(p.image)}<span class="price-tag">${money(p.price)}</span></i><b>${escHtml(p.name)}</b>
    ${p.id ? `<button type="button" class="icon-btn" onclick="guideRemove(this, ${p.id})" aria-label="${t('cook.remove')}" title="${t('cook.remove')}">${IC.x}</button>` : ''}</div>`;
}
function dealCard() {
  const [p] = guide.items, deck = $('deck');
  if (!p) { if (guide.only) closeSheet(); else deck.remove(); return; }
  deck.dataset.more = Math.min(guide.items.length - 1, 2);
  deck.innerHTML = `<div class="deal"><i class="deal-photo">${productPhoto(p.image)}</i><div>
    <input type="text" id="g-name" maxlength="200" value="${escHtml(p.name)}" aria-label="${t('cook.name')}" placeholder="${t('cook.name')}"/>
    <label class="gel"><input type="number" id="g-price" min="0.01" max="99999" step="0.01" inputmode="decimal" value="${p.price ?? ''}" aria-label="${t('cook.price')}" placeholder="${t('guide.price')}"/>₾</label>
    <div class="row"><button type="button" class="btn" onclick="skipCard(this)">${t('found.skip')}</button><button class="btn btn-primary" id="g-add">${t('found.put')}</button></div></div></div>`;
}
async function priceCard(ev) {
  ev.preventDefault();
  const [p] = guide.items, here = onThisStep(), name = $('g-name').value.trim(), price = Number($('g-price').value), empty = price > 0 ? name ? '' : 'g-name' : 'g-price';
  if (empty) { $(empty).focus(); $(empty).classList.remove('shake'); $(empty).offsetWidth; $(empty).classList.add('shake'); return; }
  try { await withBusy($('g-add'), () => api('/instagram/found-products', 'POST', { items: [{ id: p.id, name, price }] })); } catch(e) { return; }
  if (!here()) return;
  const from = $('deck').querySelector('.deal-photo').getBoundingClientRect();
  guide.items.shift();
  $('shelf').insertAdjacentHTML('afterbegin', shelfTile({ image: p.image, name, price }));
  dealCard();
  if ($('shelf')) flyFrom($('shelf').querySelector('img, .nopic'), from);
  $('g-price')?.focus();
}
async function skipCard(btn) {
  const here = onThisStep();
  try { await withBusy(btn, () => api(`/instagram/found-products/${guide.items[0].id}/skip`, 'POST', {})); } catch(e) { return; }
  if (!here()) return;
  $('deck').firstElementChild.classList.add('gone');
  await pause(220);
  if (!here()) return;
  guide.items.shift();
  dealCard();
}
async function guideRemove(btn, id) {
  try { await withBusy(btn, () => api(`/cook/products/${id}/remove`, 'POST', {})); btn.parentElement.remove(); } catch(e) {}
}
function guideOwn() { navigate('products'); editProduct(null, renderPage); }

// ── The shop, as a chat ─────────────────────────────────────────────────────
const TALK = [['shop_delivery', 'delivery'], ['shop_payment', 'payment'], ['shop_returns', 'returns'], ['shop_hours', 'hours']];

async function guideShop() {
  const here = onThisStep(), { only } = guide;
  $('guide').innerHTML = `<div class="talk" id="talk" aria-live="polite"></div><form id="talk-foot" onsubmit="talkSend(event)"></form>${only ? '' : guideFoot(guideNextButton())}`;
  if (!only && !settingsData.owner_name) {
    await bubble(t('talk.name'));
    const name = here() && await listen({ field: 'owner_name', max: 60 });
    if (!here()) return;
    if (name) bubble(name, 'mine', 0);
  }
  const learning = !only && settingsData.instagram?.connected;
  if (learning) bubble('');
  while (here() && learning && (!guide.sync || guide.sync.facts === 'waiting')) await new Promise(ok => setTimeout(ok, 300));
  let facts = { fields: {}, tone: [], ask: [], known: [] };
  try { facts = await api('/facts', 'GET', null, { quiet: true }); } catch(e) {}
  if (!here()) return;
  $('talk').querySelector('.typing')?.remove();
  for (const [field, topic] of only ? [] : TALK) {
    await bubble(t(`ask.${topic}`), '');
    if (!here()) return;
    const known = settingsData[field] || facts.fields[field], unsure = !known && facts.ask.find(f => f.topic === topic);
    if (known) await ownAnswer(field, known);
    else if (!unsure || !await isRight(unsure)) {
      const said = here() && await listen({ field, max: 1000, hint: t(`${field}.example`) });
      if (said && here()) await ownAnswer(field, said, 0);
    }
    if (!here()) return;
  }
  const place = !only && facts.known.find(f => f.topic === 'place');
  if (place) { await bubble(t('ask.place'), ''); await bubble(place.fact, 'mine'); }
  for (const fact of facts.ask.filter(f => only || !f.done).slice(0, only ? 50 : 5)) { if (here()) await isRight(fact); }
  if (only) { if (here()) closeSheet(); return; }
  if (here()) await pickTone(facts.tone, here);
  if (here()) await bubble(t('talk.done'), 'nore');
}

// A chat bubble that is written first. side: '' customer, 'mine' the shop, 'nore' Nore itself
async function bubble(text, side = 'nore', ms = 650) {
  const el = document.createElement('div');
  el.className = `bubble ${side}`;
  if (ms && !calm.matches || !text) { el.classList.add('typing'); el.innerHTML = `<div class="body">${DOTS}</div>`; talkAdd(el); if (!text) return el; await pause(ms); el.classList.remove('typing'); }
  el.innerHTML = `<div class="body">${escHtml(text)}</div>`;
  talkAdd(el);
  await pause(ms && 350);
  return el;
}
function talkAdd(el) {
  if (!$('talk')) return;
  if (!el.isConnected) $('talk').appendChild(el);
  talkDown();
}
function talkDown() { const box = $('talk').parentElement.parentElement; box.scrollTo({ top: box.scrollHeight, behavior: calm.matches ? 'auto' : 'smooth' }); }
// The shop's answer stays editable in its bubble
async function ownAnswer(field, text, ms = 650) {
  const el = await bubble(text, 'mine', ms);
  el.innerHTML = `<textarea class="body" id="g-${field}" data-shop="${field}" rows="1" maxlength="1000" aria-label="${t(field)}" oninput="fitText(this)" onchange="saveShopField(this)"></textarea>`;
  el.firstChild.value = el.firstChild.defaultValue = text;
  fitText(el.firstChild);
}
// What the owner types or taps. Empty when they skip
function listen({ field = '', max = 0, hint = '', choices = [] }) {
  $('talk-foot').innerHTML = `<div class="chips">${choices.map(([label, value], i) => `<button type="button" class="btn" data-value="${escHtml(value)}" onclick="talkReply(this.dataset.value)" style="animation-delay:${i * 80}ms">${label}</button>`).join('')}
      ${field ? `${hint ? `<button type="button" class="btn" onclick="talkUse(this)">${escHtml(hint)}</button>` : ''}<button type="button" class="btn btn-ghost" onclick="talkReply('')">${t('talk.skip')}</button>` : ''}</div>
    ${field ? `<div class="composer"><textarea id="talk-text" rows="1" maxlength="${max}" aria-label="${t(field)}" placeholder="${t('talk.write')}" oninput="fitText(this)" onkeydown="if(event.key==='Enter'&&!event.shiftKey){event.preventDefault();this.form.requestSubmit()}"></textarea><button class="btn btn-primary" aria-label="${t('send')}">${IC.send}</button></div>` : ''}`;
  $('talk-foot').dataset.field = field;
  if (field && matchMedia('(hover: hover)').matches) $('talk-text').focus();
  talkDown();
  return new Promise(ok => { guide.heard = ok; });
}
function talkUse(btn) { const box = $('talk-text'); box.value = btn.textContent; fitText(box); box.focus(); }
function talkReply(value) { $('talk-foot').innerHTML = ''; guide.heard(value); }
async function talkSend(ev) {
  ev.preventDefault();
  const box = $('talk-text'), value = box.value.trim(), field = $('talk-foot').dataset.field, here = onThisStep();
  if (!value || box.disabled) return;
  box.disabled = true;
  try { await api('/settings', 'PATCH', { [field]: value }); } catch(e) { box.disabled = false; return; }
  settingsData[field] = value;
  if (field === 'owner_name') renderSidebar();
  if (here()) talkReply(value);
}
async function isRight(fact) {
  const here = onThisStep(), known = TALK.some(([, topic]) => topic === fact.topic) && !guide.only;
  fact.done = true;
  if (!known) await bubble(t('facts.ask'));
  const el = await bubble(fact.fact, 'mine unsure');
  if (!known) el.insertAdjacentHTML('afterbegin', `<div class="meta">${escHtml(fact.product || t(`fact.${fact.topic}`))}</div>`);
  if (fact.instead_of) el.insertAdjacentHTML('beforeend', `<div class="meta"><del>${escHtml(fact.instead_of)}</del></div>`);
  if (!here()) return false;
  const right = await listen({ choices: [[`${IC.check}${t('facts.yes')}`, '1'], [`${IC.x}${t('facts.no')}`, '']] }) === '1';
  try { await api(`/facts/${fact.id}`, 'POST', { right }); } catch(e) {}
  el.classList.remove('unsure');
  if (!right) { if (!known) el.previousElementSibling?.remove(); el.remove(); }
  return right;
}
async function pickTone(learned, here) {
  await bubble(t('ask.tone'), '');
  if (!here()) return;
  let tone = settingsData.shop_tone ? 'own' : ['formal', 'informal'].find(w => learned.includes(w));
  if (tone === 'own') return void await ownAnswer('shop_tone', settingsData.shop_tone);
  if (!tone) {
    tone = await listen({ choices: ['formal', 'informal'].map(w => [t(`say.${w}`), w]) });
    try { await api('/settings', 'PATCH', { shop_tone: t(`tone.${tone}`) }); settingsData.shop_tone = t(`tone.${tone}`); } catch(e) {}
  }
  if (here()) await bubble(t(`say.${tone}`), 'mine');
}

// ── Ready ───────────────────────────────────────────────────────────────────
async function guideReady() {
  const mine = guide, here = onThisStep();
  try { mine.sync = await api('/instagram/sync', 'GET', null, { quiet: true }); } catch(e) {}
  if (!here()) return;
  const c = mine.sync?.counts || {}, n = (key, n) => n ? counted(t(key, { n }), n) : '', photos = (mine.sync?.photos || []).filter(p => !p.out).slice(0, 5);
  const facts = { overview: t('guide.see.overview'), inbox: n('guide.n.chats', c.chats) || t('guide.see.inbox'), orders: t('guide.see.orders'),
    products: n('guide.n.products', c.products) || t('guide.see.products'), cook: t('guide.see.cook'), posts: n('guide.n.posts', c.posts) || t('guide.see.posts') };
  $('guide').innerHTML = `${photos.length ? `<div class="fan" aria-hidden="true">${photos.map((p, i) => `<i style="--turn:${(i - (photos.length - 1) / 2) * 9}deg;--x:${(i - (photos.length - 1) / 2) * 58}px;--y:${Math.abs(i - (photos.length - 1) / 2) * 8}px;animation-delay:${i * 110}ms"><img src="${imageUrl(p.image)}" alt=""/></i>`).join('')}</div>` : ''}
    <div class="tiles">${PAGES.map((p, i) => `<button onclick="navigate('${p.id}')" style="animation-delay:${300 + i * 70}ms">${IC[p.icon]}<b>${escHtml(pageLabel(p))}</b><span>${facts[p.id]}</span></button>`).join('')}</div>
    ${guideFoot(`<button type="button" class="btn btn-primary" onclick="navigate('overview')">${t('guide.open')}</button>`)}`;
}
