from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import config, poller
from .poller import state

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

_poll_task: asyncio.Task | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _poll_task
    _poll_task = asyncio.create_task(poller.run_forever())
    try:
        yield
    finally:
        if _poll_task:
            _poll_task.cancel()


app = FastAPI(title="NIFTY 50 Gamma Exposure Dashboard", lifespan=lifespan)


def _strike_rows() -> list[dict]:
    snap = state.latest_snapshot
    if not snap:
        return []
    return [
        {
            "strike": s.strike,
            "call_oi": s.call_oi,
            "call_gamma": s.call_gamma,
            "call_gex": s.call_gex,
            "call_iv": s.call_iv,
            "call_ltp": s.call_ltp,
            "put_oi": s.put_oi,
            "put_gamma": s.put_gamma,
            "put_gex": s.put_gex,
            "put_iv": s.put_iv,
            "put_ltp": s.put_ltp,
            "net_gex": s.net_gex,
        }
        for s in snap.strikes
    ]


@app.get("/api/health")
def health():
    return {
        "ok": True,
        "uptime_seconds": round(time.time() - state.started_at, 1),
        "use_mock_data": config.USE_MOCK_DATA,
        "poll_interval_seconds": config.POLL_INTERVAL_SECONDS,
        "last_error": state.last_error,
        "has_data": state.latest_snapshot is not None,
    }


@app.get("/api/gex/latest")
def latest():
    snap = state.latest_snapshot
    sig = state.latest_signal
    if not snap or not sig:
        return {"ready": False}
    return {
        "ready": True,
        "ts": snap.ts,
        "expiry": snap.expiry,
        "spot": snap.spot,
        "atm_strike": snap.atm_strike,
        "net_gex": snap.net_gex,
        "gamma_flip": snap.gamma_flip,
        "strikes": _strike_rows(),
        "signal": {
            "regime": sig.regime,
            "label": sig.label,
            "bias": sig.bias,
            "confidence": sig.confidence,
            "net_gex_slope": sig.net_gex_slope,
            "spot_slope": sig.spot_slope,
            "flip_crossed": sig.flip_crossed,
            "explanation": sig.explanation,
        },
    }


@app.get("/api/gex/history")
def history(limit: int = 500):
    hist = list(state.history)[-limit:]
    return {"points": hist}


@app.get("/")
def index():
    return FileResponse(FRONTEND_DIR / "index.html")


app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")
