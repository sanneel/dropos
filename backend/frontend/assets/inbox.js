/* Inbox: conversations on the left, the open one on the right. On a phone one at a time. */

const INBOX_POLL_MS = 4000;
const inbox = { show: 'needs_you', items: [], chat: null, timer: null, listKey: '', chatKey: '', footKey: '', editing: false, pictures: {} };
pageDef('inbox').free = true;

async function renderInbox(id) {
  setTitle(t('nav.inbox'));
  setActions(settingsData.features?.simulator ? `<button class="btn" onclick="simulateInbox()">${t('inbox.test')}</button>` : '');
  Object.assign(inbox, { listKey: '', chatKey: '', footKey: '', editing: false, chat: null, openId: Number(id) || null });
  $('content').innerHTML = `
    <div id="inbox-top"></div>
    <div class="inbox ${inbox.openId ? 'open' : ''}" id="inbox">
      <section class="inbox-left" aria-label="${t('nav.inbox')}">
        <div class="tabs" id="inbox-tabs" role="tablist"></div>
        <div class="chat-list" id="chat-list">${loadingState()}</div>
      </section>
      <section class="chat" id="chat">${inbox.openId ? loadingState() : emptyState(IC.chat, t('inbox.pick'))}</section>
    </div>`;
  document.body.classList.toggle('chat-open', !!inbox.openId);
  clearInterval(inbox.timer);
  inbox.timer = setInterval(pollInbox, INBOX_POLL_MS);
  if (!inbox.visited) {
    inbox.visited = true;
    if (!inboxCounts.needs_you) inbox.show = 'all';
  }
  await loadInbox();
}

async function pollInbox() {
  if (currentPage !== 'inbox') { clearInterval(inbox.timer); document.body.classList.remove('chat-open'); return; }
  if (document.hidden || inbox.loading) return;
  await loadInbox(true).catch(() => {});
}

async function loadInbox(quiet = false) {
  const openId = inbox.openId;
  inbox.loading = true;
  try {
    const [list, chat] = await Promise.all([
      api(`/inbox/conversations?show=${inbox.show}`, 'GET', null, { quiet }),
      openId ? api(`/inbox/conversations/${openId}`, 'GET', null, { quiet: true }).catch(e => { if (e.status === 404) return null; throw e; }) : null,
    ]);
    if (currentPage !== 'inbox' || inbox.openId !== openId) return;
    inbox.items = list.items; inboxCounts = list.counts;
    if (openId && !chat) { navigate('inbox', null, { replace: true }); return; }
    drawList();
    if (chat) drawChat(chat);
  } finally { inbox.loading = false; }
}

function openChat(id) { navigate('inbox', String(id)); }
function setInboxFilter(show) { inbox.show = show; inbox.listKey = ''; loadInbox(); }

// ── List ────────────────────────────────────────────────────────────────────
function reasonText(c) { return c.reason && TEXT[`reason.${c.reason}`] ? t(`reason.${c.reason}`) : t('reason.new'); }
function kindText(kind) { return t(`kind.${kind}`); }

