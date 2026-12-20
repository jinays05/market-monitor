# Market Monitor

Auto-refreshing US + India market dashboard (regime, breadth, indexes, leading groups, Stocks-in-Play, Confirmed-EP tracker, watchlist charts).

## Rules (Jinay)
- **SIP (Stocks in Play)** is the daily report; nothing is called EP on scan day.
  - US: gap ≥10%, price >$5, premarket dollar volume ≥$1M (9:00am ET scan).
  - India: move ≥5%, price >₹50, no volume check (9:20am IST scan).
  - Both: strict 6+ month down/sideways base (126-session return ≤+10%, pre-catalyst
    close ≤15% above 126-session median) and an identifiable catalyst headline in
    the trigger window — no catalyst, no SIP (screened out, kept in archive).
- **Confirmed EP** only after 5 good sessions (closes following 10/20-day MAs,
  supporting volume, consolidating then resuming) within 10 sessions; then tracked
  until the first close below the 20-day EMA. Unconfirmed SIPs expire at day 10;
  a close below pre-catalyst is Failed. Archive keeps failures with +1/+5/+20
  outcomes vs trigger close.
- **Regime:** PRESS / SELECTIVE / DEFEND, backdrop context only. Market breadth =
  verdict + one bullet reading the last-5-session bars, plus 5-day bar charts.
- **Leading groups** ranked by 5-day %; drivers ranked by contribution to the
  group's move (dollar-volume weight proxy × stock 5-day %), positive only,
  ADR >5% US / >2% India. Groups are collapsible (name + 5d % when collapsed).
- No buy/sell signals and no per-stock daily commentary: trigger + catalyst
  (why it matters) + factual stats/grade + chart only. Extending/Holding/Fading
  are internal lifecycle inputs, not displayed.
- India watchlist (exempt from SIP/EP lifecycle): AJANTPHARM, IPCALAB, MOTILALOFS,
  FEDERALBNK, KALYANKJIL, APARINDS, LTTS, NAVINFLUOR.

## Refresh schedule (Mon–Fri, GitHub Actions)
| Market | SIP scan | Midday | After close |
| --- | --- | --- | --- |
| US | 09:00 ET | 12:30 ET | 16:45 ET |
| India | 09:20 IST | 12:30 IST | 16:15 IST |

## Deploy
1. Push this folder to a GitHub repo. 2. Settings → Pages → Deploy from branch `main`, folder `/docs`.
2. Actions → "Refresh dashboard" → Run workflow (market `US`, phase `close`) to seed the first data.

## Local
    pip install -r requirements.txt
    python pipeline.py --market ALL --phase close      # real data (needs internet)
    python pipeline.py --market ALL --phase pre --demo # synthetic, offline
    python build.py && open docs/index.html
    python -m unittest discover -s tests               # rule tests
