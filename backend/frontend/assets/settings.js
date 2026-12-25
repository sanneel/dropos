/* ═══ DropOS: settings ═══ */

async function renderSettings(tab) {
  const subs = { instagram: 'your connection', curation: 'how the AI judges products and how prices are set', automation: 'what Autopilot does and when', advanced: 'backup and danger zone', account: 'your login and shop' };
  setTitle('Settings', subs[tab] || '');
  setActions(tab === 'account' ? '' : `<button id="settings-save-btn" class="btn btn-primary" onclick="saveSettings()">Save changes</button>`);
  const el = document.getElementById('content');
  el.innerHTML = tabBar('settings') + loadingState('Loading settings…');
  let me = {};
  try { settingsData = await api('/settings'); me = await api('/auth/me'); } catch(e) { el.innerHTML = tabBar('settings') + emptyState('!', 'Could not load settings'); return; }
  try { autopilotData = await api('/autopilot'); } catch(e) {}
  const s = settingsData;
  if (s.legacy_instagram && typeof legacyInstagramPanel === 'undefined') await loadScript('assets/legacy.js?v=32');
  // All panels are rendered (so Save can read every field); only the active one is shown.
  const panel = (id, html) => `<section class="spanel ${tab === id ? 'show' : ''}" id="sp-${id}">${html}</section>`;
  el.innerHTML = tabBar('settings') + `
    <div class="settings-panels">
      ${panel('instagram', instagramPanel(s))}
      ${panel('curation', curationPanel(s))}
      ${panel('automation', automationPanel(s))}
      ${panel('advanced', advancedPanel(s))}
      ${panel('account', accountPanel(me))}
    </div>`;
  setTimeout(loadSchedulerStatus, 100);
  setTimeout(loadReplyLog, 150);
}

// ── helpers ──────────────────────────────────────────────────────────────────
const fieldRow = (label, input, help = '') => `<div class="form-group"><label>${label}</label>${input}${help ? `<div class="help">${help}</div>` : ''}</div>`;
const secretInput = (id, isSet, placeholder) => `<input type="password" id="${id}" value="" autocomplete="new-password" placeholder="${isSet ? '••••••••  saved — paste a new value to replace' : escHtml(placeholder)}"/>`;
const statusChip = (ok, okText = 'Connected', badText = 'Not set') => `<span class="chip ${ok ? 'v-strong' : 'v-text'}">${ok ? okText : badText}</span>`;

// ── Instagram ────────────────────────────────────────────────────────────────
function instagramPanel(s) {
  return `
    <div class="settings-grid">
      <div class="card">
        <div class="card-hd"><h3>Instagram</h3>${statusChip(s.instagram_connected, 'Connected', 'Not connected')}</div>
        ${igConnectBox(s.instagram || {})}
      </div>
      ${s.legacy_instagram ? legacyInstagramPanel(s) : ''}
    </div>`;
}

function igConnectBox(o) {
  if ((o.choose || []).length) return `
    <div class="card-sm">
      <b>Which account is your shop?</b>
      <div class="help" style="margin:4px 0 10px">You shared ${o.choose.length} accounts. Pick the one customers write to.</div>
      ${o.choose.map(a => `<button class="btn" style="display:block;width:100%;margin-bottom:8px;text-align:left" data-id="${escHtml(a.id)}" onclick="igChoose(this)">@${escHtml(a.username)}</button>`).join('')}
    </div>`;
  if (o.connected) return `
    <div class="hint ok">
      <b>Connected as @${escHtml(o.username || '')}</b>
      ${(o.missing_permissions || []).length ? `<div class="warn-txt" style="margin-top:6px">Some permissions were not granted, so posting or replies may not work. Reconnect and leave every box ticked.</div>` : ''}
      <div class="row" style="margin-top:8px">
        <button class="btn btn-sm" onclick="igConnect(this)">Reconnect</button>
        <button class="btn btn-sm btn-danger-ghost" onclick="igDisconnect()">Disconnect</button>
      </div>
    </div>`;
  if (!o.ready) return `<div class="hint info">Instagram is not set up on this DropOS yet.</div>`;
  return `
    <div class="card-sm">
      ${o.needs_reconnect ? `<div class="warn-txt" style="margin-bottom:8px">Instagram access was removed or has expired. Press the button to connect again.</div>` : ''}
      <button class="btn btn-primary" style="width:100%;padding:11px 14px;font-size:14px" onclick="igConnect(this)">Connect Instagram</button>
      <div class="help" style="margin-top:8px">You approve on Meta's own page. DropOS never sees your password. The account has to be a professional one (Business or Creator).</div>
    </div>`;
}

