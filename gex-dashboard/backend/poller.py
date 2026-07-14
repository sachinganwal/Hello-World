from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from dataclasses import dataclass, field

from . import config, mock_data, storage
from .dhan_auth import DhanAuthError, TokenManager
from .dhan_client import DhanAPIError, DhanClient
from .gex_engine import FlowSignal, FlowTracker, Snapshot, parse_snapshot

log = logging.getLogger("gex.poller")


@dataclass
class AppState:
    latest_snapshot: Snapshot | None = None
    latest_signal: FlowSignal | None = None
    history: deque = field(default_factory=lambda: deque(maxlen=2000))
    last_error: str | None = None
    started_at: float = field(default_factory=time.time)


state = AppState()
_flow_tracker = FlowTracker(window=config.FLOW_WINDOW_TICKS)


def _fetch_raw_chain(client: DhanClient | None, expiry: str) -> dict:
    if config.USE_MOCK_DATA or client is None:
        return mock_data.mock_option_chain(expiry)
    return client.option_chain(expiry)


def _resolve_expiry(client: DhanClient | None) -> str:
    if config.USE_MOCK_DATA or client is None:
        return mock_data.mock_expiry_list()[0]
    expiries = client.expiry_list()
    if not expiries:
        raise DhanAPIError("Dhan returned no expiries for NIFTY.")
    return expiries[0]


async def _poll_once(client: DhanClient | None, expiry: str) -> None:
    loop = asyncio.get_running_loop()
    raw = await loop.run_in_executor(None, _fetch_raw_chain, client, expiry)
    snap = parse_snapshot(raw, expiry=expiry, lot_size=config.NIFTY_LOT_SIZE)
    signal = _flow_tracker.push(snap)

    state.latest_snapshot = snap
    state.latest_signal = signal
    state.history.append(
        {
            "ts": snap.ts,
            "spot": snap.spot,
            "net_gex": snap.net_gex,
            "gamma_flip": snap.gamma_flip,
            "label": signal.label,
            "bias": signal.bias,
        }
    )
    state.last_error = None

    await loop.run_in_executor(None, storage.log_snapshot, snap, signal)


async def run_forever() -> None:
    storage.init_db()

    client: DhanClient | None = None
    if not config.USE_MOCK_DATA:
        token_manager = None
        if config.DHAN_USE_TOTP_AUTH:
            token_manager = TokenManager(config.DHAN_CLIENT_ID, config.DHAN_PIN, config.DHAN_TOTP_SECRET)
        client = DhanClient(token_manager=token_manager)

    expiry: str | None = None
    expiry_refreshed_at = 0.0

    while True:
        try:
            if expiry is None or (time.time() - expiry_refreshed_at) > 3600:
                expiry = await asyncio.get_running_loop().run_in_executor(None, _resolve_expiry, client)
                expiry_refreshed_at = time.time()
            await _poll_once(client, expiry)
        except (DhanAPIError, DhanAuthError) as e:
            state.last_error = str(e)
            log.warning("Dhan error: %s", e)
        except Exception as e:  # keep the poller alive no matter what
            state.last_error = f"{type(e).__name__}: {e}"
            log.exception("Unexpected error in poll loop")

        await asyncio.sleep(config.POLL_INTERVAL_SECONDS)