function drawList() {
  const key = JSON.stringify([inbox.items, inboxCounts, inbox.show, inbox.openId, lang, settingsData.instagram?.connected]);
  if (key === inbox.listKey) return;
  inbox.listKey = key;
  renderSidebar();
  $('inbox-top').innerHTML = settingsData.instagram?.connected ? '' : `<div class="note"><div>${t('inbox.not_connected')}</div><button class="btn btn-primary" onclick="navigate('settings','instagram')">${t('ig.connect')}</button></div>`;
  $('inbox-tabs').innerHTML = [['needs_you', inboxCounts.needs_you], ['orders', inboxCounts.orders], ['all', 0]].map(([id, n]) =>
    `<button class="tab ${inbox.show === id ? 'active' : ''}" role="tab" aria-selected="${inbox.show === id}" onclick="setInboxFilter('${id}')">${t(`inbox.show.${id}`)}${n ? `<span class="tab-n">${n}</span>` : ''}</button>`).join('');
  $('chat-list').innerHTML = inbox.items.map(c => `
    <button class="chat-row ${c.id === inbox.openId ? 'active' : ''} ${c.unread && c.id !== inbox.openId ? 'unread' : ''}" onclick="openChat(${c.id})">
      ${face(c)}<b>${escHtml(c.title)}</b><time>${shortTime(c.last_message_at)}</time>
      <span class="prev">${c.preview_mine ? `${t('inbox.you')}: ` : ''}${escHtml(c.preview || (c.preview_type ? kindText(c.preview_type) : ''))}</span>
      ${c.unread && c.id !== inbox.openId ? `<span class="dot">${c.unread}</span>` : '<span></span>'}
      <span class="tags">${c.status === 'needs_you' ? `<span class="tag warn">${reasonText(c)}</span>` : ''}${c.is_lead ? `<span class="tag on">${t('inbox.order')}</span>` : ''}${c.channel.includes('comment') ? `<span class="tag">${t('inbox.comment')}</span>` : ''}</span>
    </button>`).join('') || emptyState(IC.chat, t(`inbox.empty.${inbox.show}`));
  loadFaces($('chat-list'));
}

// ── Chat ────────────────────────────────────────────────────────────────────
function drawChat(c) {
  const before = inbox.chat;
  inbox.chat = c;
  const box = $('chat');
  if (!$('chat-log')) box.innerHTML = `<header class="chat-hd" id="chat-hd"></header><div id="chat-order"></div><div class="chat-log" id="chat-log" role="log" aria-live="polite" tabindex="0"></div><footer class="chat-foot" id="chat-foot"></footer>`;
  const { messages } = c;
  const headKey = JSON.stringify([c.id, c.title, c.name, c.ai_paused, c.status, c.photo, lang]);
  if (headKey !== inbox.headKey || !$('chat-hd').innerHTML) { inbox.headKey = headKey; $('chat-hd').innerHTML = chatHead(c); loadFaces($('chat-hd')); }
  drawOrder(c);

  const key = JSON.stringify([c.id, messages, c.ai_working, lang]);
  if (key !== inbox.chatKey) {
    const log = $('chat-log');
    const atEnd = !before || before.id !== c.id || log.scrollHeight - log.scrollTop - log.clientHeight < 80;
    inbox.chatKey = key;
    log.innerHTML = chatLog(c);
    loadPictures(log);
    if (atEnd) log.scrollTop = log.scrollHeight;
  }
  drawFoot(c);
}

function chatHead(c) {
  return `
    <button class="icon-btn back" onclick="navigate('inbox')" aria-label="${t('back')}">${IC.back}</button>
    ${face(c)}<div class="who"><b>${escHtml(c.title)}</b><span>${escHtml(c.name && c.name !== c.title ? c.name : t(`status.${c.status}`))}</span></div>
    ${c.channel === 'dm' ? `<label class="ai"><span>${t('inbox.ai')}</span>${toggleHtml('chat-ai', !c.ai_paused, 'toggleChatAi(this.checked)')}</label>` : ''}
    <button class="icon-btn" onclick="chatMenu()" aria-label="${t('more')}">${IC.dots}</button>`;
}

