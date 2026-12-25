/* Settings: one page, saved as you go. */

const SHOP_FIELDS = ['shop_delivery', 'shop_payment', 'shop_returns', 'shop_hours', 'shop_tone'];

async function renderSettings(section) {
  setTitle(t('nav.settings'));
  setActions('');
  const el = $('content');
  el.innerHTML = loadingState();
  await loadSettings();
  const [s, me] = [settingsData, await api('/auth/me')];
  if (currentPage !== 'settings') return;
  el.innerHTML = `<div class="narrow">
    <section class="card" id="set-instagram"><h2>Instagram</h2>${igConnectBox(s.instagram)}</section>
    <section class="card" id="set-replies"><h2>${t('settings.replies')}</h2>${repliesForm(s)}</section>
    <section class="card" id="set-shop"><h2>${t('settings.shop')}</h2>${shopForm(s)}</section>
    <section class="card" id="set-account"><h2>${t('settings.account')}</h2>
      ${fieldRow(t('owner_name'), `<input type="text" id="f-owner_name" maxlength="60" autocomplete="given-name" value="${escHtml(s.owner_name)}" onchange="saveShopField(this)"/>`)}
      <div class="setting"><div>${escHtml(me.email)}</div><button class="btn" onclick="logout()">${t('logout')}</button></div>
      <div class="setting"><div>${t('language')}</div><div>${langSwitch()}</div></div>
      ${s.advanced_mode ? `<label class="setting"><div>${t('settings.old_tools')}</div>${toggleHtml('set-advanced', s.show_advanced, 'toggleAdvanced(this.checked)')}</label>`
        : `<button class="link-btn err-txt" onclick="deleteAccountSheet()">${t('account.delete')}</button>`}
    </section>
    ${ADVANCED_PAGES.length ? `<section class="card" id="set-advanced-menu"><h2>${t('settings.old_tools')}</h2>${advancedMenu()}</section>` : ''}
  </div>`;
  loadFacts();
  if (section && section !== 'shop') $(section === 'advanced' ? 'set-advanced-menu' : `set-${section}`)?.scrollIntoView({ block: 'start' });
}

async function saveSetting(body) {
  try { await api('/settings', 'PATCH', body); Object.assign(settingsData, body); toast(t('saved')); return true; }
  catch(e) { return false; }
}

// ── Shop ────────────────────────────────────────────────────────────────────
function shopForm(s) {
  return fieldRow(t('shop.name'), `<input type="text" id="f-store_name" maxlength="80" value="${escHtml(s.store_name)}" onchange="saveShopField(this)"/>`)
    + shopFields(s, 'onchange="saveShopField(this)"');
}
const shopFields = (s, more = '', id = 'f') => `<div class="facts-ask"></div>${SHOP_FIELDS.map(k => fieldRow(t(k), `<textarea id="${id}-${k}" data-shop="${k}" rows="1" maxlength="${k === 'shop_tone' ? 300 : 1000}" placeholder="${t(`${k}.example`)}" oninput="fitText(this)" ${more}>${escHtml(s[k])}</textarea>`)).join('')}<div class="facts-known"></div>`;

function fitText(el) { el.style.height = 'auto'; el.style.height = `${el.scrollHeight + el.offsetHeight - el.clientHeight}px`; }

// What Nore learned from Instagram: it fills the empty fields, asks about the unsure ones and lists the rest
async function loadFacts() {
  document.querySelectorAll('[data-shop]').forEach(fitText);
  let f;
  try { f = await api('/facts', 'GET', null, { quiet: true }); } catch(e) { return; }
  const learned = { ...f.fields, shop_tone: f.tone.map(w => t(`tone.${w}`)).join(', ') };
  document.querySelectorAll('[data-shop]').forEach(el => {
    if (settingsData[el.dataset.shop] || el.value !== el.defaultValue) return;
    el.defaultValue = el.value = learned[el.dataset.shop];
    fitText(el);
  });
  const rows = (title, list, ask) => list.length ? `<h3>${title}</h3><div class="learned">${list.map(x => `<div><span><small>${escHtml(x.product || t(`fact.${x.topic}`))}</small>${escHtml(x.fact)}${x.instead_of ? `<del>${escHtml(x.instead_of)}</del>` : ''}</span>
    ${ask ? `<button type="button" class="icon-btn good" onclick="answerFact(this, ${x.id}, true)" aria-label="${t('facts.yes')}" title="${t('facts.yes')}">${IC.check}</button>` : ''}
    <button type="button" class="icon-btn" onclick="answerFact(this, ${x.id}, false)" aria-label="${t('facts.no')}" title="${t('facts.no')}">${IC.x}</button></div>`).join('')}</div>` : '';
  document.querySelectorAll('.facts-ask').forEach(el => { el.innerHTML = rows(t('facts.ask'), f.ask, true); });
  document.querySelectorAll('.facts-known').forEach(el => { el.innerHTML = rows(t('facts.known'), f.known, false); });
}
async function answerFact(btn, id, right) {
  try { await withBusy(btn, () => api(`/facts/${id}`, 'POST', { right })); await loadFacts(); } catch(e) {}
}
function saveShopField(el) {
  const key = el.id.slice(2), value = el.value.trim();
  if (key === 'store_name' && !value) { el.value = settingsData.store_name; return; }
  saveSetting({ [key]: value }).then(renderSidebar);
}

