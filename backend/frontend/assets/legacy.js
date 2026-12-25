// Direct login and browser automation. Loaded only when the server allows it (ENABLE_LEGACY_INSTAGRAM).

function legacyInstagramPanel(s) {
  return `
      <div class="card">
        <div class="card-hd"><h3>Other connection methods</h3></div>
        ${fieldRow('Connection method', `<select id="s-ig-backend" >
            <option value="auto"    ${(s.instagram_backend||'auto')==='auto'    ? 'selected':''}>Auto — browser when on, else direct login, else official API</option>
            <option value="browser" ${s.instagram_backend==='browser' ? 'selected':''}>Browser — posts through instagram.com (no login event)</option>
            <option value="private" ${s.instagram_backend==='private' ? 'selected':''}>Direct login — no Meta account needed</option>
            <option value="graph"   ${s.instagram_backend==='graph'   ? 'selected':''}>Official API (Meta developer app)</option>
          </select>`)}

        <div class="card-sm" style="margin:10px 0 14px">
          <label class="check"><input type="checkbox" id="s-igb-enabled" ${s.ig_browser_enabled ? 'checked' : ''}/>
            <b>Use the browser backend</b> <span class="muted">— Playwright posts through instagram.com</span></label>
          <div class="help" style="margin-top:6px">
            It never signs in: the automation profile is seeded with the <span class="mono">sessionid</span> cookie above,
            so there is no login for Instagram to challenge. This is the way in when direct login is stuck on a checkpoint.
            <span class="muted">Set your Instagram language to English — the flow follows the English buttons first.</span>
          </div>
          <div class="row" style="margin-top:8px">
            <button class="btn btn-sm btn-green" onclick="igBrowserCheck(this)">Check browser session</button>
            <button class="btn btn-sm" onclick="igBrowserLoginWindow(this)" title="Open Instagram in the automation browser and sign in by hand">Open login window</button>
            <button class="btn btn-sm btn-danger-ghost" onclick="igBrowserReset()" title="Delete the automation profile">Reset profile</button>
            <label class="check" style="margin-left:6px"><input type="checkbox" id="s-igb-headed" ${s.ig_browser_headed !== false ? 'checked' : ''}/> Show the window</label>
          </div>
          <div id="igb-status" class="help" style="margin-top:6px">${igBrowserStatusLine(s.ig_browser_state)}</div>
        </div>

        <div id="ig-private-box" style="display:${(s.instagram_backend||'auto')==='graph'?'none':'block'}">
          <div class="hint ${s.ig_private_state?.status === 'ok' ? 'ok' : 'info'}" style="margin:8px 0 12px">
            <b>Direct login</b> signs in like the Instagram app — just your username &amp; password, no Meta developer account.
            It posts, reads comments &amp; DMs (checked every ${s.ig_poll_minutes || 5} min) and replies.
            <span class="muted">Unofficial: keep volumes human (the daily post cap does this). If Instagram asks to confirm the login, approve it in the app, then press “Log in now”.</span>
          </div>
          <div class="form-row">
            ${fieldRow('Instagram username', `<input type="text" id="s-igp-user" value="${escHtml(s.ig_private_username || '')}" placeholder="yourstore" autocomplete="off"/>`)}
            ${fieldRow('Instagram password', secretInput('s-igp-pass', s.ig_private_password_set, ''))}
          </div>
          <details class="adv" ${s.ig_private_state?.challenge ? 'open' : ''}>
            <summary>Instagram keeps asking to confirm? Sign in with a session cookie</summary>
            <div class="help" style="margin-bottom:8px">
              When Instagram answers with a checkpoint that has no code, hand over a session from a browser
              where you are already logged in — that skips the login step completely.<br/>
              In Chrome on this PC, open <span class="mono">instagram.com</span> (logged in) →
              <b>F12</b> → <b>Application</b> → <b>Cookies</b> → <span class="mono">https://www.instagram.com</span> →
              copy the value of <span class="mono">sessionid</span> and paste it here, then Save and press “Log in now”.
              <span class="muted">Treat it like a password. Logging out of that browser tab invalidates it.</span>
            </div>
            ${fieldRow('sessionid cookie', secretInput('s-igp-sid', s.ig_session_id_set, ''))}
          </details>
          <div class="row" style="margin-bottom:8px">
            <button class="btn btn-sm btn-green" onclick="igPrivateLogin(this)">Log in now</button>
            <input type="text" id="s-igp-code" placeholder="verification code (only if asked)" style="max-width:220px"/>
            <button class="btn btn-sm" onclick="igPrivatePoll(this)" title="Read comments & DMs right now">Check messages now</button>
            <button class="btn btn-sm btn-danger-ghost" onclick="igPrivateReset()" title="Forget the saved session">Reset session</button>
          </div>
          <div id="igp-status" class="help">${igPrivateStatusLine(s.ig_private_state)}</div>
          <details class="adv"><summary>Advanced — device &amp; safety</summary>
            <div class="help" style="margin-bottom:8px">Defaults are tuned for a Georgian phone posting a couple of times a day. Change these only if you know why.</div>
            <div class="form-row">
              ${fieldRow('Country', `<input type="text" id="s-ig-country" value="${escHtml(s.ig_country || 'GE')}" maxlength="2" class="mono"/>`)}
              ${fieldRow('Phone code', `<input type="number" id="s-ig-cc" value="${s.ig_country_code ?? 995}"/>`)}
            </div>
            <div class="form-row">
              ${fieldRow('Locale', `<input type="text" id="s-ig-locale" value="${escHtml(s.ig_locale || 'ka_GE')}" class="mono"/>`)}
              ${fieldRow('Timezone offset (seconds)', `<input type="number" id="s-ig-tzoff" value="${s.ig_timezone_offset ?? 14400}"/>`, 'UTC+4 = 14400 (Tbilisi).')}
            </div>
            ${fieldRow('Proxy <span class="muted">(optional residential)</span>', `<input type="text" id="s-ig-proxy" value="${escHtml(s.ig_proxy || '')}" placeholder="http://user:pass@host:port" class="mono"/>`, 'A residential proxy in Georgia further lowers block risk. Leave empty to use this PC.')}
            <div class="form-row">
              ${fieldRow('Delay between actions (s)', `<div class="row"><input type="number" step="0.5" id="s-ig-dmin" value="${s.ig_delay_min ?? 1.5}" style="flex:1"/><span class="muted">–</span><input type="number" step="0.5" id="s-ig-dmax" value="${s.ig_delay_max ?? 4}" style="flex:1"/></div>`)}
              ${fieldRow('Poll every (min)', `<input type="number" id="s-ig-poll" value="${s.ig_poll_minutes ?? 5}" min="2"/>`)}
            </div>
            <div class="form-row">
              ${fieldRow('Quiet hours', `<div class="row"><input type="number" id="s-ig-qstart" value="${s.ig_quiet_start ?? 1}" min="0" max="23" style="flex:1"/><span class="muted">to</span><input type="number" id="s-ig-qend" value="${s.ig_quiet_end ?? 7}" min="0" max="23" style="flex:1"/></div>`, 'No posts or polling during these local hours.')}
              ${fieldRow('Post time jitter (min)', `<input type="number" id="s-ig-jitter" value="${s.ig_post_jitter_min ?? 20}" min="0" max="120"/>`, 'Randomizes each scheduled post so it never fires at exactly HH:MM:00.')}
            </div>
          </details>
        </div>
        <div id="ig-graph-box" style="margin-top:10px;border-top:1px solid var(--b1);padding-top:10px">
          ${fieldRow('Access token', secretInput('s-ig-token', false, 'EAAB…'))}
          ${fieldRow('Business account ID', `<input type="text" id="s-ig-user-id" class="mono" inputmode="numeric" placeholder="17841400000000000"/>`)}
          <button class="btn btn-sm" onclick="igSaveToken(this)">Use this token</button>
        </div>
      </div>`;
}
async function igSaveToken(btn) {
  btn.disabled = true;
  try {
    await api('/instagram/token', 'POST', { access_token: document.getElementById('s-ig-token').value, ig_user_id: document.getElementById('s-ig-user-id').value });
    toast('Token saved', 'success'); renderSettings(currentTab);
  } catch(e) {} finally { btn.disabled = false; }
}