function chatLog(c) {
  let day = '';
  const rows = c.messages.filter(m => m.status !== 'draft').map(m => {
    const d = fmtDate(m.sent_at, { weekday: 'short', month: 'short', day: 'numeric' });
    const divider = d === day ? '' : `<div class="day">${isToday(m.sent_at) ? t('today') : d}</div>`;
    day = d;
    const author = m.mine ? `${t(m.author === 'ai' ? 'inbox.by_ai' : 'inbox.by_you')} · ` : '';
    const meta = m.status === 'failed' ? `<div class="meta bad">${t(TEXT[`send.${m.error}`] ? `send.${m.error}` : 'send.refused')}</div>`
      : `<div class="meta">${author}${m.status === 'sending' ? t('sending') : fmtTime(m.sent_at)}</div>`;
    const about = m.product && !m.mine ? `<div class="about">${escHtml(m.product.name)}, ${money(m.product.price)}</div>` : '';
    const parts = m.attachments.map((a, i) => (a.has_image && ['image', 'post', 'story'].includes(a.type) ? `<img alt="${kindText(a.type)}" data-src="/inbox/messages/${m.id}/attachments/${i}" hidden/>` : '')
      + (a.type === 'image' && a.has_image ? '' : `<div class="body kind">${kindText(a.type)}${['video', 'audio', 'file', 'unsupported'].includes(a.type) ? `. ${t('inbox.open_in_app')}` : ''}</div>`)).join('');
    const body = m.status === 'deleted' ? `<div class="body gone">${t('inbox.deleted')}</div>` : (parts + (m.text ? `<div class="body">${escHtml(m.text)}</div>` : ''));
    return `${divider}<div class="bubble ${m.mine ? 'mine' : ''}">${about}${body}${meta}</div>`;
  });
  return rows.join('') + (c.ai_working ? `<div class="day" role="status">${t('inbox.writing')}</div>` : '');
}

// The pictures need the login, so they are fetched and not linked
async function loadPictures(log) {
  for (const img of log.querySelectorAll('img[data-src]')) {
    const src = img.dataset.src;
    try {
      inbox.pictures[src] = inbox.pictures[src] || request(src).then(r => r.blob()).then(b => URL.createObjectURL(b));
      img.onload = () => { if (log.scrollHeight - log.scrollTop - log.clientHeight < img.offsetHeight + 80) log.scrollTop = log.scrollHeight; };
      img.src = await inbox.pictures[src];
      img.hidden = false;
    } catch(e) { img.replaceWith(Object.assign(document.createElement('div'), { className: 'body kind', textContent: t('inbox.no_picture') })); }
  }
}

function drawFoot(c) {
  const draft = c.messages.find(m => m.status === 'draft');
  const key = JSON.stringify([c.id, draft?.id, draft?.text, c.window_open, c.status, c.reason, lang]);
  if (key === inbox.footKey) return;
  const old = $('chat-text');
  const typed = old && !old.disabled && inbox.footChat === c.id ? old.value : '', focused = old && document.activeElement === old;
  inbox.footKey = key; inbox.footChat = c.id;
  const showDraft = draft && c.window_open;
  const explain = c.status === 'needs_you' && !['', 'draft', 'window_closed', 'comment', 'no_ai', 'paused'].includes(c.reason);
  $('chat-foot').innerHTML = `
    ${c.window_open ? '' : `<div class="note warn"><div>${t('inbox.closed')}</div></div>`}
    ${explain ? `<div class="note warn"><div>${t(`reason.${c.reason}`)}</div></div>` : ''}
    ${showDraft ? `<div class="draft"><small>${t('inbox.suggestion')}</small><p>${escHtml(draft.text)}</p><div class="row">
      <button class="btn btn-primary" onclick="sendDraft(this)">${t('send')}</button>
      <button class="btn" onclick="editDraft()">${t('edit')}</button>
      <button class="btn btn-ghost" onclick="dismissDraft(this)">${t('dismiss')}</button></div></div>` : ''}
    <form class="composer" onsubmit="sendMessage(event)">
      ${c.channel === 'dm' ? `<button type="button" class="icon-btn" onclick="pickProduct()" aria-label="${t('inbox.insert')}" title="${t('inbox.insert')}" ${c.window_open ? '' : 'disabled'}>${IC.tag}</button>` : ''}
      <textarea id="chat-text" rows="1" maxlength="4000" placeholder="${t('inbox.placeholder')}" aria-label="${t('inbox.placeholder')}" oninput="growText(this)" onkeydown="textKey(event)" ${c.window_open ? '' : 'disabled'}></textarea>
      <button class="btn btn-primary" id="chat-send" aria-label="${t('send')}" ${c.window_open ? '' : 'disabled'}>${IC.send}</button>
    </form>`;
  if (typed) { $('chat-text').value = typed; growText($('chat-text')); }
  if (focused) $('chat-text').focus();
}
function growText(el) { el.style.height = 'auto'; el.style.height = `${Math.min(el.scrollHeight + 2, 160)}px`; }
function textKey(e) {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && matchMedia('(hover: hover)').matches) { e.preventDefault(); e.target.form.requestSubmit(); }
}

