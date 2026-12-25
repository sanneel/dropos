/* Posts: what is on Instagram. */

async function renderPosts() {
  setTitle(t('nav.posts')); setActions('');
  $('content').innerHTML = loadingState();
  const { products } = await api('/products?stage=LIVE&limit=200&sort=created');
  $('content').innerHTML = products.length ? products.map(p => `<div class="pick"><img src="${imageUrl(firstImage(p))}" alt=""/><span><b>${escHtml(p.product_name || p.title_translated)}</b><br/>${money(p.sell_price_eur)}</span></div>`).join('') : emptyState(IC.posts, t('posts.empty'));
}
registerPage('posts', renderPosts);
