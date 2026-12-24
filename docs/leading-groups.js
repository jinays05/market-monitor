/* Leading groups panel for Market Monitor (US and India).
   template.html loads data/leading_groups.json and calls LeadingGroups.draw(box, data, market). */
(() => {
  const css = `#leading-groups{background:var(--card,#fff);color:var(--txt,#1b242d);border:1px solid var(--line,#d8dfe6);border-radius:12px;padding:14px;margin:12px 0;font-size:14px}
#leading-groups h2{font-size:16px;margin:0}
#leading-groups p{margin:6px 0;color:var(--mut,#5d6c79);font-size:13px}#leading-groups p.old{color:var(--warn,#a87400);font-weight:600}
#leading-groups .lg-s{overflow-x:auto}#leading-groups table{width:100%;color:inherit;font-size:inherit;border-collapse:collapse;font-variant-numeric:tabular-nums}
#leading-groups th{font-size:12px;color:var(--mut,#5d6c79);text-align:right;font-weight:600;cursor:default;position:static;background:none}#leading-groups td{text-align:right;color:inherit;vertical-align:top;position:static}
#leading-groups th,#leading-groups td{padding:8px 6px;border-bottom:1px solid var(--line,#d8dfe6)}#leading-groups :is(th,td):first-child,#leading-groups :is(th,td):last-child{text-align:left}
#leading-groups td.top{font-weight:700;background:color-mix(in srgb,var(--up,#2e8b4a) 18%,transparent)}#leading-groups a{color:var(--acc,#1f6fb5);margin-right:9px;white-space:nowrap}
#leading-groups .t{font-size:11px;border-radius:5px;padding:1px 6px;margin-left:6px;color:inherit;background:var(--line,#e9eef3);white-space:nowrap}#leading-groups .lg-k{white-space:nowrap;font-size:13px;line-height:1.7}#leading-groups .lg-k span{color:var(--mut,#5d6c79)}#leading-groups small{color:var(--mut,#5d6c79);display:block}`;
  const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids.filter(k => k != null)); return e; };
  const pct = v => v == null ? '–' : (v > 0 ? '+' : '') + v.toFixed(1) + '%';
  const tv = (mk, s) => 'https://www.tradingview.com/chart/?symbol=' + encodeURIComponent(mk === 'IN' ? 'NSE:' + s.replace(/[&-]/g, '_') : s.replace(/-/g, '.'));
  const ST = { sip: 'SIP', confirmed: 'EP', watchlist: 'watchlist' };
  let styled;
  const draw = (box, data, mk) => {
    if (!styled) { document.head.append(el('style', { textContent: css })); styled = 1; }
    const d = data?.markets?.[mk];
    if (!d) return box.replaceChildren(el('h2', { textContent: 'Leading groups' }), el('p', { textContent: data === undefined ? 'Loading…' : 'Could not load the group rankings.' }));
    const n = d.top_n, nse = d.source === 'NSE', age = (Date.now() - Date.parse(d.session + 'T21:00:00Z')) / 864e5;
    const link = s => el('a', { href: tv(mk, s.s), target: '_blank', rel: 'noopener', textContent: s.s, title: `3 months ${pct(s.m3)}, ${pct(s.hi)} from its ${nse ? '6-month' : '1-year'} closing high` });
    const row = g => el('tr', {},
      el('td', {}, g.name, g.new ? el('span', { className: 't', textContent: 'New' }) : null, g.cooling ? el('span', { className: 't', textContent: 'Cooling' }) : null,
        el('small', { textContent: nse ? `3 months vs ${d.bench.name}: ${pct(g.m3 - d.bench.m3).replace('%', ' pts')}` : `${g.n} stocks, ${g.above50}% above 50-day` }),
        nse && g.mine.length ? el('small', { textContent: 'On your lists: ' + g.mine.map(x => `${x.s} (${ST[x.status] || x.status})`).join(', ') }) : null),
      ...['m1', 'm3', 'm6'].map(k => el('td', { className: g['r_' + k] <= n ? 'top' : '', textContent: pct(g[k]), title: `Rank ${g['r_' + k]} of ${d.total}` })),
      el('td', { textContent: pct(g.w1) }),
      el('td', {}, ...(!g.stocks.length ? ['–'] : nse
        ? g.stocks.map(s => el('div', { className: 'lg-k' }, link(s), el('span', { textContent: `1M ${pct(s.m1)}, 3M ${pct(s.m3)}, vs 10/20/50 EMA ${pct(s.e10)} / ${pct(s.e20)} / ${pct(s.e50)}` })))
        : g.stocks.map(link))));
    box.replaceChildren(...[
      el('h2', { textContent: 'Leading groups (1, 3 and 6 months)' }),
      el('p', { textContent: `Top ${n} of ${d.total} industries in at least ${d.min_lists} of three periods. ` + (nse ? 'Returns are NSE sector indices; stock returns are adjusted for splits and bonuses.' : 'Returns are the median stock in each group.') }),
      el('div', { className: 'lg-s' }, el('table', { className: 'ns' }, el('thead', {}, el('tr', {}, ...['Group', '1 month', '3 months', '6 months', '1 week', 'Strongest near highs'].map(t => el('th', { textContent: t })))),
        el('tbody', {}, ...(d.leaders.length ? d.leaders.map(row) : [el('tr', {}, el('td', { colSpan: 6, textContent: 'No group qualifies. Leadership is scattered.' }))])))),
      d.emerging.length ? el('p', { textContent: 'Strong this month only: ' + d.emerging.join(', ') }) : null,
      d.dropped.length ? el('p', { textContent: 'Dropped out since the last session: ' + d.dropped.join(', ') }) : null,
      el('p', { className: age > 5 ? 'old' : '', textContent: (age > 5 ? 'Out of date. ' : '') + (nse ? `Session ${d.session}. Data: NSE, for information only.` : `Session ${d.session}, ${d.stocks_used} stocks. Prices: Yahoo Finance.`) })].filter(Boolean));
  };
  window.LeadingGroups = { draw };
})();