async function igConnect(btn) {
  const label = btn ? btn.textContent : '';
  if (btn) { btn.disabled = true; btn.textContent = 'Opening Instagram…'; }
  try {
    const r = await api('/instagram/oauth/start', 'POST', {});
    if (!r.url) { toast('This is the demo. In the real app Meta\'s page opens here.', 'info', 5000); return; }
    window.location.href = r.url;
  } catch(e) {
  } finally { if (btn) { btn.disabled = false; btn.textContent = label; } }
}
async function igChoose(btn) {
  btn.disabled = true;
  try { await api('/instagram/oauth/choose', 'POST', { id: btn.dataset.id }); toast('Instagram connected', 'success'); refreshStats(); renderSettings(currentTab); }
  catch(e) { btn.disabled = false; }
}
async function igDisconnect() {
  if (!confirm('Disconnect Instagram? Messages and posting stop until you connect again.')) return;
  try { await api('/instagram/oauth/disconnect', 'POST', {}); toast('Instagram disconnected', 'info'); refreshStats(); renderSettings(currentTab); } catch(e) {}
}

// ── Curation ─────────────────────────────────────────────────────────────────
function curationPanel(s) {
  return `
    <div class="settings-grid">
      <div class="card">
        <div class="card-hd"><h3>Store persona</h3><span class="muted">rendered into the AI curator prompt</span></div>
        <div class="form-row">
          ${fieldRow('Store name', `<input type="text" id="s-store-name" value="${escHtml(s.store_name || '')}" placeholder="My shop"/>`)}
          ${fieldRow('Sell price range (₾)', `<div class="row"><input type="number" id="s-price-min" value="${s.sell_price_min ?? 40}" min="0" step="1"/><span class="muted">–</span><input type="number" id="s-price-max" value="${s.sell_price_max ?? 119}" min="0" step="1"/></div>`)}
        </div>
        ${fieldRow('Target audience', `<input type="text" id="s-audience" value="${escHtml(s.target_audience || '')}" placeholder="Gen-Z couples in Georgia (ages 16–26)…"/>`)}
        ${fieldRow('Niche / store focus', `<textarea id="s-niche" rows="2">${escHtml(s.niche || '')}</textarea>`)}
        ${fieldRow('Example products that sell', `<textarea id="s-examples" rows="2">${escHtml(s.example_products || '')}</textarea>`)}
        <label class="check" style="margin-top:6px"><input type="checkbox" id="s-context-injection" ${s.ai_context_injection ? 'checked' : ''}/> Feed a summary of my past approve/reject decisions into the prompt <span class="muted">(needs ≥ 10 reviewed products)</span></label>
      </div>

      <div class="card">
        <div class="card-hd"><h3>Filters</h3><span class="muted">before the AI sees anything</span></div>
        <div class="form-row">
          ${fieldRow('Min margin (%)', `<input type="number" id="s-margin" value="${s.min_margin ?? 60}" step="5" min="0" max="95"/>`, 'Relaxed to 45% automatically when cost &gt; ₾30.')}
          ${fieldRow('Min rating <span class="muted">(Taobao)</span>', `<input type="number" id="s-rating" value="${s.min_rating ?? 4.5}" step="0.1" min="1" max="5"/>`, '1688 listings are ranked by orders instead.')}
        </div>
        <div class="help">Products the AI scores below <b>6.0</b> are rejected automatically; 6.0–7.0 land in Review as <i>needs a look</i>; above the auto-approve threshold (Automation tab) they skip review.</div>
      </div>

      <div class="card">
        <div class="card-hd"><h3>Pricing</h3><span class="muted">supplier ¥ → sell ₾</span></div>
        ${fieldRow('CNY → GEL rate', `<input type="number" id="s-exchange" value="${s.exchange_rate ?? 0.353}" step="0.001" min="0.01"/>`)}
        <div class="form-row">
          ${fieldRow('Markup · landed cost &lt; ₾10', `<input type="number" id="s-ml" value="${s.sell_markup_low ?? 3.5}" step="0.1" min="1"/>`)}
          ${fieldRow('Markup · everything else', `<input type="number" id="s-mm" value="${s.sell_markup_mid ?? 2.8}" step="0.1" min="1"/>`)}
          ${fieldRow('Markup · electronics', `<input type="number" id="s-mh" value="${s.sell_markup_high ?? 2.2}" step="0.1" min="1"/>`)}
        </div>
        <div class="help">Landed cost = (item price + ¥10 shipping for 1688 / ¥15 Taobao) × rate. Sell prices snap to ₾29.90 / ₾44.90 / ₾64.90 / x.90.</div>
      </div>
    </div>`;
}