function _applied(chat) { if (inbox.openId === chat.id) drawChat(chat); loadInbox(true).catch(() => {}); }
function chatPath(rest = '') { return `/inbox/conversations/${inbox.openId}${rest}`; }

async function sendMessage(ev) {
  ev.preventDefault();
  const el = $('chat-text'), text = el.value.trim();
  if (!text) return;
  $('chat-send').disabled = el.disabled = true;
  try { const chat = await api(chatPath('/send'), 'POST', { text }); el.value = ''; inbox.footKey = ''; el.disabled = false; _applied(chat); }
  catch(e) { inbox.chatKey = ''; await loadInbox(true).catch(() => {}); }
  finally { if (el.isConnected) { $('chat-send').disabled = el.disabled = !inbox.chat?.window_open; el.focus(); } }
}
async function sendDraft(btn) { try { _applied(await withBusy(btn, () => api(chatPath('/draft/send'), 'POST', {}))); } catch(e) { loadInbox(true).catch(() => {}); } }
async function dismissDraft(btn) { try { _applied(await withBusy(btn, () => api(chatPath('/draft'), 'DELETE'))); } catch(e) {} }
async function editDraft() {
  const text = inbox.chat.messages.find(m => m.status === 'draft')?.text || '';
  try { _applied(await api(chatPath('/draft'), 'DELETE')); } catch(e) { return; }
  const el = $('chat-text'); el.value = text; growText(el); el.focus();
}
async function changeChat(body) { try { _applied(await api(chatPath(), 'PATCH', body)); } catch(e) {} }
function toggleChatAi(on) { changeChat({ ai_paused: !on }).then(() => toast(t(on ? 'inbox.ai_on' : 'inbox.ai_off'), 'info')); }

function chatMenu() {
  const c = inbox.chat;
  openSheet(c.title, `<div class="menu-list">
    ${c.status === 'needs_you' ? `<button class="menu-item" onclick="closeSheet();changeChat({status:'done'})">${IC.st_approve}<span>${t('inbox.done')}</span></button>` : ''}
    <button class="menu-item" onclick="closeSheet();changeChat({is_lead:${!c.is_lead}})">${IC.tag}<span>${t(c.is_lead ? 'inbox.not_order' : 'inbox.is_order')}</span></button>
    <button class="menu-item err-txt" onclick="deleteChat()">${IC.x}<span>${t('inbox.delete')}</span></button></div>`);
}
async function deleteChat() {
  if (!confirm(t('inbox.delete.sure'))) return;
  try { await api(chatPath(), 'DELETE'); closeSheet(); navigate('inbox', null, { replace: true }); } catch(e) {}
}

