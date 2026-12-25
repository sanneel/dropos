/* The first run: three steps on one page, gone when they are done or skipped. */

function needsWelcome() { return !settingsData.welcome_done && !settingsData.advanced_mode; }

async function renderWelcome() {
  setTitle(t('welcome.title'));
  setActions(`<button class="btn btn-ghost" onclick="finishWelcome()">${t('welcome.skip')}</button>`);
  const [s, { counts }] = await Promise.all([loadSettings(), api('/cook?tab=on_sale')]);
  if (currentPage !== 'welcome') return;
  const done = [s.instagram.connected, SHOP_FIELDS.some(k => s[k]), counts.on_sale + counts.saved > 0];
  if (done.every(Boolean)) { finishWelcome(); return; }
  const step = (i, title, body) => `<section class="card step ${done[i] ? 'done' : ''}"><h2><span class="num">${done[i] ? IC.check : i + 1}</span>${title}</h2>${body}</section>`;
  $('content').innerHTML = `<div class="narrow">
    ${step(0, t('ig.connect'), igConnectBox(s.instagram))}
    ${step(1, t('settings.shop'), done[1] ? '' : `<form onsubmit="saveWelcomeShop(event)">
      ${SHOP_FIELDS.map(k => fieldRow(t(k), `<input type="text" id="w-${k}" maxlength="${k === 'shop_tone' ? 300 : 1000}" placeholder="${t(`${k}.example`)}"/>`)).join('')}
      <button class="btn btn-primary btn-wide">${t('cook.save')}</button></form>`)}
    ${step(2, t('welcome.product'), done[2] ? '' : `<div class="row"><button class="btn btn-primary" onclick="editProduct(null, renderPage)">${t('cook.own')}</button>
      <button class="btn" onclick="navigate('cook')">${t('nav.cook')}</button></div>`)}</div>`;
}
async function saveWelcomeShop(ev) {
  ev.preventDefault();
  const body = Object.fromEntries(SHOP_FIELDS.map(k => [k, $(`w-${k}`).value.trim()]).filter(([, v]) => v));
  if (!Object.keys(body).length) return;
  if (await withBusy(ev.submitter, () => saveSetting(body))) renderPage();
}
async function finishWelcome() {
  try { await api('/settings', 'PATCH', { welcome_done: true }); settingsData.welcome_done = true; } catch(e) { return; }
  navigate('overview');
}
registerPage('welcome', renderWelcome);