// ── Automation ───────────────────────────────────────────────────────────────
function automationPanel(s) {
  const verdicts = s.auto_approve_verdicts || ['top_priority', 'strong_candidate'];
  const ruleRow = (cls, kwCls, rpCls, r = {}) => `
    <div class="${cls} rule-row">
      <input type="text" class="${kwCls}" value="${escHtml((r.keywords||[]).join(', '))}" placeholder="keywords, comma separated (empty = always)"/>
      <input type="text" class="${rpCls}" value="${escHtml(r.reply||'')}" placeholder="reply message"/>
      <button class="btn btn-sm btn-danger-ghost" onclick="this.closest('.rule-row').remove()" title="Remove">${IC.x}</button>
    </div>`;
  return `
    <div class="settings-grid">
      <div class="card">
        <div class="card-hd"><h3>Find products</h3><span class="muted">scheduled scans</span></div>
        <label class="check"><input type="checkbox" id="s-auto-scan" ${s.auto_scan_enabled !== false ? 'checked' : ''}/> Scan automatically</label>
        ${fieldRow('Every (hours, per brand)', `<input type="number" id="s-scan-hours" value="${s.scan_interval_hours ?? 12}" min="0.5" step="0.5" style="max-width:120px"/>`)}
        <div class="hint info" style="margin:10px 0">Keywords now live per <b>brand</b> — each market keeps its own pool, the AI tops it up, and
          Autopilot scans the best performers first. <a href="#" onclick="navigate('brands');return false">Open Brands →</a></div>
        <div class="row"><button class="btn btn-sm" onclick="triggerScheduledScan()" ${s.local_scraping_only ? 'disabled' : ''}>Scan now</button><span id="sched-status" class="muted">…</span></div>
      </div>

      <div class="card">
        <div class="card-hd"><h3>Approve &amp; clean</h3><span class="muted">what skips the review queue</span></div>
        <label class="check"><input type="checkbox" id="s-auto-approve" ${s.auto_approve_enabled !== false ? 'checked' : ''}/> Auto-approve AI winners</label>
        ${fieldRow('Minimum score', `<input type="number" id="s-auto-min" value="${s.auto_approve_min_score ?? 7}" min="6" max="10" step="0.1" style="max-width:120px"/>`, '7.0 = strong candidates and up · 8.0 = top picks only.')}
        ${fieldRow('Verdicts that qualify', `<label class="check"><input type="checkbox" id="s-v-top" ${verdicts.includes('top_priority') ? 'checked' : ''}/> Top pick</label><label class="check"><input type="checkbox" id="s-v-strong" ${verdicts.includes('strong_candidate') ? 'checked' : ''}/> Strong candidate</label>`)}
        <label class="check"><input type="checkbox" id="s-auto-clean" ${s.auto_clean_images !== false ? 'checked' : ''}/> Clean Chinese text from photos automatically <span class="muted">(needs Clipdrop key)</span></label>
        ${fieldRow('Auto-reject pending items after (days)', `<input type="number" id="s-auto-reject-days" value="${s.auto_reject_pending_days ?? 0}" min="0" step="1" style="max-width:120px"/>`, '0 = keep them in Review forever.')}
      </div>

      <div class="card">
        <div class="card-hd"><h3>Post to Instagram</h3><span class="muted">peak hours</span></div>
        <label class="check"><input type="checkbox" id="s-post-enabled" ${s.post_schedule_enabled ? 'checked' : ''}/> Post the best approved product at each slot</label>
        <label class="check"><input type="checkbox" id="s-content-rewrite" ${s.content_rewrite_enabled !== false ? 'checked' : ''}/> Rewrite the caption with the content writer right before posting <span class="muted">(hook → desire → order CTA)</span></label>
        <div class="form-row">
          ${fieldRow('Post times', `<input type="text" id="s-post-times" value="${escHtml((s.post_times || ['19:00','21:00']).join(', '))}" placeholder="19:00, 21:00"/>`)}
          ${fieldRow('Timezone', `<input type="text" id="s-post-tz" value="${escHtml(s.post_timezone || 'Asia/Tbilisi')}"/>`)}
        </div>
        <div class="form-row">
          ${fieldRow('Products per slot', `<input type="number" id="s-posts-per-slot" value="${s.posts_per_slot ?? 1}" min="1" max="5"/>`)}
          ${fieldRow('Max posts per day', `<input type="number" id="s-max-posts" value="${s.max_posts_per_day ?? 2}" min="1" max="20"/>`)}
        </div>
        <div id="posting-status" class="help">…</div>
      </div>

      <div class="card wide">
        <div class="card-hd"><h3>Answer comments &amp; DMs</h3><span class="muted">first matching rule wins · empty keywords = always</span></div>
        <div class="two">
          <div>
            <label class="check"><input type="checkbox" id="s-autoreply-enabled" ${s.instagram_auto_reply_enabled ? 'checked' : ''}/> Reply to comments</label>
            <div id="reply-rules-list" class="rules">${(s.instagram_reply_rules || []).map(r => ruleRow('reply-rule-row', 'rule-keywords', 'rule-reply', r)).join('')}</div>
            <button class="btn btn-sm" onclick="addReplyRule()">+ comment rule</button>
          </div>
          <div>
            <label class="check"><input type="checkbox" id="s-dm-enabled" ${s.instagram_dm_reply_enabled ? 'checked' : ''}/> Reply to DMs</label>
            <div id="dm-rules-list" class="rules">${(s.instagram_dm_rules || []).map(r => ruleRow('dm-rule-row', 'dm-rule-keywords', 'dm-rule-reply', r)).join('')}</div>
            <button class="btn btn-sm" onclick="addDmRule()">+ DM rule</button>
          </div>
        </div>
        <div class="form-row" style="margin-top:14px">
          ${fieldRow('Order-intent words <span class="muted">(flag as possible order in Inbox)</span>', `<input type="text" id="s-lead-keywords" value="${escHtml((s.lead_keywords || []).join(', '))}"/>`)}
        </div>
        <details class="adv"><summary>Reply log</summary><div id="reply-log-list" class="help">Loading…</div></details>
      </div>
    </div>`;
}

