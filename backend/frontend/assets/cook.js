/* Cook finds products and keeps the saved ones. Products are the ones on sale. */

const cook = { data: null, items: {}, timer: null, sheet: null };

async function renderProducts() {
  setTitle(t('nav.products'));
  setActions(`<button class="btn btn-primary" onclick="editProduct()" aria-label="${t('cook.own')}">${IC.plus}<span>${t('cook.own')}</span></button>`);
  $('content').innerHTML = `<div id="found-note"></div><div id="cook-list">${loadingState()}</div>`;
  cook.data = null;
  missingPrices();
  await loadCook();
}
async function missingPrices() {
  if (!settingsData.instagram?.connected) return;
  try {
    const n = (await api('/instagram/found-products', 'GET', null, { quiet: true })).items.length;
    if (n && $('found-note')) $('found-note').innerHTML = `<div class="note"><div>${t('found.waiting', { n })}</div><button class="btn" onclick="openGuide('products', true)">${t('found.give')}</button></div>`;
  } catch(e) {}
}
function cookTab() { return currentPage === 'products' ? 'on_sale' : currentPage === 'cook' ? currentTab : null; }

async function renderCook() {
  setTitle(t('nav.cook'));
  setActions('');
  $('content').innerHTML = `
    <form class="find" onsubmit="findProduct(event)">
      <input type="text" id="find-text" maxlength="2000" enterkeyhint="search" autocomplete="off" placeholder="${t('cook.ask')}" aria-label="${t('cook.ask')}"/>
      <button class="btn btn-primary" id="find-btn">${t('cook.find')}</button>
    </form>
    <div id="cook-note" aria-live="polite"></div><div id="cook-tabs"></div><div id="cook-list">${loadingState()}</div>`;
  cook.data = null;
  await loadCook();
}

async function loadCook(quiet = false) {
  clearTimeout(cook.timer);
  const tab = cookTab();
  if (!tab) return;
  const data = await api(`/cook?tab=${tab}`, 'GET', null, { quiet });
  if (cookTab() !== tab) return;
  const changed = JSON.stringify(data) !== JSON.stringify(cook.data);
  cook.data = data;
  cook.items = Object.fromEntries(data.items.map(p => [p.id, p]));
  if (changed) _drawCook();
  if (tab !== 'on_sale' && data.search.job?.running) cook.timer = setTimeout(() => loadCook(true).catch(() => {}), 2500);
}

function _drawCook() {
  const { items, counts, search } = cook.data, job = search.job;
  if (currentPage === 'products') {
    $('cook-list').innerHTML = items.length ? `<div class="cards">${items.map(_card).join('')}</div>` : emptyState(IC.box, t('cook.empty.on_sale'));
    return;
  }
  $('cook-tabs').innerHTML = tabBar('cook', counts);
  let note = '';
  const state = job?.state === 'waiting' && !job.ahead ? 'searching' : job?.state;
  if (job?.running) note = `<div class="note"><i class="spin"></i><div>${t(`cook.search.${state}`, { text: escHtml(job.text), n: state === 'waiting' ? job.ahead : job.found })}</div></div>`;
  else if (search.paused) note = `<div class="note warn"><div>${t('cook.paused')}</div></div>`;
  else if (job?.state === 'nothing' || job?.state === 'failed') note = `<div class="note warn"><div>${t(`cook.search.${job.state}`, { text: escHtml(job.text) })}</div></div>`;
  $('cook-note').innerHTML = note;
  $('find-btn').disabled = !!job?.running;
  $('cook-list').innerHTML = items.length ? `<div class="cards">${items.map(_card).join('')}</div>`
    : job?.running && currentTab === 'find' ? '' : emptyState(IC.search, t(`cook.empty.${currentTab}`));
}

