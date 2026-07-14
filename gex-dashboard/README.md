# NIFTY 50 Gamma Exposure (GEX) Dashboard

A live dashboard that polls the DhanHQ v2 Option Chain API for NIFTY 50,
computes dealer gamma exposure (GEX) per strike, and derives a flow signal
that flags whether ATM/OTM option prices are set up to **pin (do nothing)**,
**rally**, or **crash** based on the *rate of change* of gamma exposure and
spot.

## How it works

1. `backend/dhan_client.py` calls Dhan's `/v2/optionchain` and
   `/v2/optionchain/expirylist` endpoints (NIFTY = `UnderlyingScrip 13`,
   `UnderlyingSeg IDX_I`). Dhan returns per-strike greeks (including gamma)
   directly, so no local Black-Scholes pricing is needed for live data.
2. `backend/gex_engine.py` computes, per strike:
   `GEX = gamma * OI * lot_size * spot^2 * 0.01`, separately for calls and
   puts (SqueezeMetrics/SpotGamma-style convention: dealers assumed long
   calls / short puts). Net GEX is summed across strikes; the **gamma flip**
   level is the strike where cumulative GEX crosses zero.
3. `backend/poller.py` polls on a timer (default every 5s, Dhan rate-limits
   this endpoint family to 1 req/3s) and feeds each snapshot into a
   `FlowTracker`, which keeps a rolling window and computes the *slope* of
   net GEX and spot -- this is the "second-order flow" the dashboard is
   built around: GEX is already d²V/dS², so tracking how fast it's changing
   tells you whether dealer hedging pressure is building or easing right now.
4. The signal logic (also in `gex_engine.py`):
   - **Positive GEX, stable/rising** -> `PIN / DO NOTHING` (dealers dampen
     moves, premiums bleed on theta).
   - **Positive GEX, falling** -> `GAMMA CUSHION THINNING` (range about to
     widen).
   - **Negative GEX, falling, spot down + put-side GEX dominant near the
     money** -> `CRASH RISK ELEVATED`.
   - **Negative GEX, falling, spot up + call-side GEX dominant near the
     money** -> `RALLY / SQUEEZE RISK`.
   - **Spot crosses the gamma flip level** -> `GAMMA FLIP CROSSED` (regime
     change in progress).
   - This is a heuristic built on open interest + greeks, not a guarantee of
     actual dealer positioning. Treat it as one input, not a trade signal on
     its own.
5. `backend/main.py` (FastAPI) serves `/api/gex/latest`, `/api/gex/history`,
   `/api/health`, and the static dashboard in `frontend/`.
6. `frontend/` is a dependency-free HTML/JS/SVG dashboard that polls those
   endpoints every 4s: a diverging call/put GEX-by-strike bar chart, a net
   GEX time series, a spot-vs-gamma-flip time series, a strike table, and a
   signal banner.

## Setup

```bash
cd gex-dashboard
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Edit `.env`:

- To try it immediately with **no Dhan credentials**, leave
  `USE_MOCK_DATA=true` -- it runs against a synthetic option chain (random
  walk spot + OI churn) so you can see the dashboard and signal behave.
- To go **live**, set `DHAN_CLIENT_ID` and `DHAN_ACCESS_TOKEN` (from your
  Dhan account, Trading APIs section), set `USE_MOCK_DATA=false`, and check
  `NIFTY_LOT_SIZE` matches the current NSE-mandated lot size.

### Running unattended (auto-refreshing token)

A manually generated Dhan token expires every 24h, which defeats the point
of a "live" dashboard unless someone re-pastes it daily. Set
`DHAN_USE_TOTP_AUTH=true` plus `DHAN_PIN` and `DHAN_TOTP_SECRET` instead
(`DHAN_ACCESS_TOKEN` is then ignored) -- `backend/dhan_auth.py` mints a
fresh token via Dhan's TOTP auth endpoint and proactively renews it a few
hours before expiry, so the server can run for days without anyone
touching it.

One-time setup on web.dhan.co: Profile > DhanHQ Trading APIs > Setup TOTP >
confirm via OTP > scan the QR code in an authenticator app and also copy
the underlying base32 secret into `DHAN_TOTP_SECRET`.

`DHAN_PIN` + `DHAN_TOTP_SECRET` together are equivalent to your trading
password. Treat `.env` like a credential vault (it's gitignored; also run
`chmod 600 .env`), and use your host's real secrets manager instead of a
plain `.env` file if you deploy this to a cloud service.

Run it:

```bash
uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

Open `http://localhost:8000`.

## Deploying to Railway

This repo includes `railway.json` (start command + health check) and
`.python-version` so Railway's Nixpacks builder picks it up automatically.
Because the app lives in the `gex-dashboard/` subdirectory of this repo,
not the repo root, you need to point Railway at that subdirectory:

1. On [railway.app](https://railway.app), **New Project > Deploy from GitHub
   repo**, pick this repo, and authorize Railway if prompted.
2. Once the service is created, open its **Settings** tab and set
   **Root Directory** to `gex-dashboard`. Redeploy if it already tried to
   build from the repo root.
3. Still in Settings, under **Networking**, click **Generate Domain** to get
   a public `https://<something>.up.railway.app` URL.
4. Go to the **Variables** tab and add (values from your Dhan account and
   the steps above):
   - `USE_MOCK_DATA=false`
   - `DHAN_CLIENT_ID=...`
   - `DHAN_USE_TOTP_AUTH=true`
   - `DHAN_PIN=...`
   - `DHAN_TOTP_SECRET=...`
   - `NIFTY_LOT_SIZE=75` (confirm current NSE lot size)
   - (or, instead of the TOTP vars, just `DHAN_ACCESS_TOKEN=...` if you'd
     rather paste a manual token and accept re-pasting it every 24h)
5. Railway redeploys automatically on every push to this branch once
   connected. Open the generated URL on your phone — bookmark it to your
   home screen for an app-like feel.

Notes:
- Railway's filesystem is ephemeral across deploys, so `gex_history.db`
  (the SQLite audit log) resets on redeploy. The dashboard itself is
  unaffected since it's served from in-memory state, not from SQLite. If
  you want the history log to survive redeploys, attach a Railway Volume
  mounted at a directory and point `DB_PATH` at it.
- Never paste your `DHAN_PIN` / `DHAN_TOTP_SECRET` / access token into a
  GitHub-committed file -- only into Railway's Variables tab.

## Notes / limitations

- Only the nearest expiry is polled by default (`EXPIRIES_TO_TRACK=1`
  in config, currently used for the expiry list refresh cadence -- extending
  to multiple expiries means calling `option_chain()` once per expiry per
  tick and merging the strike maps in `gex_engine.py`).
- The gamma-flip calculation uses each strike's *current* gamma (as
  returned by Dhan at the current spot) rather than re-pricing every strike
  across a grid of hypothetical spot levels. This is the same simplification
  most public GEX dashboards make; it's a good approximation near the
  current spot and gets less precise far from it.
- History is kept in memory (last 2000 ticks, ~2.5hrs at 5s polling) for the
  charts, and separately logged to SQLite (`gex_history.db`) for durability
  across restarts -- the API does not currently read history back from
  SQLite after a restart.
- Dhan's option-chain endpoint is rate-limited to 1 request/3s; don't set
  `POLL_INTERVAL_SECONDS` below 3, and note this dashboard tracks one
  underlying/expiry per Dhan API key.