// ── Advanced ─────────────────────────────────────────────────────────────────
function advancedPanel(s) {
  const r = s.runtime;
  const providers = { gemini: 'Gemini', groq: 'Groq', claude: 'Claude', openai: 'OpenAI' };
  return `
    <div class="settings-grid">
      ${r ? `
      <div class="card">
        <div class="card-hd"><h3>This installation</h3></div>
        <div class="kv-list">
          <div><span>Database</span><b>${r.embedded_db ? 'embedded PostgreSQL (data/pg)' : 'external PostgreSQL'}</b></div>
          <div><span>Data directory</span><b class="mono">${escHtml(r.data_dir || '')}</b></div>
          <div><span>Mode</span><b>${r.production ? 'production' : 'development'} ${r.production ? '' : `· <a href="/docs" target="_blank">API docs</a>`}</b></div>
          <div><span>Image storage</span><b>${r.image_storage_set ? 'Supabase' : 'none (supplier CDN)'}</b></div>
          <div><span>Version</span><b>${APP_VERSION}</b></div>
        </div>
        ${Object.entries(providers).map(([id, name]) => `
        <div class="kv" style="margin-top:8px"><span>${name}</span>${statusChip(r.providers?.[id], 'Set')}<button class="btn btn-sm" id="test-${id}-btn" onclick="testApiKey('${id}')" ${r.providers?.[id] ? '' : 'disabled'}>Test</button></div>
        <div id="${id}-test-result" class="help" style="display:none"></div>`).join('')}
        <div class="help">Keys are set in <code>.env</code> on the server.</div>
      </div>
      <div class="card">
        <div class="card-hd"><h3>Writer model</h3></div>
        ${fieldRow('Used for captions and keywords', `<select id="s-content-provider">${[['auto', 'Best available'], ['claude', 'Claude'], ['openai', 'OpenAI'], ['gemini', 'Gemini'], ['groq', 'Groq']]
          .map(([v, l]) => `<option value="${v}" ${(s.content_provider || 'auto') === v ? 'selected' : ''}>${l}</option>`).join('')}</select>`)}
        ${fieldRow('Gemini model', `<input type="text" id="s-gemini-model" value="${escHtml(s.gemini_model || '')}" class="mono"/>`)}
        ${fieldRow('Claude model', `<input type="text" id="s-anthropic-model" value="${escHtml(s.anthropic_model || '')}" class="mono"/>`)}
        ${fieldRow('OpenAI model', `<input type="text" id="s-openai-model" value="${escHtml(s.openai_model || '')}" class="mono"/>`)}
      </div>
      <div class="card">
        <div class="card-hd"><h3>Product source</h3></div>
        ${fieldRow('Platform', `<select id="s-cssbuy-source">${[['1688', '1688'], ['taobao', 'Taobao'], ['both', 'Both']]
          .map(([v, l]) => `<option value="${v}" ${String(s.cssbuy_source || '1688') === v ? 'selected' : ''}>${l}</option>`).join('')}</select>`)}
        <label class="check"><input type="checkbox" id="s-local-only" ${s.local_scraping_only ? 'checked' : ''}/> Store data here, search from another computer only</label>
        ${fieldRow('Upload token', secretInput('s-ingest-token', s.ingest_api_token_set, 'a private random token'), 'Used by <code>local_scrape_upload.py</code>.')}
      </div>
      <div class="card">
        <div class="card-hd"><h3>Google Sheets backup</h3><span class="muted">optional</span></div>
        ${fieldRow('Spreadsheet ID', `<input type="text" id="s-sheets-id" value="${escHtml(s.google_sheets_id || '')}"/>`, 'From the sheet URL after /d/')}
        <div class="row"><button class="btn btn-sm" onclick="backupToSheets()">Backup now</button><button class="btn btn-sm" onclick="restoreFromSheets()">Restore</button><button class="btn btn-sm" onclick="exportToSheets()">Export approved</button></div>
      </div>` : ''}
      <div class="card danger">
        <div class="card-hd"><h3>Danger zone</h3></div>
        <p class="help">Permanently delete all products, scans and history of this shop. Settings are kept.</p>
        <button class="btn btn-sm btn-danger" onclick="resetDatabase()">Delete all products</button>
      </div>
    </div>`;
}