function _card(p) {
  const tab = cookTab();
  const actions = {
    find: `<button class="btn btn-primary" onclick="openPost(${p.id})">${t('cook.post')}</button>
      <button class="btn" onclick="moveProduct(this, ${p.id}, 'save')">${t('cook.save')}</button>
      <button class="btn btn-ghost" onclick="moveProduct(this, ${p.id}, 'remove')">${t('cook.skip')}</button>`,
    saved: `<button class="btn btn-primary" onclick="openPost(${p.id})" ${p.post_at ? 'disabled' : ''}>${t('cook.post')}</button>
      <button class="btn" onclick="editProduct(${p.id})">${t('edit')}</button>`,
    on_sale: `<button class="btn" onclick="openPost(${p.id})" ${p.post_at ? 'disabled' : ''}>${t('cook.post')}</button>
      <button class="btn" onclick="editProduct(${p.id})">${t('edit')}</button>
      ${toggleHtml(`stock-${p.id}`, p.in_stock, `setStock(${p.id}, this.checked)`).replace('<input', `<input aria-label="${t('cook.in_stock')}"`)}`,
  }[tab];
  const tags = [p.post_at && `<span class="tag on">${t('cook.planned', { at: fmtDate(p.post_at) })}</span>`,
    tab === 'on_sale' && !p.in_stock && `<span class="tag warn">${t('sold_out')}</span>`,
    p.text_on_photo && tab !== 'on_sale' && `<span class="tag warn">${t('cook.text_on_photo')}</span>`].filter(Boolean).join('');
  return `<article class="product" id="product-${p.id}">
    <button class="shot" onclick="editProduct(${p.id})" aria-label="${escHtml(p.name)}">${productPhoto(p.images[0])}${p.score && tab === 'find' ? `<span class="score">${p.score}</span>` : ''}</button>
    <div class="info"><b>${escHtml(p.name)}</b>
      <div class="price">${p.price ? money(p.price) : t('cook.no_price')}${p.profit === null ? '' : `<span>${t('cook.profit', { profit: money(p.profit), cost: money(p.cost) })}</span>`}</div>
      ${p.reason && tab === 'find' ? `<p>${escHtml(p.reason)}</p>` : ''}${tags ? `<div class="tags">${tags}</div>` : ''}</div>
    <div class="acts">${actions}</div></article>`;
}

async function findProduct(ev) {
  ev.preventDefault();
  const text = $('find-text').value.trim();
  if (!text) return;
  try {
    const { product } = await withBusy($('find-btn'), () => api('/cook/find', 'POST', { text }));
    $('find-text').value = '';
    if (currentTab !== 'find') navigate('cook', 'find'); else await loadCook();
    if (product) toast(t('import.done'));
  } catch(e) { if (e.status === 409) loadCook(true).catch(() => {}); }
}
async function moveProduct(btn, id, action) {
  try {
    await withBusy(btn, () => api(`/cook/products/${id}/${action}`, 'POST', {}));
    closeSheet();
    if (action === 'save') toast(t('saved'));
    await loadCook(true);
  } catch(e) {}
}
async function setStock(id, on) {
  try { await api(`/cook/products/${id}`, 'PATCH', { in_stock: on }); } catch(e) {}
  loadCook(true).catch(() => {});
}

// ── Photos inside a panel ───────────────────────────────────────────────────
// Files are kept in the page until the product is saved, then sent with it.
function _photoStrip(pickable) {
  const s = cook.sheet;
  $('photos').innerHTML = s.images.map((src, i) => {
    const at = s.picked.indexOf(src);
    return `<button type="button" class="thumb ${at >= 0 ? 'on' : ''}" ${pickable ? `onclick="pickPhoto(${i})" aria-pressed="${at >= 0}"` : 'disabled'} aria-label="${t('cook.photo', { n: i + 1 })}"><img src="${src.startsWith('blob:') ? src : imageUrl(src)}" alt=""/>${pickable && at >= 0 ? `<span>${at + 1}</span>` : ''}</button>`;
  }).join('') + (s.images.length < 10 ? `<label class="thumb add">${IC.photo}<input type="file" accept="image/jpeg,image/png,image/webp" multiple aria-label="${t('cook.add_photo')}" onchange="addPhotos(this, ${pickable})"/></label>` : '');
}
function pickPhoto(i) {
  const s = cook.sheet, src = s.images[i], at = s.picked.indexOf(src);
  if (at < 0) s.picked.push(src); else if (s.picked.length > 1) s.picked.splice(at, 1);
  _photoStrip(true);
}
async function addPhotos(input, pickable) {
  const s = cook.sheet, files = [...input.files].slice(0, 10 - s.images.length);
  if (!files.length) return;
  if (s.id) {
    const form = new FormData();
    files.forEach(f => form.append('photos', f));
    try {
      const p = await withBusy(input, () => request(`/cook/products/${s.id}/photos`, { method: 'POST', body: form }).then(r => r.json()));
      if (cook.sheet !== s) return;
      s.picked.push(...p.images.slice(s.images.length));
      s.images = p.images;
      loadCook(true).catch(() => {});
    } catch(e) { toast(e.message, 'error', 5000); }
  } else {
    s.files.push(...files);
    s.images.push(...files.map(f => URL.createObjectURL(f)));
  }
  if ($('photos')) _photoStrip(pickable);
}

