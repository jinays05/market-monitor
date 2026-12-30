/* Leading groups panel for Market Monitor (US and India).
   template.html loads data/leading_groups.json and calls LeadingGroups.draw(box, data, market, tools).
   tools = the page's own { tk: ticker with tick box, mini: candle chart, px: price format }. */
(() => {
  const css = `#leading-groups .lg{background:var(--card,#fff);color:var(--txt,#1b242d);border:1px solid var(--line,#d8dfe6);border-radius:12px;padding:14px;margin:12px 0;font-size:14px}
#leading-groups h2{font-size:16px;margin:0}
#leading-groups p{margin:6px 0;color:var(--mut,#5d6c79);font-size:13px}#leading-groups p.old{color:var(--warn,#a87400);font-weight:600}
#leading-groups .lg-s{overflow-x:auto}#leading-groups table{width:100%;color:inherit;font-size:inherit;border-collapse:collapse;font-variant-numeric:tabular-nums}
#leading-groups th{font-size:12px;color:var(--mut,#5d6c79);text-align:right;font-weight:600;cursor:default;position:static;background:none}#leading-groups td{text-align:right;color:inherit;vertical-align:top;position:static}
#leading-groups th,#leading-groups td{padding:8px 6px;border-bottom:1px solid var(--line,#d8dfe6)}#leading-groups :is(th,td):first-child{text-align:left}
#leading-groups td.top{font-weight:700;background:color-mix(in srgb,var(--up,#2e8b4a) 18%,transparent)}
#leading-groups .t{font-size:11px;border-radius:5px;padding:1px 6px;margin-left:6px;color:inherit;background:var(--line,#e9eef3);white-space:nowrap}#leading-groups .lg-g td{border-bottom:0;padding-bottom:4px}#leading-groups .lg-c{display:grid;gap:12px;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));padding-bottom:6px}#leading-groups .lc{min-width:0}@media(max-width:600px){#leading-groups .lg-c{grid-template-columns:1fr 1fr}}#leading-groups small{color:var(--mut,#5d6c79);display:block}
#leading-groups details{color:var(--mut,#5d6c79);font-size:13px;margin:8px 0}#leading-groups summary{cursor:pointer}#leading-groups details table{color:var(--txt,#1b242d);margin-top:6px}#leading-groups details td{padding:4px 6px}`;
  const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids.filter(k => k != null)); return e; };
  const pct = v => v == null ? '–' : (v > 0 ? '+' : '') + v.toFixed(1) + '%';
  const ST = { sip: 'SIP', confirmed: 'EP', watchlist: 'watchlist' };
  let styled;
  const draw = (box, data, mk, tools) => {
    if (!styled) { document.head.append(el('style', { textContent: css })); styled = 1; }
    const d = data?.markets?.[mk];
    if (!d) return box.replaceChildren(el('div', { className: 'lg' }, el('h2', { textContent: 'Leading groups' }), el('p', { textContent: data === undefined ? 'Loading…' : 'Could not load the group rankings.' })));
    box.replaceChildren(...(d.themes ? [section(d.themes, tools, true)] : []), section(d, tools));
  };
  const section = (d, { tk, mini, px }, theme) => {
    const n = d.top_n, nse = d.source === 'NSE', age = (Date.now() - Date.parse(d.session + 'T21:00:00Z')) / 864e5;
    const card = s => {
      const e = el('div', { className: 'lc', title: `${pct(s.hi)} from its ${nse ? '6-month' : '1-year'} closing high` });
      e.innerHTML = `<div class="row sm">${tk(s.s)}${s.px == null ? '' : `<span class="mut">${px(s.px)}</span>`}</div>${s.spark ? mini(s.spark, true) : ''}`;
      e.append(el('small', { textContent: `1M ${pct(s.m1)} · 3M ${pct(s.m3)}` }), s.e10 == null ? '' : el('small', { textContent: `vs EMA 10/20/50: ${pct(s.e10)} / ${pct(s.e20)} / ${pct(s.e50)}` }));
      return e;
    };
    const row = g => [el('tr', { className: 'lg-g' },
      el('td', {}, g.name, g.new ? el('span', { className: 't', textContent: 'New' }) : null, g.cooling ? el('span', { className: 't', textContent: 'Cooling' }) : null,
        el('small', { textContent: nse ? `3 months vs ${d.bench.name}: ${pct(g.m3 - d.bench.m3).replace('%', ' pts')}` : `${g.n} stocks, ${g.above50}% above 50-day` }),
        nse && g.mine.length ? el('small', { textContent: 'On your lists: ' + g.mine.map(x => `${x.s} (${ST[x.status] || x.status})`).join(', ') }) : null),
      ...['m1', 'm3', 'm6'].map(k => el('td', { className: g['r_' + k] <= n ? 'top' : '', textContent: pct(g[k]), title: `Rank ${g['r_' + k]} of ${d.total}` })),
      el('td', { textContent: pct(g.w1) })),
      el('tr', {}, el('td', { colSpan: 5 }, g.stocks.length ? el('div', { className: 'lg-c' }, ...g.stocks.map(card)) : el('small', { textContent: 'No stock here is near its high.' })))];
    const ret = k => (a, b) => b[k] - a[k];
    return el('div', { className: 'lg' }, ...[
      el('h2', { textContent: `Leading ${theme ? 'themes' : 'groups'} (1, 3 and 6 months)` }),
      el('p', { textContent: `Top ${n} of ${d.total} ${theme ? 'themes' : 'industries'} in at least ${d.min_lists} of three periods. ` + (nse ? 'Returns are NSE sector indices; stock returns are adjusted for splits and bonuses.' : `Returns are the median stock in each ${theme ? 'theme. Themes are hand-picked lists, and a stock can be in more than one.' : 'group.'}`) + ' Stocks shown are the strongest over 3 months within 15% of their high. Tick a stock to add it to the list below, or click its name for the full chart.' }),
      el('div', { className: 'lg-s' }, el('table', { className: 'ns' }, el('thead', {}, el('tr', {}, ...[theme ? 'Theme' : 'Group', '1 month', '3 months', '6 months', '1 week'].map(t => el('th', { textContent: t })))),
        el('tbody', {}, ...(d.leaders.length ? d.leaders.flatMap(row) : [el('tr', {}, el('td', { colSpan: 5, textContent: `No ${theme ? 'theme' : 'group'} qualifies. Leadership is scattered.` }))])))),
      theme && d.all ? el('details', {}, el('summary', { textContent: `All ${d.total} themes, by 3-month return` }), el('table', { className: 'ns' }, el('tbody', {}, ...[['Theme', '1 month', '3 months', '6 months', '1 week']].map(h => el('tr', {}, ...h.map(t => el('th', { textContent: t })))),
        ...[...d.all].sort(ret('m3')).map(g => el('tr', {}, el('td', { textContent: `${g.name} (${g.n})` }), ...['m1', 'm3', 'm6', 'w1'].map(k => el('td', { textContent: pct(g[k]) }))))))) : null,
      d.emerging.length ? el('p', { textContent: 'Strong this month only: ' + d.emerging.join(', ') }) : null,
      d.dropped.length ? el('p', { textContent: 'Dropped out since the last session: ' + d.dropped.join(', ') }) : null,
      el('p', { className: age > 5 ? 'old' : '', textContent: (age > 5 ? 'Out of date. ' : '') + (nse ? `Session ${d.session}. Data: NSE, for information only.` : `Session ${d.session}, ${d.stocks_used} stocks. Prices: Yahoo Finance.`) })].filter(Boolean));
  };
  window.LeadingGroups = { draw };
})();