// ── Account ──────────────────────────────────────────────────────────────────
function accountPanel(me) {
  const owner = me.workspace?.id === 1;
  return `
    <div class="settings-grid">
      <div class="card">
        <div class="card-hd"><h3>Account</h3></div>
        <div class="kv-list">
          <div><span>Shop</span><b>${escHtml(me.workspace?.name || '')}</b></div>
          <div><span>Email</span><b>${escHtml(me.email || '')}</b></div>
        </div>
        <div class="row" style="margin-top:12px"><button class="btn btn-sm" onclick="logout()">Log out</button></div>
      </div>
      ${owner ? '' : `
      <div class="card danger">
        <div class="card-hd"><h3>Delete account</h3></div>
        <p class="help">Deletes your shop, products, messages and Instagram connection. This cannot be undone.</p>
        <form onsubmit="deleteAccount(event)">
          ${fieldRow('Your password', `<input type="password" id="delete-password" required autocomplete="current-password"/>`)}
          <button class="btn btn-sm btn-danger" type="submit">Delete my account</button>
        </form>
      </div>`}
    </div>`;
}
async function deleteAccount(ev) {
  ev.preventDefault();
  if (!confirm('Delete your shop and everything in it?')) return;
  try {
    await api('/auth/delete-account', 'POST', { password: document.getElementById('delete-password').value });
    toast('Your account was deleted', 'success');
    logout(false);
  } catch(e) {}
}