// ── One product: add or change ──────────────────────────────────────────────
function editProduct(id = null, done = null) {
  const p = id ? cook.items[id] : { images: [], name: '', price: '', description: '', in_stock: true };
  cook.sheet = { id, images: [...p.images], picked: [], files: [], done };
  openSheet(id ? t('cook.product') : t('cook.own'), `<form onsubmit="saveProduct(event)">
    <div class="photos" id="photos"></div>
    ${fieldRow(t('cook.name'), `<input type="text" id="p-name" required maxlength="120" value="${escHtml(p.name)}"/>`)}
    ${fieldRow(t('cook.price'), `<input type="number" id="p-price" required min="0.01" max="1000000" step="0.01" inputmode="decimal" value="${p.price || ''}"/>`)}
    ${fieldRow(t('cook.description'), `<textarea id="p-description" rows="4" maxlength="1500">${escHtml(p.description)}</textarea>`)}
    <label class="setting"><div>${t('cook.in_stock')}</div>${toggleHtml('p-stock', p.in_stock, '')}</label>
    ${id ? `<div class="row">${p.url.startsWith('http') ? `<a class="link-btn row" href="${escHtml(safeUrl(p.url))}" target="_blank" rel="noopener noreferrer">${t('cook.source')}</a>` : ''}
      <button type="button" class="link-btn err-txt" onclick="moveProduct(this, ${id}, 'remove')">${t('cook.remove')}</button></div>` : ''}
    <div class="sheet-actions"><button class="btn btn-primary">${t(id ? 'cook.save' : 'cook.add')}</button></div></form>`);
  _photoStrip(false);
}
async function saveProduct(ev) {
  ev.preventDefault();
  const s = cook.sheet, btn = ev.submitter;
  const fields = { name: $('p-name').value.trim(), price: Number($('p-price').value), description: $('p-description').value.trim(), in_stock: $('p-stock').checked };
  try {
    if (s.id) await withBusy(btn, () => api(`/cook/products/${s.id}`, 'PATCH', fields));
    else {
      const form = new FormData();
      Object.entries(fields).forEach(([k, v]) => form.append(k, v));
      s.files.forEach(f => form.append('photos', f));
      await withBusy(btn, () => request('/cook/products', { method: 'POST', body: form }).catch(e => { toast(e.message, 'error', 5000); throw e; }));
    }
    closeSheet();
    toast(t(s.id ? 'saved' : 'import.done'));
    if (s.done) s.done();
    else if (s.id || currentPage === 'products') await loadCook(true);
    else navigate('products');
  } catch(e) {}
}