function igBrowserStatusLine(st) {
  if (!st) return 'Not checked yet — tick the box, Save, then “Check browser session”.';
  if (st.status === 'ok') return `✓ Browser session live${st.username ? ` as @${escHtml(st.username)}` : ''}${st.last_post_at ? ` · last post ${relTime(st.last_post_at)}` : ''}`;
  if (st.status === 'needs_login') return `⚠ ${escHtml(st.error || 'The automation browser is not signed in')} — paste a fresh sessionid above and press “Check browser session”.`;
  if (st.error) return `✗ ${escHtml(st.error)}`;
  return st.profile_saved ? 'Profile saved — press “Check browser session”.' : 'Not checked yet — tick the box, Save, then “Check browser session”.';
}
async function igBrowserCheck(btn) {
  if (btn) { btn.disabled = true; btn.textContent = 'Opening browser…'; }
  const el = document.getElementById('igb-status');
  try {
    // persist the cookie + toggles first so the backend uses what is on screen
    const body = { ig_browser_enabled: !!document.getElementById('s-igb-enabled')?.checked,
                   ig_browser_headed:  !!document.getElementById('s-igb-headed')?.checked };
    const sid = document.getElementById('s-igp-sid')?.value?.trim();
    if (sid) body.ig_session_id = sid;
    await api('/settings', 'PATCH', body);
    const r = await api('/instagram/browser/check', 'POST');
    if (el) { el.className = 'help ' + (r.ok ? 'ok-txt' : 'err-txt'); el.innerHTML = igBrowserStatusLine(r.state); }
    if (r.ok) { toast('Instagram browser session live', 'success'); refreshStats(); }
    else toast(r.error || 'Not signed in', 'error');
  } catch(e) {
    if (el) { el.className = 'help err-txt'; el.textContent = `✗ ${e.message || 'Check failed'}`; }
  } finally { if (btn) { btn.disabled = false; btn.textContent = 'Check browser session'; } }
}
async function igBrowserLoginWindow(btn) {
  if (btn) { btn.disabled = true; btn.textContent = 'Opening…'; }
  const el = document.getElementById('igb-status');
  try {
    await api('/settings', 'PATCH', { ig_browser_enabled: true, ig_browser_headed: true });
    await api('/instagram/browser/login-window', 'POST');
    if (el) { el.className = 'help'; el.textContent = 'A browser window opened — sign in to Instagram there, then press “Check browser session”.'; }
    toast('Sign in inside the browser window that opened', 'success');
  } catch(e) {
    if (el) { el.className = 'help err-txt'; el.textContent = `✗ ${e.message || 'Could not open the browser'}`; }
  } finally { if (btn) { btn.disabled = false; btn.textContent = 'Open login window'; } }
}
async function igBrowserReset() {
  if (!confirm('Delete the automation browser profile? It will be re-seeded from the sessionid cookie.')) return;
  try { const r = await api('/instagram/browser/reset', 'POST');
    const el = document.getElementById('igb-status');
    if (el) el.innerHTML = igBrowserStatusLine(r.state);
    toast('Browser profile cleared', 'success');
  } catch(e) { toast(e.message || 'Reset failed', 'error'); }
}
function igPrivateStatusLine(st) {
  if (!st) return 'Not logged in yet — save the credentials, then “Log in now”.';
  if (st.status === 'ok') {
    let extra = '';
    if (st.last_poll_at) extra += ` · last checked ${relTime(st.last_poll_at)}`;
    if (st.post_block_until && new Date(st.post_block_until) > new Date()) extra += ` · ⚠ posting paused until ${fmtDate(st.post_block_until)}`;
    else if (st.backoff_until && new Date(st.backoff_until) > new Date()) extra += ` · cooling down until ${fmtDate(st.backoff_until)}`;
    return `✓ Logged in as @${escHtml(st.username)}${extra}`;
  }
  if (st.challenge) {
    const native = /native challenge|not handled by challenge_code_handler/i.test(st.error || '');
    return native
      ? `⚠ Instagram is blocking this login with a checkpoint that has no code to enter. Use <b>“Sign in with a session cookie”</b> above — paste the <span class="mono">sessionid</span> from a browser where you are already logged in. <span class="muted">${escHtml(st.error || '')}</span>`
      : `⚠ Instagram wants to confirm this login — approve it in the Instagram app (or enter the emailed/SMS code above), then press “Log in now”. <span class="muted">${escHtml(st.error || '')}</span>`;
  }
  if (st.error) return `✗ ${escHtml(st.error)}`;
  return 'Not logged in yet — save the credentials, then “Log in now”.';
}