// ── Save ─────────────────────────────────────────────────────────────────────
async function saveSettings() {
  const saveBtn = document.getElementById('settings-save-btn');
  if (saveBtn) { saveBtn.disabled = true; saveBtn.textContent = 'Saving…'; }
  const g = id => document.getElementById(id);
  const has = id => !!g(id);
  const num = (id, d) => { const v = parseFloat(g(id)?.value); return isNaN(v) ? d : v; };
  const data = {};
  // text / numeric (only when the input exists)
  const txt = { 's-store-name': 'store_name', 's-audience': 'target_audience', 's-niche': 'niche', 's-examples': 'example_products',
    's-cssbuy-source': 'cssbuy_source', 's-sheets-id': 'google_sheets_id',
    's-post-tz': 'post_timezone', 's-gemini-model': 'gemini_model',
    's-content-provider': 'content_provider', 's-anthropic-model': 'anthropic_model', 's-openai-model': 'openai_model',
    's-ig-backend': 'instagram_backend', 's-igp-user': 'ig_private_username',
    's-ig-country': 'ig_country', 's-ig-locale': 'ig_locale', 's-ig-proxy': 'ig_proxy' };
  for (const [id, key] of Object.entries(txt)) if (has(id)) data[key] = (g(id).value || '').trim();
  const nums = { 's-price-min': ['sell_price_min', 40], 's-price-max': ['sell_price_max', 119], 's-margin': ['min_margin', 60], 's-rating': ['min_rating', 4.5],
    's-exchange': ['exchange_rate', 0.353], 's-ml': ['sell_markup_low', 3.5], 's-mm': ['sell_markup_mid', 2.8], 's-mh': ['sell_markup_high', 2.2],
    's-scan-hours': ['scan_interval_hours', 12], 's-auto-min': ['auto_approve_min_score', 7], 's-auto-reject-days': ['auto_reject_pending_days', 0],
    's-posts-per-slot': ['posts_per_slot', 1], 's-max-posts': ['max_posts_per_day', 2],
    's-ig-cc': ['ig_country_code', 995], 's-ig-tzoff': ['ig_timezone_offset', 14400],
    's-ig-dmin': ['ig_delay_min', 1.5], 's-ig-dmax': ['ig_delay_max', 4],
    's-ig-poll': ['ig_poll_minutes', 5], 's-ig-qstart': ['ig_quiet_start', 1],
    's-ig-qend': ['ig_quiet_end', 7], 's-ig-jitter': ['ig_post_jitter_min', 20] };
  for (const [id, [key, d]] of Object.entries(nums)) if (has(id)) data[key] = num(id, d);
  const bools = { 's-local-only': 'local_scraping_only', 's-context-injection': 'ai_context_injection', 's-auto-scan': 'auto_scan_enabled',
    's-auto-approve': 'auto_approve_enabled', 's-auto-clean': 'auto_clean_images', 's-post-enabled': 'post_schedule_enabled',
    's-autoreply-enabled': 'instagram_auto_reply_enabled', 's-dm-enabled': 'instagram_dm_reply_enabled',
    's-igb-enabled': 'ig_browser_enabled', 's-igb-headed': 'ig_browser_headed',
    's-content-rewrite': 'content_rewrite_enabled' };
  for (const [id, key] of Object.entries(bools)) if (has(id)) data[key] = !!g(id).checked;
  if (has('s-scan-kw')) data.scan_keywords = g('s-scan-kw').value.split('\n').map(s => s.trim()).filter(Boolean);
  if (has('s-post-times')) { const t = g('s-post-times').value.split(',').map(x => x.trim()).filter(x => /^\d{1,2}:\d{2}$/.test(x)); data.post_times = t.length ? t : ['19:00', '21:00']; }
  if (has('s-lead-keywords')) data.lead_keywords = g('s-lead-keywords').value.split(',').map(x => x.trim()).filter(Boolean);
  if (has('s-v-top') || has('s-v-strong')) { const v = []; if (g('s-v-top')?.checked) v.push('top_priority'); if (g('s-v-strong')?.checked) v.push('strong_candidate'); data.auto_approve_verdicts = v.length ? v : ['top_priority']; }
  if (has('reply-rules-list')) data.instagram_reply_rules = _collectReplyRules();
  if (has('dm-rules-list')) data.instagram_dm_rules = _collectDmRules();
  // secrets: only when typed
  const secrets = { 's-ingest-token': 'ingest_api_token', 's-igp-pass': 'ig_private_password', 's-igp-sid': 'ig_session_id' };
  for (const [id, key] of Object.entries(secrets)) { const v = g(id)?.value?.trim(); if (v) data[key] = v; }
  try {
    await api('/settings', 'PATCH', data);
    toast('Settings saved', 'success');
    setTimeout(() => renderSettings(currentTab), 300);
  } catch(e) {
  } finally { if (saveBtn) { saveBtn.disabled = false; saveBtn.textContent = 'Save changes'; } }
}

