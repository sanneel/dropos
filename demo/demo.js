/* The static demo: answers every /api call from fixtures.json, so the real pages run with no server.
   Nothing is saved. Loaded before core.js by demo/build.sh. */
(function () {
  const realFetch = window.fetch.bind(window);
  const recorded = realFetch('/fixtures.json').then(r => r.json());
  localStorage.setItem('dropos_admin_token', 'demo');

  const json = (data, status = 200) => new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });

  // Recorded times move with the calendar, or every chat would be closed after a day
  const moved = recorded.then(all => {
    const newest = Math.max(...all['/api/inbox/conversations?show=all'].items.map(c => Date.parse(c.last_message_at)));
    const shift = Date.now() - 300000 - newest, yesterday = new Date(Date.now() - 86400000).toLocaleDateString('sv');
    const days = all['/api/overview'].sales.days, dayShift = Date.parse(yesterday) - Date.parse(days[6].day);
    days.forEach(d => { d.day = new Date(Date.parse(d.day) + dayShift).toISOString().slice(0, 10); });
    return JSON.parse(JSON.stringify(all), (_, v) => typeof v === 'string' && /^\d{4}-\d\d-\d\dT\d\d:\d\d/.test(v) ? new Date(Date.parse(v) + shift).toISOString() : v);
  });

  window.fetch = async function (input, opts = {}) {
    const url = new URL(typeof input === 'string' ? input : input.url, location.origin);
    if (url.origin !== location.origin || !url.pathname.startsWith('/api/')) return realFetch(input, opts);
    const all = await moved, path = url.pathname + url.search;
    const answer = all[path] ?? all[url.pathname] ?? all[url.pathname.replace(/\/(send|draft|draft\/send|product|order)$/, '')];
    if ((opts.method || 'GET').toUpperCase() === 'GET') return answer ? json(answer) : json({ detail: 'Not found' }, 404);
    if (url.pathname === '/api/settings') return json({ ok: true });
    if (url.pathname.startsWith('/api/inbox/') && answer) return json(answer);
    return json({ detail: 'This is a demo' }, 409);
  };
})();
