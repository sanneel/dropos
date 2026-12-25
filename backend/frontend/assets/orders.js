/* Orders the shop has confirmed, and where each one is. */

const ORDER_STATUSES = ['to_pack', 'packing', 'shipped', 'cancelled'];
const orders = { items: [] };

function statusText(status) { return `<span class="state ${status}">${t(`state.${status}`)}</span>`; }
function statusSelect(o) {
  return `<select class="state ${o.status}" aria-label="${t('order.status')}" onclick="event.stopPropagation()" onchange="setOrder(${o.id}, this.value)">${ORDER_STATUSES.map(s => `<option value="${s}" ${s === o.status ? 'selected' : ''}>${t(`state.${s}`)}</option>`).join('')}</select>`;
}
function orderRow(o) {
  return `<div class="order-row"><button class="what" onclick="openOrder(${o.id})">${productPhoto(o.image)}<span><b>${escHtml(o.title)}</b>#${o.number}</span></button>
    <span class="to">${escHtml(o.name)}<small>${escHtml(o.address)}</small></span><span class="sum">${money(o.total)}</span>${statusSelect(o)}</div>`;
}

async function renderOrders(tab) {
  setTitle(t('nav.orders'));
  setActions('');
  $('content').innerHTML = loadingState();
  const { items, counts } = await api(`/orders?show=${tab}`);
  if (currentPage !== 'orders' || currentTab !== tab) return;
  orders.items = items;
  $('content').innerHTML = `${tabBar('orders', { open: counts.open })}${items.length ? `<div class="order-list">${items.map(orderRow).join('')}</div>` : emptyState(IC.bag, t(`orders.empty.${tab}`))}`;
}

async function setOrder(id, status) {
  try { await api(`/orders/${id}`, 'PATCH', { status }); loadBestSeller(); } catch(e) {}
  closeSheet();
  if (currentPage === 'inbox') loadInbox(true).catch(() => {}); else renderPage();
}

function openOrder(id) {
  const o = (currentPage === 'inbox' ? [inbox.chat?.sold] : orders.items).find(x => x?.id === id);
  if (!o) return;
  openSheet(`#${o.number}`, `<div class="order-head">${productPhoto(o.image)}<div><b>${escHtml(o.title)}</b><span>${money(o.total)}</span><span>${fmtDate(o.created_at)}</span></div></div>
    <dl class="facts">${['name', 'phone', 'address'].filter(f => o[f]).map(f => `<dt>${t(`order.${f}`)}</dt><dd>${f === 'phone' ? `<a href="tel:${escHtml(o.phone.replace(/[^\d+]/g, ''))}">${escHtml(o.phone)}</a>` : escHtml(o[f])}</dd>`).join('')}</dl>
    <div class="states">${ORDER_STATUSES.map(s => `<button class="btn ${s === o.status ? 'on' : ''}" aria-pressed="${s === o.status}" onclick="setOrder(${id}, '${s}')">${statusText(s)}</button>`).join('')}</div>
    ${o.conversation_id && currentPage !== 'inbox' ? `<button class="btn btn-wide" onclick="navigate('inbox', '${o.conversation_id}')">${IC.chat}<span>${t('order.chat')}</span></button>` : ''}`);
}

registerPage('orders', renderOrders);
