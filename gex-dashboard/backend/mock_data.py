"""Synthetic NIFTY option-chain generator, shaped exactly like the Dhan v2
option-chain response's `data` field, so the same parser
(gex_engine.parse_snapshot) works on either live or mock data.

Used for local development / demoing the dashboard without real Dhan
credentials. Simulates a slow mean-reverting spot random walk plus OI churn
so the dashboard has something realistic to animate.
"""

from __future__ import annotations

import math
import random
import time


def _norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2 * math.pi)


def _norm_cdf(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def _bs_greeks(spot: float, strike: float, t_years: float, sigma: float, is_call: bool) -> dict:
    t_years = max(t_years, 1e-6)
    sigma = max(sigma, 1e-4)
    d1 = (math.log(spot / strike) + 0.5 * sigma * sigma * t_years) / (sigma * math.sqrt(t_years))
    d2 = d1 - sigma * math.sqrt(t_years)
    gamma = _norm_pdf(d1) / (spot * sigma * math.sqrt(t_years))
    if is_call:
        price = spot * _norm_cdf(d1) - strike * _norm_cdf(d2)
        delta = _norm_cdf(d1)
    else:
        price = strike * _norm_cdf(-d2) - spot * _norm_cdf(-d1)
        delta = _norm_cdf(d1) - 1
    theta = -(spot * _norm_pdf(d1) * sigma) / (2 * math.sqrt(t_years))
    vega = spot * _norm_pdf(d1) * math.sqrt(t_years)
    return {
        "price": max(price, 0.05),
        "delta": delta,
        "gamma": gamma,
        "theta": theta,
        "vega": vega,
    }


class MockMarket:
    def __init__(self, spot0: float = 24800.0, strike_step: float = 50.0, num_strikes: int = 41, seed: int | None = None):
        self._rng = random.Random(seed)
        self.spot = spot0
        self.strike_step = strike_step
        self.strikes = [
            round((spot0 - (num_strikes // 2) * strike_step) / strike_step) * strike_step + i * strike_step
            for i in range(num_strikes)
        ]
        self._base_iv = 0.13
        self._oi = {}
        for k in self.strikes:
            dist = abs(k - spot0) / strike_step
            base = max(200000 - dist * 9000, 15000)
            self._oi[k] = {
                "ce": base * self._rng.uniform(0.6, 1.3),
                "pe": base * self._rng.uniform(0.6, 1.3),
            }
        self._last_ts = time.time()
        # a slow-moving drift term so the mock market trends for a while
        # instead of pure noise, which makes the flow signal demoable
        self._drift = self._rng.uniform(-0.4, 0.4)

    def step(self) -> None:
        # occasionally flip the drift so both rally and crash regimes show up
        if self._rng.random() < 0.03:
            self._drift = self._rng.uniform(-1.2, 1.2)
        shock = self._rng.gauss(0, 4.0) + self._drift
        self.spot = max(self.spot + shock, 100.0)

        for k in self.strikes:
            for leg in ("ce", "pe"):
                oi = self._oi[k][leg]
                # OI builds fastest near the money and on the side the
                # market is moving away from (classic dealer gamma buildup)
                dist = abs(k - self.spot) / self.strike_step
                pull = math.exp(-dist / 6.0)
                noise = self._rng.uniform(-0.01, 0.015)
                self._oi[k][leg] = max(oi * (1 + noise * pull * 4), 1000)

    def option_chain(self, days_to_expiry: float) -> dict:
        self.step()
        t_years = max(days_to_expiry, 0.2) / 365.0
        oc = {}
        for k in self.strikes:
            iv = self._base_iv + 0.02 * abs(k - self.spot) / (self.strike_step * 20)
            ce = _bs_greeks(self.spot, k, t_years, iv, True)
            pe = _bs_greeks(self.spot, k, t_years, iv, False)
            oc[f"{k:.6f}"] = {
                "ce": {
                    "oi": int(self._oi[k]["ce"]),
                    "greeks": {
                        "delta": ce["delta"],
                        "gamma": ce["gamma"],
                        "theta": ce["theta"],
                        "vega": ce["vega"],
                    },
                    "implied_volatility": iv * 100,
                    "last_price": round(ce["price"], 2),
                    "previous_close_price": round(ce["price"], 2),
                    "previous_oi": int(self._oi[k]["ce"]),
                    "previous_volume": 0,
                    "security_id": 0,
                    "top_ask_price": 0,
                    "top_ask_quantity": 0,
                    "top_bid_price": 0,
                    "top_bid_quantity": 0,
                    "volume": 0,
                },
                "pe": {
                    "oi": int(self._oi[k]["pe"]),
                    "greeks": {
                        "delta": pe["delta"],
                        "gamma": pe["gamma"],
                        "theta": pe["theta"],
                        "vega": pe["vega"],
                    },
                    "implied_volatility": iv * 100,
                    "last_price": round(pe["price"], 2),
                    "previous_close_price": round(pe["price"], 2),
                    "previous_oi": int(self._oi[k]["pe"]),
                    "previous_volume": 0,
                    "security_id": 0,
                    "top_ask_price": 0,
                    "top_ask_quantity": 0,
                    "top_bid_price": 0,
                    "top_bid_quantity": 0,
                    "volume": 0,
                },
            }
        return {"last_price": round(self.spot, 2), "oc": oc}


_market: MockMarket | None = None


def get_market() -> MockMarket:
    global _market
    if _market is None:
        _market = MockMarket()
    return _market


def mock_expiry_list() -> list[str]:
    today = time.gmtime()
    # next Thursday-ish, just needs to be a plausible near-dated expiry
    import datetime

    d = datetime.date(today.tm_year, today.tm_mon, today.tm_mday)
    days_ahead = (3 - d.weekday()) % 7  # Thursday = 3
    days_ahead = days_ahead or 7
    expiry = d + datetime.timedelta(days=days_ahead)
    return [expiry.isoformat()]


def mock_option_chain(expiry: str) -> dict:
    import datetime

    exp_date = datetime.date.fromisoformat(expiry)
    days_to_expiry = max((exp_date - datetime.date.today()).days, 0) + 0.5
    return get_market().option_chain(days_to_expiry)