// ── Post ────────────────────────────────────────────────────────────────────
async function newPost() {
  openSheet(t('new_post'), loadingState());
  let items = [];
  try { items = (await Promise.all(['on_sale', 'saved'].map(tab => api(`/cook?tab=${tab}`)))).flatMap(x => x.items).filter(p => !p.post_at); } catch(e) { closeSheet(); return; }
  if (!$('sheet')) return;
  items.forEach(p => { cook.items[p.id] = p; });
  $('sheet').querySelector('.sheet-body').innerHTML = items.map(p => `<button class="pick" onclick="openPost(${p.id})">${productPhoto(p.images[0])}<span><b>${escHtml(p.name)}</b><br/>${p.price ? money(p.price) : t('cook.no_price')}</span></button>`).join('')
    + `<button class="btn btn-wide" style="margin-top:14px" onclick="editProduct(null, newPost)">${IC.plus}<span>${t('cook.own')}</span></button>`;
}
function openPost(id) {
  const p = cook.items[id];
  const connected = settingsData.instagram_connected || settingsData.features.simulator;
  cook.sheet = { id, images: [...p.images], picked: p.images.slice(0, 5), files: [], price: p.price };
  openSheet(t('cook.post'), `<form onsubmit="sendPost(event)">
    ${connected ? '' : `<div class="note warn"><div>${t('cook.connect_first')}</div><button type="button" class="btn" onclick="navigate('settings', 'instagram')">${t('ig.connect')}</button></div>`}
    <div class="photos" id="photos"></div>
    <div class="form-row">${fieldRow(t('cook.name'), `<input type="text" id="post-name" required maxlength="120" value="${escHtml(p.name)}"/>`)}
    ${fieldRow(t('cook.price'), `<input type="number" id="post-price" required min="0.01" max="1000000" step="0.01" inputmode="decimal" value="${p.price || ''}" onchange="priceInCaption()"/>`)}</div>
    <div class="form-group"><label for="post-caption">${t('cook.caption')}</label><textarea id="post-caption" rows="8" maxlength="2200">${escHtml(p.caption)}</textarea>
      ${settingsData.features.ai ? `<button type="button" class="link-btn" id="post-write" onclick="writeCaption()">${t('cook.write')}</button>` : ''}</div>
    <div class="tabs" role="group">${['now', 'later'].map(w => `<button type="button" class="tab" id="when-${w}" onclick="postWhen('${w}')">${t(`cook.when.${w}`)}</button>`).join('')}</div>
    <div id="post-at-box">${fieldRow(t('cook.at'), '<input type="datetime-local" id="post-at"/>')}</div>
    <div class="sheet-actions"><button class="btn btn-primary" id="post-btn" ${connected ? '' : 'disabled'}></button></div></form>`);
  _photoStrip(true);
  postWhen('now');
  if (!p.caption && settingsData.features.ai) writeCaption();
}
function _localInput(date) { return new Date(date - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16); }
function postWhen(when) {
  cook.sheet.when = when;
  ['now', 'later'].forEach(w => { $(`when-${w}`).classList.toggle('active', w === when); $(`when-${w}`).setAttribute('aria-pressed', w === when); });
  $('post-at-box').hidden = when === 'now';
  $('post-at').required = when === 'later';
  if (when === 'later' && !$('post-at').value) {
    const next = new Date(); next.setHours(19, 0, 0, 0);
    if (next - new Date() < 600000) next.setDate(next.getDate() + 1);
    $('post-at').value = _localInput(next);
  }
  if (when === 'later') $('post-at-box').scrollIntoView({ block: 'center' });
  $('post-at').min = _localInput(new Date());
  $('post-btn').textContent = t(when === 'now' ? 'cook.post_now' : 'cook.plan');
}
// The caption names the price, so it follows when the owner changes it
function priceInCaption() {
  const s = cook.sheet, box = $('post-caption'), price = Number($('post-price').value);
  if (s.price && price && price !== s.price) {
    const old = [s.price.toFixed(2), String(s.price)].map(x => x.replace('.', '[.,]')).join('|');
    box.value = box.value.replace(new RegExp(`(?<![\\d.,])(${old})(?![\\d]|[.,]\\d)`, 'g'), price.toFixed(2).replace(/\.00$/, ''));
  }
  if (price) s.price = price;
}
async function writeCaption() {
  const s = cook.sheet, box = $('post-caption'), btn = $('post-write');
  box.disabled = true; btn.textContent = t('cook.writing');
  try {
    const { caption } = await withBusy(btn, () => api(`/cook/products/${s.id}/caption`, 'POST', {}));
    if (cook.sheet === s && box.isConnected) { box.value = caption; s.price = cook.items[s.id]?.price; priceInCaption(); }
  } catch(e) {}
  box.disabled = false; btn.textContent = t('cook.write');
}
async function sendPost(ev) {
  ev.preventDefault();
  const s = cook.sheet;
  if (!s.picked.length) { toast(t('cook.need_photo'), 'error'); return; }
  const later = s.when === 'later';
  try {
    const post = await withBusy(ev.submitter, () => api(`/cook/products/${s.id}/post`, 'POST', {
      name: $('post-name').value.trim(), price: Number($('post-price').value), caption: $('post-caption').value.trim(), images: s.picked,
      when: later ? new Date($('post-at').value).toISOString() : null }));
    closeSheet();
    toast(later ? t('cook.planned', { at: fmtDate(post.scheduled_at) }) : t('posts.posting'));
    if (cookTab()) loadCook(true).catch(() => {}); else if (['overview', 'posts'].includes(currentPage)) renderPage();
    if (!later) watchPost(post.id);
  } catch(e) {}
}

registerPage('cook', renderCook);
registerPage('products', renderProducts);