// ── Replies ─────────────────────────────────────────────────────────────────
function repliesForm(s) {
  return `${s.features.ai ? '' : `<div class="note warn"><div>${t('replies.no_ai')}</div></div>`}
    ${['suggest', 'auto'].map(mode => `<label class="choice"><input type="radio" name="reply-mode" value="${mode}" ${s.ai_reply_mode === mode ? 'checked' : ''} onchange="saveSetting({ ai_reply_mode: this.value })"/><b>${t(`replies.${mode}`)}</b></label>`).join('')}
    <label class="setting"><div>${t('replies.disclosure')}</div>${toggleHtml('set-disclosure', s.ai_disclosure, 'saveSetting({ ai_disclosure: this.checked })')}</label>`;
}

// ── Instagram ───────────────────────────────────────────────────────────────
function igConnectBox(o, inGuide = false) {
  if ((o.choose || []).length) return `<p style="margin-bottom:10px"><b>${t('ig.choose')}</b></p>
    ${o.choose.map(a => `<button class="btn btn-wide" style="margin-bottom:8px" data-id="${escHtml(a.id)}" onclick="igChoose(this)">@${escHtml(a.username)}</button>`).join('')}`;
  if (o.connected) return `
    ${o.missing_permissions.length ? `<div class="note warn"><div>${t('ig.missing')}</div><button class="btn" onclick="igConnect(this)">${t('ig.reconnect')}</button></div>` : ''}
    <div class="setting"><div><b>@${escHtml(o.username)}</b> · ${t('ig.connected')}</div>${inGuide ? '' : `<div class="row"><button class="btn" onclick="syncAgain(this)">${t('ig.sync')}</button><button class="btn" onclick="igDisconnect()">${t('ig.disconnect')}</button></div>`}</div>`;
  if (!o.ready) return `<div class="note warn"><div>${t('ig.not_ready')}</div></div>`;
  return `${o.needs_reconnect ? `<div class="note warn"><div>${t('ig.lost')}</div></div>` : ''}
    <button class="btn btn-primary btn-wide" onclick="igConnect(this)">${t('ig.connect')}</button>`;
}
async function igConnect(btn) {
  try {
    const r = await withBusy(btn, () => api('/instagram/oauth/start', 'POST', {}));
    if (r.url) window.location.href = r.url; else toast(t('demo'), 'info');
  } catch(e) {}
}
async function _igChanged(message) { toast(message); await loadSettings(); refreshStats(); renderPage(); }
async function igChoose(btn) {
  try { await withBusy(btn, () => api('/instagram/oauth/choose', 'POST', { id: btn.dataset.id })); await loadSettings(); refreshStats(); renderPage(); openGuide(); } catch(e) {}
}
async function igDisconnect() {
  if (!confirm(t('ig.disconnect.sure'))) return;
  try { await api('/instagram/oauth/disconnect', 'POST', {}); await _igChanged(t('ig.disconnected')); } catch(e) {}
}

// ── Account ─────────────────────────────────────────────────────────────────
function deleteAccountSheet() {
  openSheet(t('account.delete'), `<form onsubmit="deleteAccount(event)"><div class="note bad"><div>${t('account.delete.sure')}</div></div>
    ${fieldRow(t('auth.password'), '<input type="password" id="delete-password" required autocomplete="current-password"/>')}
    <button class="btn btn-danger btn-wide">${t('account.delete')}</button></form>`);
}
async function deleteAccount(ev) {
  ev.preventDefault();
  try { await api('/auth/delete-account', 'POST', { password: $('delete-password').value }); logout(false); } catch(e) {}
}
async function toggleAdvanced(on) {
  if (await saveSetting({ show_advanced: on })) location.reload();
}

registerPage('settings', renderSettings);
