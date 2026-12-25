/* The first page: how the shop is doing and what waits for the owner. */

function greeting() {
  const hour = new Date().getHours(), part = hour >= 5 && hour < 12 ? 'morning' : hour >= 12 && hour < 18 ? 'afternoon' : 'evening';
  const name = settingsData.owner_name;
  return `${t(`hello.${part}`)}${name ? `, ${name}` : ''}.`;
}

async function renderOverview() {
  setTitle(greeting(), fmtDate(new Date(), { weekday: 'long', day: 'numeric', month: 'long' }));
  setActions(newPostButton());
  $('content').innerHTML = loadingState();
  const d = await api('/overview');
  if (currentPage !== 'overview') return;
  orders.items = d.orders;
  $('content').innerHTML = `
    ${settingsData.instagram?.connected ? '' : `<div class="note"><div>${t('inbox.not_connected')}</div><button class="btn btn-primary" onclick="navigate('settings','instagram')">${t('ig.connect')}</button></div>`}
    ${d.facts_to_check ? `<div class="note"><div>${t('facts.waiting', { n: d.facts_to_check })}</div><button class="btn" onclick="openGuide('shop', true)">${t('facts.check')}</button></div>` : ''}
    <div class="stats"><span class="when">${IC.clock}${t('stat.day')}</span>${[[money(d.last_day.sales), 'sales', 'orders'], [d.last_day.orders, 'orders', 'orders'], [d.last_day.to_pack, 'to_pack', 'orders'], [d.last_day.answered, 'answered', 'inbox']]
      .map(([n, key, page]) => `<button onclick="navigate('${page}')"><b>${n}</b> <span>${counted(t(`stat.${key}`), n)}</span></button>`).join('')}</div>
    <div class="ov">
      <section>${ovHead(t('ov.waiting'), t('ov.open_inbox'), 'inbox')}${d.waiting.map(ovWaiting).join('') || ovEmpty(t('inbox.empty.needs_you'))}</section>
      <section class="week">${weekChart(d.sales)}</section>
      <section>${ovHead(t('ov.orders'), t('ov.view_orders'), 'orders', 'all')}${d.orders.map(orderRow).join('') || ovEmpty(t('orders.empty.all'))}</section>
      <section>${ovHead(t('ov.posts'), t('ov.all_posts'), 'posts')}${d.posts.length ? `<div class="today">${d.posts.map(ovPost).join('')}</div>` : ovEmpty(t('ov.no_posts'))}</section>
      <div class="ov-foot">
        <section>${ovHead(t('ov.today'))}<ul class="did"><li>${IC.chat}${counted(t('today.answered', { n: d.today.answered }), d.today.answered)}</li><li>${IC.bag}${counted(t('today.orders', { n: d.today.orders }), d.today.orders)}</li><li>${IC.calendar}${counted(t('today.scheduled', { n: d.today.scheduled }), d.today.scheduled)}</li></ul></section>
        <section>${ovHead(t('ov.to_confirm'))}${d.to_confirm.map(c => `<button class="confirm-row" onclick="navigate('inbox', '${c.id}')">${c.image ? productPhoto(c.image) : face(c)}<span>${escHtml(c.product || c.title)}</span><b>${t('order.confirm.short')}</b></button>`).join('') || ovEmpty(t('ov.nothing_to_confirm'))}</section>
      </div>
      <button class="saved-card" onclick="navigate('cook', 'saved')">${d.saved ? productPhoto(d.saved.images[0]) : ''}<span><small class="caps">${t('ov.saved')}</small>
        <b>${d.saved ? escHtml(d.saved.name) : t('cook.empty.saved')}</b>${d.saved ? savedNumbers(d.saved) : ''}<em>${t('ov.open_cook')}${IC.next}</em></span></button>
    </div>`;
  loadFaces($('content'));
}

function ovHead(title, link = '', page = '', tab = '') {
  return `<div class="ov-hd"><h2>${title}</h2>${link ? `<button class="link-btn" onclick="navigate('${page}'${tab ? `, '${tab}'` : ''})">${link}${IC.next}</button>` : ''}</div>`;
}
function counted(text, n) { return n === 1 && lang === 'en' ? text.replace(/s( answered)?$/, '$1') : text; }
function ovEmpty(text) { return `<p class="ov-empty">${text}</p>`; }
function ovWaiting(c) {
  return `<button class="wait" onclick="navigate('inbox', '${c.id}')">${face(c)}<span class="msg"><b>${escHtml(c.title)}</b>${escHtml(c.text || (c.kind ? t(`kind.${c.kind}`) : ''))}</span><time>${ago(c.since)}</time><i class="go">${IC.next}</i></button>`;
}
function ovPost(p) {
  return `<button onclick="navigate('posts')">${productPhoto(p.image)}<span><b>${escHtml(p.title || 'Instagram')}</b><time>${fmtTime(p.at)}</time></span></button>`;
}
function savedNumbers(p) {
  const parts = [p.cost && t('saved.cost', { n: money(p.cost) }), p.price && t('saved.price', { n: money(p.price) }), p.profit !== null && t('saved.profit', { n: money(p.profit) })].filter(Boolean);
  return parts.length ? `<span class="nums">${parts.join(' · ')}</span>` : '';
}

function weekChart(s) {
  const at = day => new Date(`${day}T12:00:00`), short = day => fmtDate(at(day), { day: 'numeric', month: 'short' }), before = day => { const d = at(day); d.setDate(d.getDate() - 7); return d.toLocaleDateString('sv'); };
  const top = Math.max(1, ...s.days.flatMap(d => [d.total, d.before])), first = s.days[0].day, last = s.days[6].day;
  const change = s.before ? (s.total - s.before) / s.before * 100 : null, bar = n => `height:${n ? Math.max(2, n / top * 100) : 0}%`;
  const range = (a, b) => `${short(a)} - ${short(b)}`;
  return `<h3>${t('week.title')}</h3><div class="week-sum"><b>${money(s.total)}</b>
      ${change === null ? '' : `<span class="${change < 0 ? 'err-txt' : 'good'}">${change < 0 ? IC.down : IC.up}${Math.abs(change).toFixed(1).replace(/\.0$/, '')}%</span><small>${t('week.before', { n: money(s.before) })}</small>`}</div>
    <div class="bars">${s.days.map(d => `<div class="day-bars" tabindex="0" aria-label="${short(d.day)}: ${money(d.total)}, ${short(before(d.day))}: ${money(d.before)}"><div class="pair"><i class="was" style="${bar(d.before)}"></i><i style="${bar(d.total)}"></i></div>
      <span>${fmtDate(at(d.day), { weekday: 'short' })}</span><div class="tip"><b>${money(d.total)}</b> ${short(d.day)}<br/><b>${money(d.before)}</b> ${short(before(d.day))}</div></div>`).join('')}</div>
    <div class="legend"><span><i></i>${range(first, last)}</span><span><i class="was"></i>${range(before(first), before(last))}</span></div>`;
}

registerPage('overview', renderOverview);