// ── Helpers (rules, status, tests, sheets, danger) ───────────────────────────
function _ruleRowHtml(cls, kwCls, rpCls) {
  return `<input type="text" class="${kwCls}" placeholder="keywords, comma separated (empty = always)"/><input type="text" class="${rpCls}" placeholder="reply message"/><button class="btn btn-sm btn-danger-ghost" onclick="this.closest('.rule-row').remove()" title="Remove">${IC.x}</button>`;
}
function addReplyRule() { const list = document.getElementById('reply-rules-list'); const row = document.createElement('div'); row.className = 'reply-rule-row rule-row'; row.innerHTML = _ruleRowHtml('reply-rule-row', 'rule-keywords', 'rule-reply'); list.appendChild(row); row.querySelector('input')?.focus(); }
function _collectReplyRules() { return [...document.querySelectorAll('.reply-rule-row')].map(row => ({ keywords: (row.querySelector('.rule-keywords')?.value || '').split(',').map(k => k.trim()).filter(Boolean), reply: row.querySelector('.rule-reply')?.value?.trim() || '' })).filter(r => r.reply); }
function addDmRule() { const list = document.getElementById('dm-rules-list'); const row = document.createElement('div'); row.className = 'dm-rule-row rule-row'; row.innerHTML = _ruleRowHtml('dm-rule-row', 'dm-rule-keywords', 'dm-rule-reply'); list.appendChild(row); row.querySelector('input')?.focus(); }
function _collectDmRules() { return [...document.querySelectorAll('.dm-rule-row')].map(row => ({ keywords: (row.querySelector('.dm-rule-keywords')?.value || '').split(',').map(k => k.trim()).filter(Boolean), reply: row.querySelector('.dm-rule-reply')?.value?.trim() || '' })).filter(r => r.reply); }

