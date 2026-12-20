# Market Monitor

Auto-refreshing US + India market dashboard (regime, breadth, indexes, leading groups, Stocks-in-Play, Confirmed-EP tracker, watchlist charts).

## Refresh schedule (Mon–Fri, GitHub Actions)
| Market | Pre | Midday | After close |
|---|---|---|---|
| US | 08:30 ET | 12:30 ET | 16:45 ET |
| India | 08:30 IST | 12:30 IST | 16:15 IST |

## Deploy
1. Push this folder to a GitHub repo. 2. Settings → Pages → Deploy from branch `main`, folder `/docs`.
3. Actions → "Refresh dashboard" → Run workflow (market `US`, phase `close`) to seed the first data.

## Local
    pip install -r requirements.txt
    python pipeline.py --market ALL --phase close      # real data (needs internet)
    python pipeline.py --market ALL --phase pre --demo # synthetic, offline
    python build.py && open docs/index.html