async function igPrivateLogin(btn) {
  if (btn) { btn.disabled = true; btn.textContent = 'Logging in…'; }
  const el = document.getElementById('igp-status');
  try {
    // save typed credentials first so the backend has them
    const u = document.getElementById('s-igp-user')?.value?.trim();
    const p = document.getElementById('s-igp-pass')?.value?.trim();
    const sid = document.getElementById('s-igp-sid')?.value?.trim();
    const body = {};
    if (u) body.ig_private_username = u;
    if (p) body.ig_private_password = p;
    if (sid) body.ig_session_id = sid;
    if (Object.keys(body).length) await api('/settings', 'PATCH', body);
    const code = document.getElementById('s-igp-code')?.value?.trim() || null;
    const r = await api('/instagram/private/login', 'POST', { verification_code: code });
    if (el) { el.className = 'help ok-txt'; el.textContent = `✓ Logged in as @${r.state.username}`; }
    toast('Instagram connected (direct login)', 'success');
    refreshStats();
  } catch(e) {
    if (el) {
      const msg = e.message || 'Login failed';
      const native = /native challenge|not handled by challenge_code_handler/i.test(msg);
      el.className = 'help err-txt';
      el.textContent = native
        ? `✗ ${msg} — this checkpoint has no code: paste the sessionid cookie in the section above and press “Log in now” again.`
        : `✗ ${msg} — if Instagram asked to confirm, approve it in the app or enter the code, then retry.`;
    }
  } finally { if (btn) { btn.disabled = false; btn.textContent = 'Log in now'; } }
}
async function igPrivatePoll(btn) {
  if (btn) { btn.disabled = true; btn.textContent = 'Checking…'; }
  try {
    const r = await api('/instagram/private/poll', 'POST', {});
    const s2 = r.stats || {};
    toast(r.ok ? `Checked: ${s2.new || 0} new message${(s2.new||0)===1?'':'s'} (${s2.comments_seen||0} comments, ${s2.dms_seen||0} DMs seen)` : `Problem: ${s2.error || 'unknown'}`, r.ok ? 'success' : 'error', 5000);
    refreshStats();
  } catch(e) {
  } finally { if (btn) { btn.disabled = false; btn.textContent = 'Check messages now'; } }
}
async function igPrivateReset() {
  try { await api('/instagram/private/reset', 'POST', {}); toast('Session cleared — log in again when ready', 'info'); renderSettings(currentTab); } catch(e) {}
}