async function loadSchedulerStatus() {
  try {
    const st = await api('/scheduler/status');
    const el = document.getElementById('sched-status');
    if (el) {
      const j = st.jobs?.[0];
      el.textContent = !st.running ? (settingsData.local_scraping_only ? 'Server scraping off — upload from the local scraper' : 'Scan loop not running')
        : j?.scanning ? 'Scanning now…' : `Autopilot scan loop running${j?.last_run ? ' · last: ' + j.last_run : ''}${j?.last_error ? ' · last error: ' + j.last_error : ''}`;
    }
    const pel = document.getElementById('posting-status');
    if (pel) {
      const jobs = st.posting?.jobs || [];
      if (!st.posting?.running) pel.textContent = 'Posting scheduler not running';
      else if (!jobs.length) pel.textContent = 'No post times planned';
      else pel.innerHTML = (settingsData.post_schedule_enabled && autopilotData?.enabled ? '<span class="ok-txt">Active</span>' : '<span class="warn-txt">Planned but ' + (autopilotData?.enabled ? 'posting is off' : 'Autopilot is off') + '</span>')
          + ' · next: ' + jobs.map(j => j.next_run ? escHtml(new Date(j.next_run).toLocaleString(undefined, { weekday: 'short', hour: '2-digit', minute: '2-digit' })) : '—').join(', ');
    }
  } catch(e) { const el = document.getElementById('sched-status'); if (el) el.textContent = 'Backend offline'; }
}
async function loadReplyLog() {
  const el = document.getElementById('reply-log-list'); if (!el) return;
  try {
    const rows = await api('/instagram/reply-log', 'GET');
    if (!rows.length) { el.textContent = 'No replies sent yet.'; return; }
    el.innerHTML = rows.slice(0, 20).map(r => `<div class="log-row"><span class="mono muted">${escHtml(r.replied_at?.slice(0,16).replace('T',' ') || '')}</span> ${escHtml(r.reply_type || '')} → ${escHtml(r.matched_rule?.slice(0,60) || '')}</div>`).join('');
  } catch { el.textContent = 'Could not load log.'; }
}
async function resetDatabase() {
  if (!confirm('Delete ALL products, scans and history? This cannot be undone.')) return;
  if (!confirm('Final confirmation: wipe the entire catalog?')) return;
  try { const res = await api('/admin/reset-database', 'POST'); if (res.ok) { toast('Database reset', 'success'); refreshStats(); navigate('home'); } } catch(e) {}
}
async function triggerScheduledScan() {
  try {
    const res = await api('/scheduler/trigger', 'POST', {});
    toast(`Scan started (job #${res.job_id})`, 'success');
    activeJob = { id: res.job_id, status: 'queued', progress: 0 };
    if (activeJobPoll) clearInterval(activeJobPoll);
    activeJobPoll = setInterval(pollActiveJob, 2000);
    navigate('scans', 'new');
  } catch(e) {}
}
async function exportToSheets() { try { const res = await api('/sheets/export', 'POST', {}); toast(`Exported ${res.exported} products${res.mock ? ' (mock — Sheets not configured)' : ''}`, 'success'); } catch(e) {} }
async function backupToSheets() { try { const res = await api('/sheets/backup', 'POST', {}); toast(res.ok ? `Backed up ${res.products?.saved ?? 0} products` : 'Backup skipped — Sheets not configured', res.ok ? 'success' : 'info'); } catch(e) {} }
async function restoreFromSheets() {
  if (!confirm('Restore settings and products from Google Sheets? Matching products will be updated.')) return;
  try { const res = await api('/sheets/restore', 'POST', {}); toast(`Restored ${res.products || 0} products and ${res.settings || 0} settings`, 'success'); await refreshStats(); renderSettings(currentTab); } catch(e) {}
}
async function testApiKey(provider) {
  const btn = document.getElementById(`test-${provider}-btn`); const resultEl = document.getElementById(`${provider}-test-result`);
  if (!btn || !resultEl) return;
  btn.disabled = true; btn.textContent = 'Testing…'; resultEl.style.display = 'block'; resultEl.className = 'help'; resultEl.textContent = 'Connecting…';
  try {
    const res = await api('/ai/test', 'POST', { provider });
    if (res.ok) { resultEl.className = 'help ok-txt'; resultEl.textContent = `✓ ${res.model || provider} working — ${res.latency_ms || '?'} ms`; }
    else { resultEl.className = 'help err-txt'; resultEl.textContent = `✗ ${res.error || 'Connection failed'}`; }
  } catch(e) { resultEl.className = 'help err-txt'; resultEl.textContent = `✗ ${e.message || 'Request failed'}`; }
  finally { btn.disabled = false; btn.textContent = 'Test'; }
}

registerPage('settings', renderSettings);
