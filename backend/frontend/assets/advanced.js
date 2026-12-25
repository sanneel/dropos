/* nore.ge: the tools of the single shop version. Loaded only when the shop has advanced_mode. */

const APP_VERSION = 'v13';
let stats = {};
let autopilotData = null;
let selectedProducts = new Set();
let activeJobPoll = null;

ADVANCED_PAGES.push(
  { id: 'home',       label: 'Autopilot',  icon: 'bolt' },
  { id: 'review',     label: 'Review',     icon: 'review',    tabs: [['queue', 'Needs decision'], ['textEdit', 'Text edit'], ['rejected', 'Rejected']] },
  { id: 'catalog',    label: 'Catalog',    icon: 'tag',       tabs: [['queue', 'Queue'], ['posted', 'Posted'], ['all', 'All products']] },
  { id: 'brands',     label: 'Brands and keywords', icon: 'brands' },
  { id: 'scans',      label: 'Scans',      icon: 'scans',     tabs: [['new', 'New scan'], ['link', 'Add by link'], ['history', 'History']] },
  { id: 'analytics',  label: 'Analytics',  icon: 'analytics', tabs: [['overview', 'Overview'], ['margins', 'Margins'], ['insights', 'Insights']] },
  { id: 'assistant',  label: 'Assistant',  icon: 'assistant' },
  { id: 'curation',   label: 'Curation',   icon: 'st_score' },
  { id: 'automation', label: 'Automation', icon: 'st_reply' },
  { id: 'system',     label: 'Installation and backup', icon: 'settings' },
);
pageDef('settings').tabs.push('advanced');

async function loadAdvanced() {
  document.head.append(Object.assign(document.createElement('link'), { rel: 'stylesheet', href: 'assets/advanced.css?v=43' }));
  scanSource = String(settingsData.cssbuy_source || '1688');
  scanKeywords = [...(settingsData.scan_keywords || [])];
  for (const name of ['products', 'home', 'review', 'catalog', 'brands', 'scans', 'analytics', 'assistant']) await loadScript(`assets/${name}.js?v=43`);
}
async function refreshAdvancedStats() {
  try { stats = await api('/stats', 'GET', null, { quiet: true }); autopilotData = await api('/autopilot', 'GET', null, { quiet: true }); } catch(e) {}
}
function leaveAdvancedPage() {
  selectedProducts.clear();
  $('selection-bar')?.remove();
  if (typeof closeDetail === 'function') closeDetail();
}

// ── State shared by the older pages ─────────────────────────────────────────
let queueProducts = [], queueTotal = 0, queueSort = 'score';
let approvedProducts = [], approvedTotal = 0;
let textEditProducts = [], textEditTotal = 0;
let rejectedProducts = [], rejectedTotal = 0;
let scanKeywords = [];
let scanSource   = '1688';
let activeJob = null;
let rejectTargetId = null;
let catalogProducts = [], catalogTotal = 0, catalogStage = 'all', catalogSearch = '', catalogPage = 0;
let pipelineJobs = [], pipelineJobId = null, pipelineActiveStage = null, pipelineData = null;
let analyticsTab = 'overview';
let brandsCache = [];          // light list for filters/selectors
let brandFilter = null;        // product-list filter (null = all brands)
let scanBrandId = null;        // brand the New scan form targets

async function loadBrandsCache(force = false) {
  if (brandsCache.length && !force) return brandsCache;
  try { brandsCache = (await api('/brands')).brands || []; } catch(e) { brandsCache = []; }
  return brandsCache;
}
function brandName(id) { return brandsCache.find(b => b.id === id)?.name || `#${id}`; }
function brandFilterChips(onchange) {
  if (brandsCache.length < 2) return '';
  const chip = (id, label) => `<button class="fchip ${brandFilter === id ? 'active' : ''}" onclick="brandFilter=${id === null ? 'null' : id};${onchange}">${escHtml(label)}</button>`;
  return `<span class="muted" style="margin:0 2px">·</span>` + chip(null, 'All brands') + brandsCache.map(b => chip(b.id, b.name)).join('');
}


function curView() {
  if (currentPage === 'review') return currentTab === 'textEdit' ? 'textEdit' : currentTab === 'rejected' ? 'REJECTED' : 'queue';
  if (currentPage === 'catalog') return currentTab === 'posted' ? 'LIVE' : currentTab === 'all' ? 'catalog' : 'REVIEWED';
  if (currentPage === 'scans') return currentTab === 'history' ? 'scans' : 'scan';
  if (currentPage === 'assistant') return 'chat';
  return currentPage;
}
function relTime(iso) {
  if (!iso) return '';
  const d = new Date(iso); const diff = (Date.now() - d.getTime()) / 1000;
  if (isNaN(diff)) return '';
  if (diff < 45) return 'just now';
  if (diff < 3600) return `${Math.round(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.round(diff / 3600)}h ago`;
  if (diff < 86400 * 7) return `${Math.round(diff / 86400)}d ago`;
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
}
function untilTime(iso) {
  if (!iso) return '';
  const diff = (new Date(iso).getTime() - Date.now()) / 1000;
  if (isNaN(diff)) return '';
  if (diff <= 0) return 'now';
  if (diff < 3600) return `in ${Math.max(1, Math.round(diff / 60))}m`;
  if (diff < 86400) return `in ${Math.round(diff / 3600)}h`;
  return `in ${Math.round(diff / 86400)}d`;
}
function pct(v) { return `${Number(v || 0).toFixed(0)}%`; }