// ── Order ───────────────────────────────────────────────────────────────────
function drawOrder(c) {
  const key = JSON.stringify([c.id, c.is_lead, c.order, c.sold, lang]), box = $('chat-order');
  if (box.dataset.key === key) return;
  box.dataset.key = key;
  box.innerHTML = c.is_lead ? `<div class="order"><span>${IC.bag}<b>${escHtml([c.order?.product, c.order?.name].filter(Boolean).join(', ') || t('inbox.order'))}</b></span>
      <button class="btn btn-primary" onclick="confirmSheet()">${t('order.confirm')}</button></div>`
    : c.sold ? `<button class="order" onclick="openOrder(${c.sold.id})"><span>${IC.bag}<b>#${c.sold.number}</b> ${escHtml(c.sold.title)}</span>${statusText(c.sold.status)}</button>` : '';
}
async function confirmSheet() {
  const c = inbox.chat;
  let products = [];
  try { products = (await api('/cook?tab=on_sale')).items; } catch(e) { return; }
  const sent = c.messages.findLast(m => m.product)?.product, name = c.order?.product || sent?.name || '';
  inbox.products = products;
  openSheet(t('inbox.order'), `<form onsubmit="confirmOrder(event)">
    ${fieldRow(t('order.product'), `<input type="text" id="order-product" required maxlength="300" list="order-products" autocomplete="off" value="${escHtml(name)}" onchange="priceOfOrder();saveOrder()"/>`)}
    <datalist id="order-products">${products.map(p => `<option value="${escHtml(p.name)}"></option>`).join('')}</datalist>
    ${fieldRow(t('cook.price'), '<input type="number" id="order-total" required min="0" max="1000000" step="0.01" inputmode="decimal"/>')}
    ${['name', 'phone', 'address'].map(f => fieldRow(t(`order.${f}`), `<input type="${f === 'phone' ? 'tel' : 'text'}" id="order-${f}" maxlength="300" value="${escHtml(c.order?.[f] || '')}" onchange="saveOrder()"/>`)).join('')}
    <div class="sheet-actions"><button class="btn btn-primary">${t('order.confirm')}</button>
      <button type="button" class="btn" onclick="closeSheet();changeChat({ is_lead: false })">${t('inbox.not_order')}</button></div></form>`);
  priceOfOrder();
}
function _orderProduct() { const name = $('order-product').value.trim(); return inbox.products.find(p => p.name === name); }
function priceOfOrder() { const p = _orderProduct(); if (p?.price) $('order-total').value = p.price; }
function _orderFields() { return Object.fromEntries(['product', 'name', 'phone', 'address'].map(f => [f, $(`order-${f}`).value.trim()])); }
async function saveOrder() { try { await api(chatPath('/order'), 'PUT', _orderFields()); } catch(e) {} }
async function confirmOrder(ev) {
  ev.preventDefault();
  try {
    const order = await withBusy(ev.submitter, () => api(chatPath('/confirm-order'), 'POST', { ..._orderFields(), total: Number($('order-total').value), product_id: _orderProduct()?.id || null }));
    closeSheet();
    toast(t('order.confirmed', { n: order.number }));
    loadBestSeller();
  } catch(e) { if (e.status === 409) closeSheet(); }
  loadInbox(true).catch(() => {});
}

// ── Insert product ──────────────────────────────────────────────────────────
async function pickProduct() {
  openSheet(t('inbox.insert'), loadingState());
  let products = [];
  try { products = (await api('/cook?tab=on_sale')).items; } catch(e) { closeSheet(); return; }
  if (!$('sheet')) return;
  $('sheet').querySelector('.sheet-body').innerHTML = products.length ? products.map(p => `
    <button class="pick" onclick="sendProduct(this, ${p.id})">${p.images.length ? `<img src="${imageUrl(p.images[0])}" alt="" loading="lazy"/>` : '<i class="nopic"></i>'}
      <span><b>${escHtml(p.name)}</b><br/>${money(p.price)}${p.in_stock === false ? ` · ${t('sold_out')}` : ''}</span></button>`).join('')
    : emptyState(IC.tag, t('inbox.no_products'));
}
async function sendProduct(btn, id) {
  try { const chat = await withBusy(btn, () => api(chatPath('/product'), 'POST', { product_id: id })); closeSheet(); _applied(chat); }
  catch(e) { closeSheet(); loadInbox(true).catch(() => {}); }
}

// ── Test messages, only when the server is not in production ────────────────
function simulateInbox() {
  openSheet(t('inbox.test'), `<form onsubmit="sendTest(event)">${fieldRow(t('inbox.test.text'), `<textarea id="test-text" rows="3" required maxlength="1000">${t('inbox.test.example')}</textarea>`)}
    <button class="btn btn-primary btn-wide">${t('send')}</button></form>`);
}
async function sendTest(ev) {
  ev.preventDefault();
  try { await api('/inbox/simulate', 'POST', { text: $('test-text').value }); closeSheet(); inbox.show = 'all'; await loadInbox(); } catch(e) {}
}

registerPage('inbox', renderInbox);
