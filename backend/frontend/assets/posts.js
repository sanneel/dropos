/* Posts: what waits, what is on Instagram, what failed. */

function newPostButton() { return `<button class="btn btn-primary" onclick="newPost()" aria-label="${t('new_post')}">${IC.plus}<span>${t('new_post')}</span></button>`; }

async function renderPosts() {
  setTitle(t('nav.posts'));
  setActions(newPostButton());
  $('content').innerHTML = loadingState();
  await loadPosts();
}
async function loadPosts() {
  const { items } = await api('/posts', 'GET', null, { quiet: true });
  if (currentPage !== 'posts') return;
  const open = items.filter(p => p.status !== 'posted').sort((a, b) => a.scheduled_at < b.scheduled_at ? -1 : 1), out = items.filter(p => p.status === 'posted');
  $('content').innerHTML = items.length ? `<div class="narrow">${open.length ? `<section class="card posts">${open.map(_post).join('')}</section>` : ''}${out.length ? `<section class="card posts">${out.map(_post).join('')}</section>` : ''}</div>`
    : emptyState(IC.photo, t('posts.empty'));
}
function _post(p) {
  const line = {
    scheduled: () => fmtDate(p.scheduled_at), posting: () => t('posts.posting'), posted: () => fmtDate(p.posted_at),
    failed: () => `<span class="err-txt">${t(`posts.error.${p.error}`)}${p.error === 'refused' && p.detail ? ` ${escHtml(p.detail)}` : ''}</span>`,
  }[p.status]();
  const actions = {
    scheduled: `<button class="btn" onclick="postNow(this, ${p.id})">${t('cook.post_now')}</button><button class="btn btn-ghost" onclick="cancelPost(this, ${p.id})">${t('cancel')}</button>`,
    posting: '', posted: /\/mock_/.test(p.url) || !p.url ? '' : `<a class="btn" href="${escHtml(safeUrl(p.url))}" target="_blank" rel="noopener noreferrer">Instagram</a>`,
    failed: `<button class="btn" onclick="postNow(this, ${p.id})">${t('retry')}</button><button class="btn btn-ghost" onclick="cancelPost(this, ${p.id})">${t('cook.remove')}</button>`,
  }[p.status];
  return `<div class="post">${productPhoto(p.image)}
    <div><b>${escHtml(p.title || 'Instagram')}</b><span>${line}</span></div><div class="acts">${actions}</div></div>`;
}
async function postNow(btn, id) {
  try { await withBusy(btn, () => api(`/posts/${id}/now`, 'POST', {})); toast(t('posts.posting')); await loadPosts(); watchPost(id); } catch(e) {}
}
async function cancelPost(btn, id) {
  try { await withBusy(btn, () => api(`/posts/${id}`, 'DELETE')); await loadPosts(); } catch(e) {}
}
// Says how it ended, wherever the owner is by then
async function watchPost(id) {
  for (let i = 0; i < 60; i++) {
    await new Promise(ok => setTimeout(ok, 2000));
    let p;
    try { p = await api(`/posts/${id}`, 'GET', null, { quiet: true }); } catch(e) { return; }
    if (p.status === 'scheduled' || p.status === 'posting') continue;
    if (p.status === 'posted') toast(t('posts.posted')); else toast(t(`posts.error.${p.error}`), 'error', 6000);
    if (currentPage === 'posts') loadPosts().catch(() => {});
    if (cookTab()) loadCook(true).catch(() => {});
    return;
  }
}
registerPage('posts', renderPosts);