// ── Global keyboard shortcuts (product grids) ───────────────────────────────
let activeRowIndex = 0;
let hotkeysEnabled = true;
function applyActiveRow() {
  document.querySelectorAll('.product-card').forEach(el => el.classList.remove('active-row'));
  const cards = document.querySelectorAll('.product-card');
  if (cards.length > 0 && activeRowIndex >= 0 && activeRowIndex < cards.length) {
    const target = cards[activeRowIndex];
    target.classList.add('active-row');
    target.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }
}
document.addEventListener('keydown', (e) => {
  if (!hotkeysEnabled || $('sheet') || !['review', 'catalog'].includes(currentPage)) return;
  const tag = document.activeElement?.tagName;
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || document.activeElement?.isContentEditable) return;
  if (e.key === 'Escape') { closeDetail(); closeRejectModal(); return; }
  if (e.key === '?') { toast('Hotkeys: j/k move · a approve · r reject · Enter open · Esc close', 'info', 5000); return; }
  const cards = document.querySelectorAll('.product-card');
  if (!cards.length) return;
  const view = curView();
  if (e.key === 'j' || e.key === 'ArrowDown') { activeRowIndex = Math.min(activeRowIndex + 1, cards.length - 1); applyActiveRow(); e.preventDefault(); }
  else if (e.key === 'k' || e.key === 'ArrowUp') { activeRowIndex = Math.max(activeRowIndex - 1, 0); applyActiveRow(); e.preventDefault(); }
  else if (e.key === 'Enter') { const m = cards[activeRowIndex]?.id.match(/card-(\d+)/); if (m) showDetail(parseInt(m[1])); }
  else if (e.key === 'a' || e.key === 'A' || e.key === 'r' || e.key === 'R') {
    if (!['queue', 'textEdit', 'REVIEWED'].includes(view)) return;
    const target = cards[activeRowIndex]; const m = target && target.id.match(/card-(\d+)/); if (!m) return;
    const pid = parseInt(m[1]); const approve = e.key === 'a' || e.key === 'A';
    if (approve && view === 'REVIEWED') { quickPost(pid); return; }
    api('/products/bulk-status', 'POST', { product_ids: [pid], stage: approve ? 'REVIEWED' : 'REJECTED' }).then(res => {
      if (res.skipped?.length) { toast('Nothing changed', 'error'); return; }
      toast(approve ? 'Approved' : 'Rejected', 'success');
      [queueProducts, textEditProducts, approvedProducts].forEach(list => { const i = list.findIndex(p => p.id === pid); if (i >= 0) list.splice(i, 1); });
      selectedProducts.delete(pid); target.remove();
      activeRowIndex = Math.min(activeRowIndex, Math.max(0, document.querySelectorAll('.product-card').length - 1));
      applyActiveRow(); refreshStats();
    }).catch(() => {});
  }
});

// ── Settings of these tools ─────────────────────────────────────────────────
const secretInput = (id, isSet, placeholder) => `<input type="password" id="${id}" value="" autocomplete="new-password" placeholder="${isSet ? 'saved, type a new value to replace it' : escHtml(placeholder)}"/>`;

const statusChip = (ok, okText = 'Connected', badText = 'Not set') => `<span class="chip ${ok ? 'v-strong' : 'v-text'}">${ok ? okText : badText}</span>`;

function advancedMenu() {
  return `<div class="menu-list">${ADVANCED_PAGES.map(p => `<button class="menu-item" onclick="navigate('${p.id}')">${IC[p.icon]}<span>${escHtml(p.label)}</span></button>`).join('')}</div>`;
}
async function renderAdvancedSettings(title, panel, after) {
  setTitle(title);
  setActions(`<button id="settings-save-btn" class="btn btn-primary" onclick="saveAdvanced()">Save changes</button>`);
  const el = $('content');
  el.innerHTML = loadingState();
  await loadSettings();
  if (settingsData.legacy_instagram && typeof legacyInstagramPanel === 'undefined') await loadScript('assets/legacy.js?v=43');
  el.innerHTML = panel(settingsData);
  after?.();
}
registerPage('curation', () => renderAdvancedSettings('Curation', curationPanel));
registerPage('automation', () => renderAdvancedSettings('Automation', automationPanel, () => { loadSchedulerStatus(); loadReplyLog(); }));
registerPage('system', () => renderAdvancedSettings('Installation and backup', systemPanel));

// ── Curation ─────────────────────────────────────────────────────────────────
function curationPanel(s) {
  return `
    <div class="settings-grid">
      <div class="card">
        <div class="card-hd"><h3>Store persona</h3><span class="muted">rendered into the AI curator prompt</span></div>
        <div class="form-row">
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
function systemPanel(s) {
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
      ${s.legacy_instagram ? legacyInstagramPanel(s) : ''}
      <div class="card danger">
        <div class="card-hd"><h3>Danger zone</h3></div>
        <p class="help">Permanently delete all products, scans and history of this shop. Settings are kept.</p>
        <button class="btn btn-sm btn-danger" onclick="resetDatabase()">Delete all products</button>
      </div>
    </div>`;
}

// ── Save ─────────────────────────────────────────────────────────────────────
async function saveAdvanced() {
  const saveBtn = document.getElementById('settings-save-btn');
  if (saveBtn) { saveBtn.disabled = true; saveBtn.textContent = 'Saving…'; }
  const g = id => document.getElementById(id);
  const has = id => !!g(id);
  const num = (id, d) => { const v = parseFloat(g(id)?.value); return isNaN(v) ? d : v; };
  const data = {};
  // text / numeric (only when the input exists)
  const txt = { 's-audience': 'target_audience', 's-niche': 'niche', 's-examples': 'example_products',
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
    setTimeout(renderPage, 300);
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
  try { const res = await api('/sheets/restore', 'POST', {}); toast(`Restored ${res.products || 0} products and ${res.settings || 0} settings`, 'success'); await refreshStats(); renderPage(); } catch(e) {}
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

