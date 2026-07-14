"""Gamma Exposure (GEX) computation and flow/signal heuristics.

GEX per strike (SqueezeMetrics-style convention):
    call_gex = call_gamma * call_oi * lot_size * spot^2 * 0.01
    put_gex  = put_gamma  * put_oi  * lot_size * spot^2 * 0.01
    strike_net_gex = call_gex - put_gex

This assumes dealers are net long calls / short puts against retail flow,
which is the standard simplifying assumption used by most public GEX
dashboards (SpotGamma, SqueezeMetrics, etc). It is a heuristic, not a
guaranteed positioning fact.

Net GEX > 0 ("positive gamma"): dealers hedge by buying dips / selling
rallies -> dampens realized volatility -> price tends to pin/range.

Net GEX < 0 ("negative gamma"): dealers hedge by selling into weakness /
buying into strength -> amplifies moves -> higher chance of a fast
directional move (rally or crash) rather than "do nothing".

The "gamma flip" strike is the point along the strike axis where cumulative
net GEX crosses zero. It's commonly watched as a level where the market's
volatility regime is expected to change.

This module also tracks a rolling window of snapshots to compute the
*flow* -- the first derivative of net GEX and spot over time -- which is
what actually drives the crash/rally/do-nothing signal, since GEX itself
is already a second-order Greek (gamma = d^2V/dS^2), and its rate of
change is what tells you whether dealer hedging pressure is building or
easing right now.
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field


@dataclass
class StrikeGEX:
    strike: float
    call_oi: int
    call_gamma: float
    call_iv: float
    call_ltp: float
    put_oi: int
    put_gamma: float
    put_iv: float
    put_ltp: float
    call_gex: float
    put_gex: float

    @property
    def net_gex(self) -> float:
        return self.call_gex - self.put_gex


@dataclass
class Snapshot:
    ts: float
    expiry: str
    spot: float
    strikes: list[StrikeGEX]
    net_gex: float
    gamma_flip: float | None
    atm_strike: float


def parse_snapshot(raw_data: dict, expiry: str, lot_size: int) -> Snapshot:
    """Turn a raw Dhan (or mock, same shape) option-chain payload into a Snapshot."""
    spot = float(raw_data["last_price"])
    strikes: list[StrikeGEX] = []

    for strike_str, legs in raw_data.get("oc", {}).items():
        strike = float(strike_str)
        ce = legs.get("ce") or {}
        pe = legs.get("pe") or {}

        ce_greeks = ce.get("greeks") or {}
        pe_greeks = pe.get("greeks") or {}

        call_oi = int(ce.get("oi", 0) or 0)
        put_oi = int(pe.get("oi", 0) or 0)
        call_gamma = float(ce_greeks.get("gamma", 0.0) or 0.0)
        put_gamma = float(pe_greeks.get("gamma", 0.0) or 0.0)

        call_gex = call_gamma * call_oi * lot_size * spot * spot * 0.01
        put_gex = put_gamma * put_oi * lot_size * spot * spot * 0.01

        strikes.append(
            StrikeGEX(
                strike=strike,
                call_oi=call_oi,
                call_gamma=call_gamma,
                call_iv=float(ce.get("implied_volatility", 0.0) or 0.0),
                call_ltp=float(ce.get("last_price", 0.0) or 0.0),
                put_oi=put_oi,
                put_gamma=put_gamma,
                put_iv=float(pe.get("implied_volatility", 0.0) or 0.0),
                put_ltp=float(pe.get("last_price", 0.0) or 0.0),
                call_gex=call_gex,
                put_gex=put_gex,
            )
        )

    strikes.sort(key=lambda s: s.strike)
    net_gex = sum(s.net_gex for s in strikes)
    gamma_flip = _gamma_flip_level(strikes)
    atm_strike = min(strikes, key=lambda s: abs(s.strike - spot)).strike if strikes else spot

    return Snapshot(
        ts=time.time(),
        expiry=expiry,
        spot=spot,
        strikes=strikes,
        net_gex=net_gex,
        gamma_flip=gamma_flip,
        atm_strike=atm_strike,
    )


def _gamma_flip_level(strikes: list[StrikeGEX]) -> float | None:
    """Find the strike where cumulative net GEX (walked low->high strike)
    crosses from negative to positive, linearly interpolated between the
    two bracketing strikes. Returns None if no crossing exists."""
    if not strikes:
        return None

    cumulative = 0.0
    prev_strike = None
    prev_cumulative = None
    for s in strikes:
        cumulative += s.net_gex
        if prev_cumulative is not None and prev_cumulative < 0 <= cumulative:
            span = cumulative - prev_cumulative
            if span == 0:
                return s.strike
            frac = (0 - prev_cumulative) / span
            return prev_strike + frac * (s.strike - prev_strike)
        prev_strike, prev_cumulative = s.strike, cumulative
    return None


@dataclass
class FlowSignal:
    ts: float
    regime: str  # "positive_gamma" | "negative_gamma"
    label: str  # short human label, e.g. "CRASH RISK ELEVATED"
    bias: str  # "crash" | "rally" | "range" | "unclear"
    confidence: str  # "low" | "medium" | "high"
    net_gex: float
    net_gex_slope: float
    spot: float
    spot_slope: float
    gamma_flip: float | None
    flip_crossed: bool
    explanation: str


class FlowTracker:
    """Keeps a rolling window of snapshots and derives the flow signal."""

    def __init__(self, window: int = 12):
        self.window = window
        self._history: deque[Snapshot] = deque(maxlen=window)

    def push(self, snap: Snapshot) -> FlowSignal:
        self._history.append(snap)
        return self._compute_signal()

    def history(self) -> list[Snapshot]:
        return list(self._history)

    def _compute_signal(self) -> FlowSignal:
        hist = list(self._history)
        latest = hist[-1]

        net_gex_series = [h.net_gex for h in hist]
        spot_series = [h.spot for h in hist]

        net_gex_slope = _slope(net_gex_series)
        spot_slope = _slope(spot_series)

        flip_crossed = False
        if len(hist) >= 2:
            prev = hist[-2]
            if prev.gamma_flip and latest.gamma_flip:
                prev_side = prev.spot - prev.gamma_flip
                cur_side = latest.spot - latest.gamma_flip
                flip_crossed = (prev_side * cur_side) < 0

        regime = "positive_gamma" if latest.net_gex > 0 else "negative_gamma"

        # Put/call GEX build-up skew near the money, used to bias direction.
        near = [s for s in latest.strikes if abs(s.strike - latest.spot) <= 3 * _strike_step(latest.strikes)]
        put_gex_near = sum(s.put_gex for s in near)
        call_gex_near = sum(s.call_gex for s in near)

        label, bias, confidence, explanation = _classify(
            regime=regime,
            net_gex=latest.net_gex,
            net_gex_slope=net_gex_slope,
            spot_slope=spot_slope,
            flip_crossed=flip_crossed,
            put_gex_near=put_gex_near,
            call_gex_near=call_gex_near,
            enough_history=len(hist) >= min(4, self.window),
        )

        return FlowSignal(
            ts=latest.ts,
            regime=regime,
            label=label,
            bias=bias,
            confidence=confidence,
            net_gex=latest.net_gex,
            net_gex_slope=net_gex_slope,
            spot=latest.spot,
            spot_slope=spot_slope,
            gamma_flip=latest.gamma_flip,
            flip_crossed=flip_crossed,
            explanation=explanation,
        )


def _strike_step(strikes: list[StrikeGEX]) -> float:
    if len(strikes) < 2:
        return 50.0
    diffs = [b.strike - a.strike for a, b in zip(strikes, strikes[1:]) if b.strike > a.strike]
    return min(diffs) if diffs else 50.0


def _slope(values: list[float]) -> float:
    """Least-squares slope of values against tick index 0..n-1."""
    n = len(values)
    if n < 2:
        return 0.0
    xs = list(range(n))
    mean_x = sum(xs) / n
    mean_y = sum(values) / n
    num = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, values))
    den = sum((x - mean_x) ** 2 for x in xs)
    return num / den if den else 0.0


def _classify(
    *,
    regime: str,
    net_gex: float,
    net_gex_slope: float,
    spot_slope: float,
    flip_crossed: bool,
    put_gex_near: float,
    call_gex_near: float,
    enough_history: bool,
) -> tuple[str, str, str, str]:
    if not enough_history:
        return (
            "WARMING UP",
            "unclear",
            "low",
            "Not enough snapshots yet to compute flow (rate of change of GEX).",
        )

    if flip_crossed:
        return (
            "GAMMA FLIP CROSSED",
            "unclear",
            "medium",
            "Spot just crossed the gamma-flip level -- volatility regime is "
            "changing right now. Expect a pickup in realized vol until the "
            "market re-settles on one side of the flip.",
        )

    if regime == "positive_gamma":
        if net_gex_slope < 0:
            return (
                "GAMMA CUSHION THINNING",
                "unclear",
                "medium",
                "Net GEX is positive (dealers dampen moves) but falling -- "
                "the pinning effect is weakening. Range may start to widen.",
            )
        return (
            "PIN / DO NOTHING",
            "range",
            "high" if net_gex_slope >= 0 else "medium",
            "Positive and stable/rising net GEX: dealers buy dips and sell "
            "rallies to stay hedged, which suppresses realized volatility. "
            "ATM/OTM premiums likely bleed on theta rather than move sharply.",
        )

    # negative gamma regime
    if net_gex_slope < 0:
        # accelerating negative gamma -> trending / amplification regime
        if spot_slope <= 0 and put_gex_near >= call_gex_near:
            return (
                "CRASH RISK ELEVATED",
                "crash",
                "medium",
                "Net GEX is negative and getting more negative while spot "
                "drifts down and put-side gamma dominates near the money: "
                "dealers must sell into weakness to stay hedged, which can "
                "accelerate a downside move. OTM puts likely to see sharp "
                "premium expansion.",
            )
        if spot_slope >= 0 and call_gex_near >= put_gex_near:
            return (
                "RALLY / SQUEEZE RISK",
                "rally",
                "medium",
                "Net GEX is negative and getting more negative while spot "
                "drifts up and call-side gamma dominates near the money: "
                "dealers must buy into strength to stay hedged, which can "
                "accelerate an upside squeeze. OTM calls likely to see sharp "
                "premium expansion.",
            )
        return (
            "VOLATILITY RISING, DIRECTION UNCLEAR",
            "unclear",
            "low",
            "Net GEX is negative and falling (amplification regime) but "
            "spot direction and near-the-money call/put skew don't agree "
            "yet. Expect bigger moves than usual, direction not yet clear.",
        )

    return (
        "NEGATIVE GAMMA, FLOW STABILIZING",
        "unclear",
        "low",
        "Net GEX is negative but not deteriorating further -- amplification "
        "risk is present but not currently building.",
    )
