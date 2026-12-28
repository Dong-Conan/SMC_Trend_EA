#!/usr/bin/env python3
"""Python reference implementation and deterministic tests for the EA-native
SMC filter (src/SmcFilter.mqh, STRATEGY_SPEC.md section 3.5).

The code below mirrors CSmcFilter::Evaluate 1:1 in logic and operation order.
It is a reference check of the ALGORITHM ONLY: it does not compile or execute
MQL5. Compilation and runtime behaviour of src/SmcFilter.mqh must be verified
separately with MetaEditor / MT5.

Run:  python tests/test_smc_reference.py
"""
from __future__ import annotations

import dataclasses
import math
import random
import sys
import unittest
from typing import List, Optional, Sequence, Tuple

# ---------------------------------------------------------------------------
# Constants (mirror Types.mqh)
# ---------------------------------------------------------------------------
SMC_MODE_OFF = 0
SMC_MODE_BASIC = 1
SMC_MODE_STRICT = 2


# ---------------------------------------------------------------------------
# Data structures (mirror MqlRates / SmcConfig / SmcState)
# ---------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class Bar:
    open: float
    high: float
    low: float
    close: float


@dataclasses.dataclass
class SmcConfig:
    mode: int = SMC_MODE_OFF
    swingLookback: int = 5
    internalLookback: int = 2
    rangeLookback: int = 50
    zoneLookback: int = 100
    retestBars: int = 5
    triggerBars: int = 5
    displacementAtr: float = 1.0


@dataclasses.dataclass
class SmcState:
    valid: bool = False
    bias: int = 0
    rangeHigh: float = 0.0
    rangeLow: float = 0.0
    equilibrium: float = 0.0
    discount: bool = False
    premium: bool = False
    bullZoneRetest: bool = False
    bearZoneRetest: bool = False
    bullInternalTrigger: bool = False
    bearInternalTrigger: bool = False
    longAllowed: bool = False
    shortAllowed: bool = False


# ---------------------------------------------------------------------------
# Reference implementation (mirrors src/SmcFilter.mqh)
# ---------------------------------------------------------------------------
def _is_finite(v: float) -> bool:
    return math.isfinite(v)


def _set_blocked(state: SmcState) -> None:
    state.valid = False
    state.bias = 0
    state.rangeHigh = 0.0
    state.rangeLow = 0.0
    state.equilibrium = 0.0
    state.discount = False
    state.premium = False
    state.bullZoneRetest = False
    state.bearZoneRetest = False
    state.bullInternalTrigger = False
    state.bearInternalTrigger = False
    state.longAllowed = False
    state.shortAllowed = False


def _set_off(state: SmcState) -> None:
    _set_blocked(state)
    state.valid = True
    state.longAllowed = True
    state.shortAllowed = True


def _is_swing_high(rates: Sequence[Bar], p: int, s: int) -> bool:
    """Strictly greater than all s highs on the left, >= all s highs on the right."""
    h = rates[p].high
    for j in range(p - s, p):
        if not (h > rates[j].high):
            return False
    for j in range(p + 1, p + s + 1):
        if not (h >= rates[j].high):
            return False
    return True


def _is_swing_low(rates: Sequence[Bar], p: int, s: int) -> bool:
    """Strictly less than all s lows on the left, <= all s lows on the right."""
    l = rates[p].low
    for j in range(p - s, p):
        if not (l < rates[j].low):
            return False
    for j in range(p + 1, p + s + 1):
        if not (l <= rates[j].low):
            return False
    return True


def _compute_structure(rates: Sequence[Bar], n: int, s: int) -> Tuple[int, int, int]:
    """Chronological structure state machine. Returns (bias, lastDir, lastIndex)."""
    bias = 0
    last_dir = 0
    last_index = -1
    has_high = False
    has_low = False
    active_high = 0.0
    active_low = 0.0

    for k in range(2 * s, n):
        p = k - s
        # Incorporate the pivot confirmed on this bar before judging bar k.
        if _is_swing_high(rates, p, s):
            active_high = rates[p].high
            has_high = True
        if _is_swing_low(rates, p, s):
            active_low = rates[p].low
            has_low = True

        c = rates[k].close

        # Bullish break first.
        if has_high and c > active_high:
            bias = 1
            last_dir = 1
            last_index = k
            has_high = False

        # Bearish break second (wins if both occur on the same bar).
        if has_low and c < active_low:
            bias = -1
            last_dir = -1
            last_index = k
            has_low = False

    return bias, last_dir, last_index


def _zone_retest_valid(
    rates: Sequence[Bar],
    n: int,
    formation: int,
    zone_bottom: float,
    zone_top: float,
    bullish: bool,
    retest_bars: int,
    suffix_min_close: Sequence[float],
    suffix_max_close: Sequence[float],
) -> bool:
    # 1) Invalidation by any close after formation beyond the far edge.
    if formation + 1 <= n - 1:
        if bullish:
            if suffix_min_close[formation + 1] < zone_bottom:
                return False
        else:
            if suffix_max_close[formation + 1] > zone_top:
                return False

    last_close = rates[n - 1].close
    if bullish:
        if last_close < zone_bottom:
            return False
    else:
        if last_close > zone_top:
            return False

    # 2) Retest window: the most recent retest_bars bars, only after formation.
    if retest_bars <= 0:
        return False
    first = n - retest_bars
    if first < formation + 1:
        first = formation + 1
    if first < 0:
        first = 0
    if first > n - 1:
        return False

    for t in range(first, n):
        intersects = rates[t].low <= zone_top and rates[t].high >= zone_bottom
        if not intersects:
            continue
        if bullish:
            if rates[t].close >= zone_bottom and last_close >= zone_bottom:
                return True
        else:
            if rates[t].close <= zone_top and last_close <= zone_top:
                return True
    return False


def evaluate(
    rates: Sequence[Bar],
    atr: Sequence[float],
    cfg: SmcConfig,
    state: Optional[SmcState] = None,
) -> bool:
    """Mirror of CSmcFilter::Evaluate.

    Mutates ``state`` (created when omitted) exactly like the MQL5 out-parameter
    and returns the validity flag.
    """
    if state is None:
        state = SmcState()

    # OFF: SMC disabled; never block trading because of SMC data/config.
    if cfg.mode == SMC_MODE_OFF:
        _set_off(state)
        return True

    # Unknown mode value.
    if cfg.mode != SMC_MODE_BASIC and cfg.mode != SMC_MODE_STRICT:
        _set_blocked(state)
        return False

    # Parameter validation.
    if (
        cfg.swingLookback < 1
        or cfg.internalLookback < 1
        or cfg.rangeLookback < 1
        or cfg.zoneLookback < 0
        or cfg.retestBars < 0
        or cfg.triggerBars < 0
        or not _is_finite(cfg.displacementAtr)
        or cfg.displacementAtr < 0.0
    ):
        _set_blocked(state)
        return False

    # Array / data sufficiency checks.
    n = len(rates)
    if n < 2 or len(atr) != n:
        _set_blocked(state)
        return False

    # n >= 2*strength+1 for both structure machines (overflow-safe form).
    if cfg.swingLookback > (n - 1) // 2 or cfg.internalLookback > (n - 1) // 2:
        _set_blocked(state)
        return False

    # OHLC sanity for every bar.
    for i in range(n):
        r = rates[i]
        if (
            not _is_finite(r.open)
            or not _is_finite(r.high)
            or not _is_finite(r.low)
            or not _is_finite(r.close)
            or r.high < r.low
        ):
            _set_blocked(state)
            return False

    # 1) Major structure bias.
    major_bias, _, _ = _compute_structure(rates, n, cfg.swingLookback)

    # 2) Internal structure and recency trigger.
    _, internal_last_dir, internal_last_index = _compute_structure(rates, n, cfg.internalLookback)
    trigger_threshold = n - 1 - cfg.triggerBars
    bull_internal_trigger = (
        internal_last_dir == 1 and internal_last_index >= 0 and internal_last_index >= trigger_threshold
    )
    bear_internal_trigger = (
        internal_last_dir == -1 and internal_last_index >= 0 and internal_last_index >= trigger_threshold
    )

    # 3) Rolling premium / discount dealing range (clipped to available bars).
    range_start = n - cfg.rangeLookback
    if range_start < 0:
        range_start = 0

    range_high = rates[range_start].high
    range_low = rates[range_start].low
    for i in range(range_start + 1, n):
        if rates[i].high > range_high:
            range_high = rates[i].high
        if rates[i].low < range_low:
            range_low = rates[i].low

    equilibrium = range_high * 0.5 + range_low * 0.5
    last_close = rates[n - 1].close
    discount = last_close < equilibrium
    premium = last_close > equilibrium

    # Suffix min/max of close for O(1) invalidation checks.
    suffix_min_close = [0.0] * n
    suffix_max_close = [0.0] * n
    suffix_min_close[n - 1] = last_close
    suffix_max_close[n - 1] = last_close
    for t in range(n - 2, -1, -1):
        c = rates[t].close
        suffix_min_close[t] = c if c < suffix_min_close[t + 1] else suffix_min_close[t + 1]
        suffix_max_close[t] = c if c > suffix_max_close[t + 1] else suffix_max_close[t + 1]

    # 4) Zones (OB + FVG) and retest confirmation.
    bull_zone_retest = False
    bear_zone_retest = False

    zone_start = n - 1 - cfg.zoneLookback
    if zone_start < 0:
        zone_start = 0

    # Scan anchor i in [zone_start, n-2]; formation index is j = i+1.
    for i in range(zone_start, n - 1):
        j = i + 1
        ri = rates[i]
        rj = rates[j]

        # Bullish order block.
        if ri.close < ri.open and rj.close > ri.high:
            a = atr[j]
            if _is_finite(a) and a > 0.0:
                disp = rj.close - ri.low
                need = cfg.displacementAtr * a
                if (
                    disp >= need
                    and not bull_zone_retest
                    and _zone_retest_valid(
                        rates, n, j, ri.low, ri.high, True, cfg.retestBars,
                        suffix_min_close, suffix_max_close,
                    )
                ):
                    bull_zone_retest = True

        # Bearish order block.
        if ri.close > ri.open and rj.close < ri.low:
            a = atr[j]
            if _is_finite(a) and a > 0.0:
                disp = ri.high - rj.close
                need = cfg.displacementAtr * a
                if (
                    disp >= need
                    and not bear_zone_retest
                    and _zone_retest_valid(
                        rates, n, j, ri.low, ri.high, False, cfg.retestBars,
                        suffix_min_close, suffix_max_close,
                    )
                ):
                    bear_zone_retest = True

        # FVGs need the third candle j and the first candle j-2 = i-1.
        if i >= 1:
            rm = rates[i - 1]
            # Bullish FVG: low[j] > high[j-2]; zone [high[j-2], low[j]].
            if rj.low > rm.high:
                if not bull_zone_retest and _zone_retest_valid(
                    rates, n, j, rm.high, rj.low, True, cfg.retestBars,
                    suffix_min_close, suffix_max_close,
                ):
                    bull_zone_retest = True
            # Bearish FVG: high[j] < low[j-2]; zone [high[j], low[j-2]].
            if rj.high < rm.low:
                if not bear_zone_retest and _zone_retest_valid(
                    rates, n, j, rj.high, rm.low, False, cfg.retestBars,
                    suffix_min_close, suffix_max_close,
                ):
                    bear_zone_retest = True

    # 5) Publish state and apply the mode-specific decision.
    state.valid = True
    state.bias = major_bias
    state.rangeHigh = range_high
    state.rangeLow = range_low
    state.equilibrium = equilibrium
    state.discount = discount
    state.premium = premium
    state.bullZoneRetest = bull_zone_retest
    state.bearZoneRetest = bear_zone_retest
    state.bullInternalTrigger = bull_internal_trigger
    state.bearInternalTrigger = bear_internal_trigger

    if cfg.mode == SMC_MODE_STRICT:
        state.longAllowed = (
            major_bias == 1 and discount and bull_zone_retest and bull_internal_trigger
        )
        state.shortAllowed = (
            major_bias == -1 and premium and bear_zone_retest and bear_internal_trigger
        )
    else:
        state.longAllowed = major_bias == 1 and discount
        state.shortAllowed = major_bias == -1 and premium

    return True


# ===========================================================================
# Test fixtures and helpers
# ===========================================================================
def bar(o: float, h: float, l: float, c: float) -> Bar:
    return Bar(float(o), float(h), float(l), float(c))


def cfg_basic(**overrides) -> SmcConfig:
    base = dict(
        mode=SMC_MODE_BASIC,
        swingLookback=1,
        internalLookback=1,
        rangeLookback=50,
        zoneLookback=50,
        retestBars=3,
        triggerBars=3,
        displacementAtr=1.0,
    )
    base.update(overrides)
    return SmcConfig(**base)


def cfg_strict(**overrides) -> SmcConfig:
    return cfg_basic(mode=SMC_MODE_STRICT, **overrides)


def run_ref(rates: Sequence[Bar], atr: Sequence[float], cfg: SmcConfig):
    st = SmcState()
    ok = evaluate(rates, atr, cfg, st)
    return ok, st


def mirror_bars(rates: Sequence[Bar], center: float = 20.0) -> List[Bar]:
    """Reflect prices around ``center`` (bullish <-> bearish symmetry)."""
    return [Bar(center - r.open, center - r.low, center - r.high, center - r.close) for r in rates]


ONES = lambda n: [1.0] * n  # noqa: E731


# ---------------------------------------------------------------------------
# 15-bar series for structure tests (strength 1): swing high 15.0 at bar 2,
# swing low 8.0 at bar 8. Expected major bias path:
#   n <= 6 : 0   (no break yet)
#   n 7..11: +1  (BOS bullish at bar 6: close 15.5 > 15.0)
#   n >= 12: -1  (CHoCH bearish at bar 11: close 7.0 < 8.0; BOS bearish at bar 14)
# ---------------------------------------------------------------------------
def structure_bars() -> List[Bar]:
    return [
        bar(9.6, 10.0, 9.0, 9.5),     # 0
        bar(9.5, 12.0, 8.5, 11.0),    # 1  swing low 8.5 (s=1)
        bar(11.0, 15.0, 10.0, 14.0),  # 2  swing high 15.0 (s=1)
        bar(13.8, 14.2, 9.5, 12.5),   # 3
        bar(10.5, 10.8, 8.0, 9.0),    # 4  swing low 8.0
        bar(9.5, 12.0, 8.5, 11.5),    # 5
        bar(11.5, 16.0, 11.0, 15.5),  # 6  close 15.5 > 15.0 -> bull break (BOS)
        bar(14.0, 14.5, 10.0, 11.0),  # 7
        bar(11.0, 12.0, 8.0, 9.0),    # 8  swing low 8.0
        bar(9.5, 11.0, 8.5, 10.0),    # 9
        bar(10.0, 10.5, 8.3, 8.5),    # 10
        bar(8.5, 9.0, 6.5, 7.0),      # 11 close 7.0 < 8.0 -> bear break (CHoCH)
        bar(7.0, 8.0, 6.6, 7.5),      # 12
        bar(7.5, 7.8, 6.8, 7.2),      # 13
        bar(7.2, 7.3, 5.5, 6.0),      # 14 close 6.0 < 6.5 -> bear break (BOS)
    ]


# ---------------------------------------------------------------------------
# 14-bar series for STRICT-mode alignment (strength 1, ATR = 1.0).
# - major bias +1 (bull breaks at bars 6 and 12; last break +1 at index 12)
# - dealing range: high 27.0 (bar 0), low 12.0 (bar 0 and bar 4), eq 19.5, last close 15.5
#   -> discount
#   Bar 0's low is deliberately 12.0 (not a gap high above bar 1/2) so that the
#   fixture does not create an unintended bearish FVG / bearish OB at formation 1-2.
# - bull OB: bar 8 (bearish, zone [13.5, 14.5]) + bar 9 close 14.6 > 14.5 with
#   displacement 14.6 - 13.5 = 1.1 ATR -> formation 9; retested by bar 11
#   (low 14.1, close 14.9) inside the last 3 bars.
# ---------------------------------------------------------------------------
def strict_bull_bars(retest: bool = True) -> List[Bar]:
    if retest:
        bar11 = bar(14.5, 15.1, 14.1, 14.9)  # low 14.1 touches OB zone top 14.5
    else:
        bar11 = bar(14.8, 15.1, 14.7, 14.9)  # stays above the OB zone
    return [
        bar(25.0, 27.0, 12.0, 25.5),  # 0  wide bar: range high 27.0, range low 12.0
        bar(14.0, 14.5, 12.5, 13.0),  # 1
        bar(13.0, 14.8, 12.8, 14.2),  # 2  swing high 14.8
        bar(14.0, 14.3, 13.0, 13.2),  # 3
        bar(13.2, 13.5, 12.0, 12.4),  # 4  range low 12.0
        bar(12.4, 13.6, 12.2, 13.3),  # 5
        bar(13.3, 15.6, 13.2, 15.3),  # 6  bull break > 14.8
        bar(15.3, 15.5, 14.0, 14.3),  # 7
        bar(14.3, 14.5, 13.5, 13.8),  # 8  bearish OB anchor, zone [13.5, 14.5]
        bar(13.8, 14.9, 13.6, 14.6),  # 9  close 14.6 > 14.5, disp 1.1 -> OB forms
        bar(14.6, 14.8, 14.3, 14.5),  # 10
        bar11,                        # 11
        bar(14.9, 15.9, 14.8, 15.7),  # 12 close 15.7 > active high 14.9 -> bull break
        bar(15.7, 16.0, 15.0, 15.5),  # 13
    ]


def strict_bull_bars_extended() -> List[Bar]:
    """strict_bull_bars(True) plus two quiet bars (last break stays at index 12)."""
    bars = strict_bull_bars(True)
    bars.append(bar(15.5, 15.8, 15.0, 15.4))  # 14
    bars.append(bar(15.4, 15.7, 15.1, 15.5))  # 15
    return bars


# ---------------------------------------------------------------------------
# 8-bar OB fixture (strength 1, ATR = 1.0, displacement 1.0 ATR).
# Bar 1 bearish zone [9.0, 10.5]; bar 2 close 11.5 > 10.5 with
# displacement 11.5 - 9.0 = 2.5 ATR -> bull OB, formation 2.
# Bar 3 touches the zone but is outside the last-3-bar window [5..7].
# Bar 5 retests in the positive variant.
# ---------------------------------------------------------------------------
def ob_bars(retest: bool = True) -> List[Bar]:
    if retest:
        bar5 = bar(10.2, 11.2, 10.0, 11.0)  # low 10.0 <= zone top 10.5, close >= 9.0
    else:
        bar5 = bar(10.9, 11.3, 10.8, 11.1)  # low 10.8 > zone top 10.5
    return [
        bar(11.0, 11.2, 10.8, 11.0),  # 0
        bar(10.0, 10.5, 9.0, 9.5),    # 1  bearish OB anchor
        bar(9.6, 11.6, 9.6, 11.5),    # 2  displacement: close 11.5 > 10.5
        bar(11.5, 11.8, 10.4, 11.2),  # 3  touches zone (outside last-3 window)
        bar(11.2, 11.6, 10.9, 11.4),  # 4
        bar5,                         # 5
        bar(10.8, 11.8, 10.7, 11.5),  # 6  low 10.7 stays above zone top 10.5
        bar(11.5, 12.2, 11.3, 12.0),  # 7
    ]


# ---------------------------------------------------------------------------
# 7-bar FVG fixture (strength 1, ATR = 1.0, displacement 100 ATR so OB is disabled).
# Bar 2 low 10.8 > bar 0 high 10.6 -> bull FVG [10.6, 10.8], formation 2.
# Bar 3 touches the FVG (formation+1) but is outside the last-3-bar window
# [4..6]. Bar 5 retests in the positive variant only.
# ---------------------------------------------------------------------------
def fvg_bars(retest: bool = True) -> List[Bar]:
    if retest:
        bar5 = bar(11.5, 11.7, 10.7, 11.3)  # low 10.7 <= FVG top 10.8
        bar6 = bar(11.3, 12.0, 11.0, 11.8)
    else:
        bar5 = bar(11.3, 11.7, 10.9, 11.5)  # low 10.9 > FVG top 10.8
        bar6 = bar(11.5, 12.0, 11.0, 11.8)
    return [
        bar(10.0, 10.6, 9.8, 10.4),   # 0
        bar(10.2, 10.5, 9.9, 10.0),   # 1  FVG anchor i=1
        bar(10.1, 11.8, 10.8, 11.6),  # 2  j=2: low 10.8 > high[0] 10.6
        bar(11.6, 11.9, 10.3, 11.7),  # 3  touches FVG (outside last-3 window)
        bar(11.8, 12.0, 11.5, 11.9),  # 4
        bar5,                         # 5
        bar6,                         # 6
    ]


def fvg_invalidation_bars(close4: float) -> List[Bar]:
    """8-bar FVG fixture where bar 4 closes at ``close4``; bar 5 retests the FVG."""
    return [
        bar(10.0, 10.6, 9.8, 10.4),   # 0
        bar(10.2, 10.5, 9.9, 10.0),   # 1
        bar(10.1, 11.8, 10.8, 11.6),  # 2  bull FVG [10.6, 10.8], formation 2
        bar(11.6, 11.9, 10.3, 11.7),  # 3
        bar(11.7, 11.8, 10.2, close4),  # 4  close < 10.6 invalidates
        bar(10.9, 11.0, 10.5, 10.9),  # 5  retest inside last-3 window [5..7]
        bar(10.9, 11.9, 10.7, 11.6),  # 6
        bar(11.6, 12.1, 11.2, 11.9),  # 7
    ]


# ===========================================================================
# Tests: fractal definitions
# ===========================================================================
class FractalTests(unittest.TestCase):
    def test_swing_high_strict_left_nonstrict_right(self):
        # Equal highs: the FIRST of two equal highs is a pivot (>= right, > left),
        # the SECOND is not (must be strictly greater than the left neighbour).
        rates = [bar(0, 1, 0, 0.5), bar(0, 5, 0, 0.5), bar(0, 5, 0, 0.5), bar(0, 1, 0, 0.5)]
        self.assertTrue(_is_swing_high(rates, 1, 1))
        self.assertFalse(_is_swing_high(rates, 2, 1))
        # Plain peak.
        rates = [bar(0, 1, 0, 0.5), bar(0, 4, 0, 0.5), bar(0, 5, 0, 0.5), bar(0, 1, 0, 0.5)]
        self.assertTrue(_is_swing_high(rates, 2, 1))
        self.assertFalse(_is_swing_high(rates, 1, 1))

    def test_swing_low_strict_left_nonstrict_right(self):
        rates = [bar(0, 0.5, 5, 0.5), bar(0, 0.5, 1, 0.5), bar(0, 0.5, 1, 0.5), bar(0, 0.5, 5, 0.5)]
        self.assertTrue(_is_swing_low(rates, 1, 1))
        self.assertFalse(_is_swing_low(rates, 2, 1))
        rates = [bar(0, 0.5, 5, 0.5), bar(0, 0.5, 4, 0.5), bar(0, 0.5, 1, 0.5), bar(0, 0.5, 5, 0.5)]
        self.assertTrue(_is_swing_low(rates, 2, 1))
        self.assertFalse(_is_swing_low(rates, 1, 1))

    def test_swing_high_strength_two(self):
        # Need strictly higher than the two bars on the left and >= the two on the right.
        rates = [bar(0, 1, 0, 0), bar(0, 2, 0, 0), bar(0, 5, 0, 0), bar(0, 2, 0, 0), bar(0, 5, 0, 0)]
        self.assertTrue(_is_swing_high(rates, 2, 2))  # right includes an equal high (allowed)
        rates = [bar(0, 6, 0, 0), bar(0, 2, 0, 0), bar(0, 5, 0, 0), bar(0, 2, 0, 0), bar(0, 1, 0, 0)]
        self.assertFalse(_is_swing_high(rates, 2, 2))  # left bar 0 is higher -> not strict
        rates = [bar(0, 1, 0, 0), bar(0, 2, 0, 0), bar(0, 5, 0, 0), bar(0, 2, 0, 0), bar(0, 5.5, 0, 0)]
        self.assertFalse(_is_swing_high(rates, 2, 2))  # right bar 4 is higher than pivot

    def test_swing_low_strength_two(self):
        rates = [bar(0, 0.5, 9, 0.5), bar(0, 0.5, 8, 0.5), bar(0, 0.5, 5, 0.5), bar(0, 0.5, 8, 0.5), bar(0, 0.5, 5, 0.5)]
        self.assertTrue(_is_swing_low(rates, 2, 2))
        rates = [bar(0, 0.5, 4, 0.5), bar(0, 0.5, 8, 0.5), bar(0, 0.5, 5, 0.5), bar(0, 0.5, 8, 0.5), bar(0, 0.5, 9, 0.5)]
        self.assertFalse(_is_swing_low(rates, 2, 2))


# ===========================================================================
# Tests: structure state machine (BOS / CHoCH / recency / separate strengths)
# ===========================================================================
class StructureStateMachineTests(unittest.TestCase):
    def test_bull_bos_then_bear_choch_then_bear_bos(self):
        bars = structure_bars()
        cfg = cfg_basic()
        atr = ONES(len(bars))

        expected_by_prefix = {
            3: 0, 4: 0, 5: 0, 6: 0,   # pivot high 14.8 confirmed at k=3, no break through bar 5
            7: 1, 8: 1, 9: 1, 10: 1, 11: 1,  # bull break at bar 6 -> bias +1
            12: -1, 13: -1, 14: -1, 15: -1,  # CHoCH bear at bar 11 -> bias -1
        }
        for n, exp_bias in expected_by_prefix.items():
            ok, st = run_ref(bars[:n], atr[:n], cfg)
            self.assertTrue(ok, f"n={n}")
            self.assertTrue(st.valid, f"n={n}")
            self.assertEqual(st.bias, exp_bias, f"n={n}")

    def test_internal_break_recency_boundary(self):
        bars = structure_bars()
        atr = ONES(len(bars))
        # Prefix n=8: last break +1 at index 6 (bar 7 adds no break);
        # threshold = n-1-triggerBars = 7-triggerBars.
        for trigger_bars, expected in [(0, False), (1, True), (2, True), (6, True), (100, True)]:
            ok, st = run_ref(bars[:8], atr[:8], cfg_basic(triggerBars=trigger_bars))
            self.assertTrue(ok)
            self.assertEqual(st.bullInternalTrigger, expected, f"triggerBars={trigger_bars}")
            self.assertFalse(st.bearInternalTrigger, f"triggerBars={trigger_bars}")

        # Prefix n=13: last break -1 at index 11 (bar 12 adds no break);
        # threshold = n-1-triggerBars = 12-triggerBars.
        for trigger_bars, expected in [(0, False), (1, True), (2, True), (5, True), (100, True)]:
            ok, st = run_ref(bars[:13], atr[:13], cfg_basic(triggerBars=trigger_bars))
            self.assertTrue(ok)
            self.assertEqual(st.bearInternalTrigger, expected, f"triggerBars={trigger_bars}")
            self.assertFalse(st.bullInternalTrigger, f"triggerBars={trigger_bars}")

        # Break on the very last bar (prefix n=7 / n=12): any triggerBars >= 0 qualifies.
        for trigger_bars in (0, 1, 6, 7, 100):
            ok, st = run_ref(bars[:7], atr[:7], cfg_basic(triggerBars=trigger_bars))
            self.assertTrue(ok)
            self.assertTrue(st.bullInternalTrigger, f"triggerBars={trigger_bars}")
            self.assertFalse(st.bearInternalTrigger, f"triggerBars={trigger_bars}")
        for trigger_bars in (0, 1, 5, 6, 100):
            ok, st = run_ref(bars[:12], atr[:12], cfg_basic(triggerBars=trigger_bars))
            self.assertTrue(ok)
            self.assertTrue(st.bearInternalTrigger, f"triggerBars={trigger_bars}")
            self.assertFalse(st.bullInternalTrigger, f"triggerBars={trigger_bars}")

        # No break yet (n=6): neither internal trigger, for any triggerBars.
        for trigger_bars in (0, 1, 5):
            ok, st = run_ref(bars[:6], atr[:6], cfg_basic(triggerBars=trigger_bars))
            self.assertTrue(ok)
            self.assertFalse(st.bullInternalTrigger)
            self.assertFalse(st.bearInternalTrigger)

    def test_internal_trigger_bars_above_history_length(self):
        bars = structure_bars()
        atr = ONES(len(bars))
        ok, st = run_ref(bars, atr, cfg_basic(triggerBars=100000))
        self.assertTrue(ok)
        # Last break is bearish at bar 14; with triggerBars > n-1 the threshold is negative.
        self.assertFalse(st.bullInternalTrigger)
        self.assertTrue(st.bearInternalTrigger)

    def test_major_and_internal_strengths_are_independent(self):
        bars = structure_bars()[:7]
        atr = ONES(len(bars))
        # Major strength 1 breaks out at bar 6; internal strength 3 has no pivot yet
        # (n=7 is exactly the minimum 2*3+1), so no internal break/trigger.
        ok, st = run_ref(bars, atr, cfg_basic(swingLookback=1, internalLookback=3))
        self.assertTrue(ok)
        self.assertEqual(st.bias, 1)
        self.assertTrue(st.bullInternalTrigger is False)
        self.assertFalse(st.bearInternalTrigger)

        # Same major bias, internal strength 1 -> internal break at bar 6 is recent.
        ok, st = run_ref(bars, atr, cfg_basic(swingLookback=1, internalLookback=1))
        self.assertTrue(ok)
        self.assertEqual(st.bias, 1)
        self.assertTrue(st.bullInternalTrigger)
        self.assertFalse(st.bearInternalTrigger)

    def test_bias_zero_when_no_break(self):
        # Flat bars: pivots exist (non-strict right) but closes never exceed the active high.
        bars = [bar(10, 10, 10, 10) for _ in range(20)]
        ok, st = run_ref(bars, ONES(20), cfg_basic())
        self.assertTrue(ok)
        self.assertEqual(st.bias, 0)
        self.assertFalse(st.longAllowed)
        self.assertFalse(st.shortAllowed)

    def test_close_equal_to_level_is_not_a_break(self):
        # Swing high 15.0 at bar 2; close exactly 15.0 later must NOT trigger a break.
        bars = [
            bar(9.6, 10.0, 9.0, 9.5),
            bar(9.5, 12.0, 8.5, 11.0),
            bar(11.0, 15.0, 10.0, 14.0),  # pivot high 15.0 (s=1)
            bar(13.8, 14.2, 9.5, 12.5),   # pivot high 2 confirmed at k=3
            bar(12.5, 15.0, 12.0, 15.0),  # close == 15.0 -> not strictly above
            bar(15.0, 15.0, 14.0, 14.8),
        ]
        ok, st = run_ref(bars, ONES(6), cfg_basic())
        self.assertTrue(ok)
        self.assertEqual(st.bias, 0)
        self.assertFalse(st.bullInternalTrigger)


# ===========================================================================
# Tests: premium / discount and BASIC mode
# ===========================================================================
class PremiumDiscountTests(unittest.TestCase):
    def test_discount_when_close_below_equilibrium(self):
        bars = [
            bar(10.5, 12.0, 10.0, 11.0),
            bar(11.0, 11.5, 9.0, 10.0),
            bar(10.0, 10.8, 8.0, 8.5),
            bar(8.5, 11.0, 8.5, 10.5),
            bar(10.5, 10.5, 9.5, 9.9),
        ]
        ok, st = run_ref(bars, ONES(5), cfg_basic(rangeLookback=50))
        self.assertTrue(ok)
        self.assertEqual(st.rangeHigh, 12.0)
        self.assertEqual(st.rangeLow, 8.0)
        self.assertEqual(st.equilibrium, 10.0)
        self.assertTrue(st.discount)
        self.assertFalse(st.premium)
        self.assertEqual(st.longAllowed, st.bias == 1 and st.discount)
        self.assertEqual(st.shortAllowed, st.bias == -1 and st.premium)

    def test_premium_when_close_above_equilibrium(self):
        bars = [
            bar(10.5, 12.0, 10.0, 11.0),
            bar(11.0, 11.5, 9.0, 10.0),
            bar(10.0, 10.8, 8.0, 8.5),
            bar(8.5, 11.0, 8.5, 10.5),
            bar(10.1, 10.6, 9.9, 10.5),
        ]
        ok, st = run_ref(bars, ONES(5), cfg_basic(rangeLookback=50))
        self.assertTrue(ok)
        self.assertEqual(st.equilibrium, 10.0)
        self.assertTrue(st.premium)
        self.assertFalse(st.discount)

    def test_close_exactly_at_equilibrium_is_neither(self):
        bars = [
            bar(10.5, 12.0, 10.0, 11.0),
            bar(11.0, 11.5, 9.0, 10.0),
            bar(10.0, 10.8, 8.0, 8.5),
            bar(8.5, 11.0, 8.5, 10.5),
            bar(10.5, 10.5, 9.5, 10.0),
        ]
        ok, st = run_ref(bars, ONES(5), cfg_basic(rangeLookback=50))
        self.assertTrue(ok)
        self.assertEqual(st.equilibrium, 10.0)
        self.assertFalse(st.discount)
        self.assertFalse(st.premium)
        self.assertFalse(st.longAllowed)
        self.assertFalse(st.shortAllowed)

    def test_rolling_window_uses_only_last_range_lookback_bars(self):
        bars = [
            bar(50.0, 100.0, 1.0, 50.0),   # outside the 4-bar window
            bar(50.0, 60.0, 40.0, 45.0),
            bar(45.0, 55.0, 35.0, 50.0),
            bar(40.0, 42.0, 38.0, 39.0),
            bar(39.0, 11.5, 8.5, 9.2),    # window starts here
            bar(9.2, 12.0, 8.4, 9.0),     # window high 12.0
            bar(9.0, 10.0, 8.0, 9.5),     # window low 8.0
            bar(9.5, 9.8, 8.8, 9.0),
        ]
        ok, st = run_ref(bars, ONES(8), cfg_basic(rangeLookback=4))
        self.assertTrue(ok)
        self.assertEqual(st.rangeHigh, 12.0)
        self.assertEqual(st.rangeLow, 8.0)
        self.assertEqual(st.equilibrium, 10.0)
        self.assertTrue(st.discount)
        self.assertFalse(st.premium)

        # Exactly the same flags with rangeLookback > n (window clipped to all bars):
        # here the early extremes are inside the window, so they change the range.
        ok, st2 = run_ref(bars, ONES(8), cfg_basic(rangeLookback=1000))
        self.assertTrue(ok)
        self.assertEqual(st2.rangeHigh, 100.0)
        self.assertEqual(st2.rangeLow, 1.0)
        self.assertEqual(st2.equilibrium, 50.5)
        self.assertTrue(st2.discount)
        self.assertFalse(st2.premium)


# ===========================================================================
# Tests: order blocks
# ===========================================================================
class OrderBlockTests(unittest.TestCase):
    def test_bull_ob_retest_positive(self):
        ok, st = run_ref(ob_bars(True), ONES(8), cfg_basic())
        self.assertTrue(ok)
        self.assertTrue(st.bullZoneRetest)
        self.assertFalse(st.bearZoneRetest)

    def test_bull_ob_no_retest_in_window_negative(self):
        ok, st = run_ref(ob_bars(False), ONES(8), cfg_basic())
        self.assertTrue(ok)
        self.assertFalse(st.bullZoneRetest)
        self.assertFalse(st.bearZoneRetest)

    def test_retest_window_is_last_retest_bars_only(self):
        # Negative fixture: bar 3 (formation+1) touches the zone [9.0, 10.5] but
        # bars 5..7 do not. With retestBars=3 -> false; widening to 6 includes bar 3.
        atr = ONES(8)
        ok, st = run_ref(ob_bars(False), atr, cfg_basic(retestBars=3))
        self.assertTrue(ok)
        self.assertFalse(st.bullZoneRetest)

        ok, st = run_ref(ob_bars(False), atr, cfg_basic(retestBars=6))
        self.assertTrue(ok)
        self.assertTrue(st.bullZoneRetest)

        ok, st = run_ref(ob_bars(False), atr, cfg_basic(retestBars=100000))
        self.assertTrue(ok)
        self.assertTrue(st.bullZoneRetest)

        # retestBars=0 -> no bars checked, even for the positive fixture.
        ok, st = run_ref(ob_bars(True), atr, cfg_basic(retestBars=0))
        self.assertTrue(ok)
        self.assertFalse(st.bullZoneRetest)

    def test_ob_displacement_uses_formation_bar_atr(self):
        rates = ob_bars(True)
        # displacement = close[2] - low[1] = 11.5 - 9.0 = 2.5
        atr = [1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0]

        ok, st = run_ref(rates, atr, cfg_basic(displacementAtr=2.5))
        self.assertTrue(ok)
        self.assertTrue(st.bullZoneRetest)  # boundary: 2.5 >= 2.5

        ok, st = run_ref(rates, atr, cfg_basic(displacementAtr=2.5001))
        self.assertTrue(ok)
        self.assertFalse(st.bullZoneRetest)

        # Higher ATR on the formation bar raises the hurdle.
        atr2 = [1.0, 1.0, 2.0, 1.0, 1.0, 1.0, 1.0, 1.0]
        ok, st = run_ref(rates, atr2, cfg_basic(displacementAtr=1.25))
        self.assertTrue(ok)
        self.assertTrue(st.bullZoneRetest)  # 2.5 >= 1.25*2.0
        ok, st = run_ref(rates, atr2, cfg_basic(displacementAtr=1.3))
        self.assertTrue(ok)
        self.assertFalse(st.bullZoneRetest)  # 2.5 < 2.6

        ok, st = run_ref(rates, atr2, cfg_basic(displacementAtr=100.0))
        self.assertTrue(ok)
        self.assertFalse(st.bullZoneRetest)

    def test_ob_requires_opposite_colour_candle(self):
        rates = list(ob_bars(True))
        # Bar 1 becomes a doji (close == open == 9.5): not bearish -> no bull OB.
        rates[1] = bar(9.5, 10.5, 9.0, 9.5)
        ok, st = run_ref(rates, ONES(8), cfg_basic())
        self.assertTrue(ok)
        self.assertFalse(st.bullZoneRetest)

        rates = list(ob_bars(True))
        # Bar 1 becomes bullish: not a bearish OB candle.
        rates[1] = bar(9.2, 10.5, 9.0, 9.5)
        ok, st = run_ref(rates, ONES(8), cfg_basic())
        self.assertTrue(ok)
        self.assertFalse(st.bullZoneRetest)

    def test_invalid_atr_skips_ob_candidate_without_invalidating_result(self):
        rates = ob_bars(True)
        for bad in (0.0, -1.0, float("nan"), float("inf"), float("-inf")):
            atr = [1.0, 1.0, bad, 1.0, 1.0, 1.0, 1.0, 1.0]
            ok, st = run_ref(rates, atr, cfg_basic())
            self.assertTrue(ok, f"atr[2]={bad}")
            self.assertTrue(st.valid, f"atr[2]={bad}")
            self.assertFalse(st.bullZoneRetest, f"atr[2]={bad}")

        # All-zero ATR (e.g. SuperTrend warm-up): no OB recognized, evaluation stays valid.
        ok, st = run_ref(rates, [0.0] * 8, cfg_basic())
        self.assertTrue(ok)
        self.assertTrue(st.valid)
        self.assertFalse(st.bullZoneRetest)

        # Invalid ATR on bars that are not OB formation bars does not matter.
        atr = [0.0, float("nan"), 1.0, 0.0, float("inf"), 0.0, -5.0, float("nan")]
        ok, st = run_ref(rates, atr, cfg_basic())
        self.assertTrue(ok)
        self.assertTrue(st.valid)
        self.assertTrue(st.bullZoneRetest)

    def test_bull_ob_mirrors_to_bear_ob(self):
        cfg = cfg_basic()
        atr = ONES(8)
        ok, st = run_ref(ob_bars(True), atr, cfg)
        self.assertTrue(ok)
        ok, mst = run_ref(mirror_bars(ob_bars(True)), atr, cfg)
        self.assertTrue(ok)
        self.assertTrue(mst.bearZoneRetest)
        self.assertFalse(mst.bullZoneRetest)

        ok, st = run_ref(ob_bars(False), atr, cfg)
        self.assertTrue(ok)
        ok, mst = run_ref(mirror_bars(ob_bars(False)), atr, cfg)
        self.assertTrue(ok)
        self.assertFalse(mst.bearZoneRetest)
        self.assertFalse(mst.bullZoneRetest)


# ===========================================================================
# Tests: fair value gaps
# ===========================================================================
class FairValueGapTests(unittest.TestCase):
    FVG_CFG = dict(displacementAtr=100.0)  # isolate FVG from order blocks

    def test_bull_fvg_retest_positive(self):
        ok, st = run_ref(fvg_bars(True), ONES(7), cfg_basic(**self.FVG_CFG))
        self.assertTrue(ok)
        self.assertTrue(st.bullZoneRetest)
        self.assertFalse(st.bearZoneRetest)

    def test_bull_fvg_no_retest_in_window_negative(self):
        ok, st = run_ref(fvg_bars(False), ONES(7), cfg_basic(**self.FVG_CFG))
        self.assertTrue(ok)
        self.assertFalse(st.bullZoneRetest)
        self.assertFalse(st.bearZoneRetest)

    def test_fvg_retest_window_boundaries(self):
        atr = ONES(7)
        # Negative fixture: bar 3 (formation+1) touches the FVG [10.6, 10.8].
        ok, st = run_ref(fvg_bars(False), atr, cfg_basic(retestBars=3, **self.FVG_CFG))
        self.assertTrue(ok)
        self.assertFalse(st.bullZoneRetest)

        ok, st = run_ref(fvg_bars(False), atr, cfg_basic(retestBars=6, **self.FVG_CFG))
        self.assertTrue(ok)
        self.assertTrue(st.bullZoneRetest)

        ok, st = run_ref(fvg_bars(False), atr, cfg_basic(retestBars=100000, **self.FVG_CFG))
        self.assertTrue(ok)
        self.assertTrue(st.bullZoneRetest)

        ok, st = run_ref(fvg_bars(True), atr, cfg_basic(retestBars=0, **self.FVG_CFG))
        self.assertTrue(ok)
        self.assertFalse(st.bullZoneRetest)

    def test_fvg_invalidation_strict_far_edge_close(self):
        # close[4] < 10.6 invalidates the bullish FVG; == 10.6 does not.
        atr = ONES(8)
        for close4, expected in [(10.3, False), (10.5, False), (10.6, True), (10.7, True)]:
            ok, st = run_ref(fvg_invalidation_bars(close4), atr, cfg_basic(**self.FVG_CFG))
            self.assertTrue(ok, f"close4={close4}")
            self.assertEqual(st.bullZoneRetest, expected, f"close4={close4}")

    def test_fvg_invalidation_is_permanent(self):
        # close[4] = 10.5 invalidates; later bars recover above 10.6 and retest
        # the zone, yet the zone must stay invalid.
        rates = fvg_invalidation_bars(10.5)
        ok, st = run_ref(rates, ONES(8), cfg_basic(**self.FVG_CFG))
        self.assertTrue(ok)
        self.assertFalse(st.bullZoneRetest)
        # last close is well above the zone and bar 5 is inside the last-3 window,
        # so only the earlier invalidation can explain the rejection.
        self.assertGreater(rates[-1].close, 10.8)
        self.assertLessEqual(rates[5].low, 10.8)
        self.assertGreaterEqual(rates[5].high, 10.6)

    def test_fvg_gap_must_be_strict(self):
        # With low[2] == high[0] the gap is not strict -> no FVG and no retest.
        rates = list(fvg_bars(True))
        rates[2] = bar(10.1, 11.8, 10.6, 11.6)  # low 10.6 == high[0] 10.6
        ok, st = run_ref(rates, ONES(7), cfg_basic(**self.FVG_CFG))
        self.assertTrue(ok)
        self.assertFalse(st.bullZoneRetest)

    def test_fvg_does_not_depend_on_atr(self):
        rates = fvg_bars(True)
        for atr in ([0.0] * 7, [-1.0] * 7, [float("nan")] * 7, [float("inf")] * 7):
            ok, st = run_ref(rates, atr, cfg_basic(**self.FVG_CFG))
            self.assertTrue(ok)
            self.assertTrue(st.valid)
            self.assertTrue(st.bullZoneRetest)

    def test_bull_fvg_mirrors_to_bear_fvg(self):
        cfg = cfg_basic(**self.FVG_CFG)
        atr = ONES(7)
        ok, mst = run_ref(mirror_bars(fvg_bars(True)), atr, cfg)
        self.assertTrue(ok)
        self.assertTrue(mst.bearZoneRetest)
        self.assertFalse(mst.bullZoneRetest)

        ok, mst = run_ref(mirror_bars(fvg_bars(False)), atr, cfg)
        self.assertTrue(ok)
        self.assertFalse(mst.bearZoneRetest)
        self.assertFalse(mst.bullZoneRetest)

    def test_bear_fvg_invalidation_mirrors_bull(self):
        cfg = cfg_basic(**self.FVG_CFG)
        atr = ONES(8)
        for close4, expected in [(10.3, False), (10.6, True)]:
            ok, st = run_ref(mirror_bars(fvg_invalidation_bars(close4)), atr, cfg)
            self.assertTrue(ok, f"close4={close4}")
            self.assertEqual(st.bearZoneRetest, expected, f"close4={close4}")


# ===========================================================================
# Tests: modes (OFF / BASIC / STRICT)
# ===========================================================================
class ModeAndStrictTests(unittest.TestCase):
    def test_mode_off_allows_both_even_with_invalid_inputs(self):
        cfg = SmcConfig(
            mode=SMC_MODE_OFF,
            swingLookback=-5,
            internalLookback=0,
            rangeLookback=-1,
            zoneLookback=-3,
            retestBars=-1,
            triggerBars=-1,
            displacementAtr=float("nan"),
        )
        for rates, atr in [([], []), (structure_bars(), [])]:
            st = SmcState(
                valid=False, bias=7, rangeHigh=99.0, rangeLow=88.0, equilibrium=77.0,
                discount=True, premium=True, bullZoneRetest=True, bearZoneRetest=True,
                bullInternalTrigger=True, bearInternalTrigger=True,
                longAllowed=False, shortAllowed=False,
            )
            ok = evaluate(rates, atr, cfg, st)
            self.assertTrue(ok)
            self.assertTrue(st.valid)
            self.assertTrue(st.longAllowed)
            self.assertTrue(st.shortAllowed)
            # Diagnostics are reset to neutral values.
            self.assertEqual(st.bias, 0)
            self.assertEqual(st.rangeHigh, 0.0)
            self.assertEqual(st.rangeLow, 0.0)
            self.assertEqual(st.equilibrium, 0.0)
            self.assertFalse(st.discount)
            self.assertFalse(st.premium)
            self.assertFalse(st.bullZoneRetest)
            self.assertFalse(st.bearZoneRetest)
            self.assertFalse(st.bullInternalTrigger)
            self.assertFalse(st.bearInternalTrigger)

    def test_off_accepts_empty_arrays_with_default_config(self):
        ok, st = run_ref([], [], SmcConfig(mode=SMC_MODE_OFF))
        self.assertTrue(ok)
        self.assertTrue(st.valid)
        self.assertTrue(st.longAllowed and st.shortAllowed)

    def test_unknown_mode_is_blocked(self):
        ok, st = run_ref(structure_bars(), ONES(15), SmcConfig(mode=99))
        self.assertFalse(ok)
        self._assert_blocked(st)

    @staticmethod
    def _assert_blocked(st: SmcState):
        assert st.valid is False
        assert st.bias == 0
        assert st.rangeHigh == 0.0 and st.rangeLow == 0.0 and st.equilibrium == 0.0
        assert st.discount is False and st.premium is False
        assert st.bullZoneRetest is False and st.bearZoneRetest is False
        assert st.bullInternalTrigger is False and st.bearInternalTrigger is False
        assert st.longAllowed is False and st.shortAllowed is False

    def test_strict_full_alignment_long(self):
        bars = strict_bull_bars(True)
        atr = ONES(14)
        cfg = cfg_strict(triggerBars=3)

        ok, st = run_ref(bars, atr, cfg)
        self.assertTrue(ok)
        self.assertTrue(st.valid)
        self.assertEqual(st.bias, 1)
        self.assertEqual(st.rangeHigh, 27.0)
        self.assertEqual(st.rangeLow, 12.0)
        self.assertEqual(st.equilibrium, 19.5)
        self.assertTrue(st.discount)
        self.assertFalse(st.premium)
        self.assertTrue(st.bullZoneRetest)
        self.assertFalse(st.bearZoneRetest)
        self.assertTrue(st.bullInternalTrigger)
        self.assertFalse(st.bearInternalTrigger)
        self.assertTrue(st.longAllowed)
        self.assertFalse(st.shortAllowed)

        # Same data in BASIC mode: long allowed as well.
        ok, bst = run_ref(bars, atr, cfg_basic(triggerBars=3))
        self.assertTrue(ok)
        self.assertTrue(bst.longAllowed)
        self.assertFalse(bst.shortAllowed)

    def test_strict_blocks_without_zone_retest_while_basic_allows(self):
        bars = strict_bull_bars(False)
        atr = ONES(14)

        ok, bst = run_ref(bars, atr, cfg_basic(triggerBars=3))
        self.assertTrue(ok)
        self.assertEqual(bst.bias, 1)
        self.assertTrue(bst.discount)
        self.assertFalse(bst.bullZoneRetest)
        self.assertTrue(bst.longAllowed)   # BASIC ignores zones/internal
        self.assertFalse(bst.shortAllowed)

        ok, sst = run_ref(bars, atr, cfg_strict(triggerBars=3))
        self.assertTrue(ok)
        self.assertTrue(sst.valid)
        self.assertEqual(sst.bias, 1)
        self.assertTrue(sst.discount)
        self.assertTrue(sst.bullInternalTrigger)
        self.assertFalse(sst.bullZoneRetest)
        self.assertFalse(sst.longAllowed)
        self.assertFalse(sst.shortAllowed)

    def test_strict_blocks_without_recent_internal_trigger_while_basic_allows(self):
        bars = strict_bull_bars(True)
        atr = ONES(14)

        # triggerBars=0: threshold = n-1-0 = 13; last internal break was at bar 12.
        ok, bst = run_ref(bars, atr, cfg_basic(triggerBars=0))
        self.assertTrue(ok)
        self.assertTrue(bst.discount)
        self.assertTrue(bst.bullZoneRetest)
        self.assertFalse(bst.bullInternalTrigger)
        self.assertTrue(bst.longAllowed)

        ok, sst = run_ref(bars, atr, cfg_strict(triggerBars=0))
        self.assertTrue(ok)
        self.assertTrue(sst.valid)
        self.assertTrue(sst.bullZoneRetest)
        self.assertFalse(sst.bullInternalTrigger)
        self.assertFalse(sst.longAllowed)
        self.assertFalse(sst.shortAllowed)

        # triggerBars=1 -> threshold = 12 -> break at 12 qualifies -> STRICT allows long.
        ok, sst = run_ref(bars, atr, cfg_strict(triggerBars=1))
        self.assertTrue(ok)
        self.assertTrue(sst.bullInternalTrigger)
        self.assertTrue(sst.longAllowed)

    def test_strict_trigger_recency_across_extended_history(self):
        bars = strict_bull_bars_extended()  # n=16, last internal break at bar 12
        atr = ONES(16)
        # threshold = 15 - triggerBars: triggerBars=2 -> 13 (too old), 3 -> 12 (still valid).
        for trigger_bars, expected in [(0, False), (2, False), (3, True), (10, True)]:
            ok, bst = run_ref(bars, atr, cfg_basic(triggerBars=trigger_bars))
            self.assertTrue(ok)
            self.assertEqual(bst.bullInternalTrigger, expected, f"triggerBars={trigger_bars}")
            self.assertFalse(bst.bearInternalTrigger, f"triggerBars={trigger_bars}")

        # With retestBars=6 the OB retest at bar 11 stays inside the window at n=16.
        ok, sst = run_ref(bars, atr, cfg_strict(triggerBars=3, retestBars=6))
        self.assertTrue(ok)
        self.assertTrue(sst.bullZoneRetest)
        self.assertTrue(sst.bullInternalTrigger)
        self.assertTrue(sst.longAllowed)

        ok, sst = run_ref(bars, atr, cfg_strict(triggerBars=2, retestBars=6))
        self.assertTrue(ok)
        self.assertFalse(sst.bullInternalTrigger)
        self.assertFalse(sst.longAllowed)

    def test_strict_bearish_alignment_via_mirror(self):
        bars = mirror_bars(strict_bull_bars(True))
        atr = ONES(14)
        ok, sst = run_ref(bars, atr, cfg_strict(triggerBars=3))
        self.assertTrue(ok)
        self.assertTrue(sst.valid)
        self.assertEqual(sst.bias, -1)
        self.assertEqual(sst.equilibrium, 20.0 - 19.5)
        self.assertTrue(sst.premium)
        self.assertFalse(sst.discount)
        self.assertTrue(sst.bearZoneRetest)
        self.assertFalse(sst.bullZoneRetest)
        self.assertTrue(sst.bearInternalTrigger)
        self.assertFalse(sst.bullInternalTrigger)
        self.assertFalse(sst.longAllowed)
        self.assertTrue(sst.shortAllowed)

        ok, bst = run_ref(bars, atr, cfg_basic(triggerBars=3))
        self.assertTrue(ok)
        self.assertFalse(bst.longAllowed)
        self.assertTrue(bst.shortAllowed)

    def test_strict_needs_bias_direction_consistency(self):
        # Bullish alignment data evaluated with a bearish final close is not a short setup.
        bars = mirror_bars(strict_bull_bars(True))
        atr = ONES(14)
        ok, sst = run_ref(bars, atr, cfg_strict(triggerBars=3))
        self.assertTrue(ok)
        self.assertEqual(sst.bias, -1)
        self.assertFalse(sst.longAllowed)
        self.assertTrue(sst.shortAllowed)


# ===========================================================================
# Tests: bounds, validation and defensive behaviour
# ===========================================================================
class BoundsAndValidationTests(unittest.TestCase):
    @staticmethod
    def _assert_blocked(st: SmcState):
        ModeAndStrictTests._assert_blocked(st)

    def test_minimum_history_for_both_structure_machines(self):
        # Default strengths 5 and 2 -> minimum n = max(2*5+1, 2*2+1) = 11.
        for n in range(0, 11):
            rates = [bar(10, 11, 9, 10) for _ in range(n)]
            atr = [1.0] * n
            ok, st = run_ref(rates, atr, cfg_basic(swingLookback=5, internalLookback=2, rangeLookback=50))
            self.assertFalse(ok, f"n={n}")
            self._assert_blocked(st)

        rates = [bar(10, 11, 9, 10) for _ in range(11)]
        ok, st = run_ref(rates, ONES(11), cfg_basic(swingLookback=5, internalLookback=2, rangeLookback=50))
        self.assertTrue(ok)
        self.assertTrue(st.valid)
        self.assertEqual(st.bias, 0)
        self.assertFalse(st.longAllowed)
        self.assertFalse(st.shortAllowed)

    def test_minimum_history_depends_on_the_larger_strength(self):
        # internalLookback=4 -> minimum n = 9 even though swingLookback=1 only needs 3.
        for lookback in (1, 4):
            for n in range(0, 2 * lookback + 1):
                rates = [bar(10, 11, 9, 10) for _ in range(n)]
                cfg = cfg_basic(swingLookback=1, internalLookback=lookback)
                ok, st = run_ref(rates, [1.0] * n, cfg)
                self.assertFalse(ok, f"internalLookback={lookback} n={n}")
                self._assert_blocked(st)
            n = 2 * lookback + 1
            rates = [bar(10, 11, 9, 10) for _ in range(n)]
            cfg = cfg_basic(swingLookback=1, internalLookback=lookback)
            ok, st = run_ref(rates, [1.0] * n, cfg)
            self.assertTrue(ok, f"internalLookback={lookback} n={n}")
            self.assertTrue(st.valid)

        # swingLookback=4, internalLookback=1 -> minimum n = 9.
        for n in range(0, 9):
            rates = [bar(10, 11, 9, 10) for _ in range(n)]
            ok, st = run_ref(rates, [1.0] * n, cfg_basic(swingLookback=4, internalLookback=1))
            self.assertFalse(ok, f"n={n}")
            self._assert_blocked(st)
        ok, st = run_ref([bar(10, 11, 9, 10) for _ in range(9)], ONES(9), cfg_basic(swingLookback=4, internalLookback=1))
        self.assertTrue(ok)

    def test_zero_break_at_exact_structural_minimum(self):
        # n = 3 with strength 1: only one pivot can be confirmed on the last bar
        # and (by the strict-left rule) cannot be broken on that same bar.
        bars = [bar(10, 10, 9, 9.5), bar(9.5, 12, 8.5, 11), bar(11, 15, 10, 14.9)]
        ok, st = run_ref(bars, ONES(3), cfg_basic(swingLookback=1, internalLookback=1))
        self.assertTrue(ok)
        self.assertEqual(st.bias, 0)
        self.assertFalse(st.bullInternalTrigger)
        self.assertFalse(st.bearInternalTrigger)

    def test_zone_lookback_greater_than_n_is_clipped(self):
        # fvg_bars positive relies on FVG at formation 2; zoneLookback=1000 must clip to 0.
        ok, st = run_ref(fvg_bars(True), ONES(7), cfg_basic(zoneLookback=1000, displacementAtr=100.0))
        self.assertTrue(ok)
        self.assertTrue(st.valid)
        self.assertTrue(st.bullZoneRetest)

        # zoneLookback=0 -> scan window is only anchor i = n-1 which has no j=i+1 -> no zones.
        ok, st = run_ref(fvg_bars(True), ONES(7), cfg_basic(zoneLookback=0, displacementAtr=100.0))
        self.assertTrue(ok)
        self.assertFalse(st.bullZoneRetest)

    def test_zone_scan_window_limits_old_formations(self):
        # OB fixture: OB anchor is bar 1 (formation 2) out of n=8 -> n-1-zoneLookback.
        atr = ONES(8)
        # zoneLookback=5 -> zoneStart = 7-5 = 2 -> anchor bar 1 is outside the window.
        ok, st = run_ref(ob_bars(True), atr, cfg_basic(zoneLookback=5))
        self.assertTrue(ok)
        self.assertFalse(st.bullZoneRetest)
        # zoneLookback=6 -> zoneStart = 1 -> anchor bar 1 is inside the window.
        ok, st = run_ref(ob_bars(True), atr, cfg_basic(zoneLookback=6))
        self.assertTrue(ok)
        self.assertTrue(st.bullZoneRetest)

    def test_retest_bars_and_trigger_bars_greater_than_n(self):
        ok, st = run_ref(ob_bars(False), ONES(8), cfg_basic(retestBars=1000000))
        self.assertTrue(ok)
        self.assertTrue(st.bullZoneRetest)

        bars = strict_bull_bars(True)
        ok, st = run_ref(bars, ONES(14), cfg_basic(triggerBars=1000000))
        self.assertTrue(ok)
        self.assertTrue(st.bullInternalTrigger)
        self.assertFalse(st.bearInternalTrigger)

    def test_atr_length_mismatch_is_blocked(self):
        bars = ob_bars(True)
        for atr in ([], [1.0] * 7, [1.0] * 9):
            ok, st = run_ref(bars, atr, cfg_basic())
            self.assertFalse(ok)
            self._assert_blocked(st)

    def test_invalid_parameters_are_blocked(self):
        bars = structure_bars()
        atr = ONES(len(bars))
        bad_cfgs = [
            dict(swingLookback=0),
            dict(swingLookback=-1),
            dict(internalLookback=0),
            dict(internalLookback=-2),
            dict(rangeLookback=0),
            dict(rangeLookback=-5),
            dict(zoneLookback=-1),
            dict(retestBars=-1),
            dict(triggerBars=-1),
            dict(displacementAtr=-0.01),
            dict(displacementAtr=float("nan")),
            dict(displacementAtr=float("inf")),
            dict(displacementAtr=float("-inf")),
        ]
        for override in bad_cfgs:
            cfg = cfg_basic(**override)
            ok, st = run_ref(bars, atr, cfg)
            self.assertFalse(ok, str(override))
            self._assert_blocked(st)
            cfg = cfg_strict(**override)
            ok, st = run_ref(bars, atr, cfg)
            self.assertFalse(ok, str(override))
            self._assert_blocked(st)

    def test_huge_lookbacks_do_not_overflow_or_crash(self):
        bars = structure_bars()
        atr = ONES(len(bars))
        for override in (
            dict(swingLookback=10 ** 9),
            dict(internalLookback=10 ** 9),
            dict(swingLookback=2 ** 31 - 1, internalLookback=2 ** 31 - 1, rangeLookback=2 ** 31 - 1,
                 zoneLookback=2 ** 31 - 1, retestBars=2 ** 31 - 1, triggerBars=2 ** 31 - 1),
        ):
            ok, st = run_ref(bars, atr, cfg_basic(**override))
            self.assertFalse(ok, str(override))
            self._assert_blocked(st)

    def test_huge_optional_lookbacks_with_valid_strength_are_clipped(self):
        bars = structure_bars()
        atr = ONES(len(bars))
        big = 2 ** 31 - 1
        ok, st = run_ref(
            bars, atr,
            cfg_basic(rangeLookback=big, zoneLookback=big, retestBars=big, triggerBars=big),
        )
        self.assertTrue(ok)
        self.assertTrue(st.valid)
        # Range covers all 15 bars; last break is bearish at index 14 -> bear trigger recent.
        self.assertEqual(st.rangeHigh, 16.0)
        self.assertEqual(st.rangeLow, 5.5)
        self.assertTrue(st.bearInternalTrigger)
        self.assertFalse(st.bullInternalTrigger)

    def test_invalid_ohlc_is_blocked(self):
        good = structure_bars()
        atr = ONES(len(good))
        bad_values = [float("nan"), float("inf"), float("-inf")]
        for idx in (0, 5, 14):
            for field in ("open", "high", "low", "close"):
                for bad in bad_values:
                    rates = list(good)
                    r = rates[idx]
                    rates[idx] = Bar(
                        bad if field == "open" else r.open,
                        bad if field == "high" else r.high,
                        bad if field == "low" else r.low,
                        bad if field == "close" else r.close,
                    )
                    ok, st = run_ref(rates, atr, cfg_basic())
                    self.assertFalse(ok, f"{field} idx={idx} bad={bad}")
                    self._assert_blocked(st)

        rates = list(good)
        rates[3] = bar(13.8, 9.0, 14.2, 12.5)  # high < low
        ok, st = run_ref(rates, atr, cfg_basic())
        self.assertFalse(ok)
        self._assert_blocked(st)

        ok, st = run_ref(good, atr, cfg_basic(displacementAtr=1.0))  # sanity
        self.assertTrue(ok)

    def test_blocked_result_resets_dirty_state(self):
        dirty = SmcState(
            valid=True, bias=1, rangeHigh=5.0, rangeLow=1.0, equilibrium=3.0,
            discount=True, premium=True, bullZoneRetest=True, bearZoneRetest=True,
            bullInternalTrigger=True, bearInternalTrigger=True,
            longAllowed=True, shortAllowed=True,
        )
        ok = evaluate(structure_bars()[:4], ONES(4), cfg_basic(swingLookback=5), dirty)
        self.assertFalse(ok)
        self._assert_blocked(dirty)

    def test_near_zero_zone_with_zero_displacement_still_requires_retest(self):
        # displacementAtr=0 is accepted; OB requires close > high[i] and retest logic still applies.
        ok, st = run_ref(ob_bars(True), ONES(8), cfg_basic(displacementAtr=0.0))
        self.assertTrue(ok)
        self.assertTrue(st.bullZoneRetest)
        ok, st = run_ref(ob_bars(False), ONES(8), cfg_basic(displacementAtr=0.0))
        self.assertTrue(ok)
        self.assertFalse(st.bullZoneRetest)


# ===========================================================================
# Tests: deterministic randomized property checks (symmetry + invariants)
# ===========================================================================
def _random_series(rng: random.Random, n: int) -> Tuple[List[Bar], List[float]]:
    """Random walk on an exact 0.25 grid around 20.0 (values exactly representable)."""
    price = 20.0
    bars: List[Bar] = []
    for _ in range(n):
        o = price
        c = min(24.0, max(16.0, o + rng.choice([-0.75, -0.5, -0.25, 0.0, 0.25, 0.5, 0.75])))
        hi = max(o, c) + rng.choice([0.0, 0.25, 0.5])
        lo = min(o, c) - rng.choice([0.0, 0.25, 0.5])
        bars.append(Bar(o, hi, lo, c))
        price = c
    atr = [rng.choice([0.0, 0.25, 0.5, 1.0, 2.0]) for _ in range(n)]
    return bars, atr


class RandomizedPropertyTests(unittest.TestCase):
    def test_reflection_symmetry_and_invariants(self):
        rng = random.Random(20261228)
        for case in range(400):
            n = rng.randint(1, 70)
            bars, atr = _random_series(rng, n)
            cfg = SmcConfig(
                mode=rng.choice([SMC_MODE_BASIC, SMC_MODE_STRICT]),
                swingLookback=rng.randint(1, 3),
                internalLookback=rng.randint(1, 3),
                rangeLookback=rng.choice([1, 2, 5, n, n + 10, 100]),
                zoneLookback=rng.choice([0, 1, 4, n, n + 20, 100]),
                retestBars=rng.choice([0, 1, 2, 5, n, n + 20]),
                triggerBars=rng.choice([0, 1, 2, 5, n, n + 20]),
                displacementAtr=rng.choice([0.0, 0.5, 1.0, 2.0, 100.0]),
            )
            st = SmcState()
            ok = evaluate(bars, atr, cfg, st)
            mst = SmcState()
            mok = evaluate(mirror_bars(bars), atr, cfg, mst)
            ctx = f"case={case} n={n} cfg={cfg}"

            self.assertEqual(ok, mok, ctx)

            if not ok:
                self.assertFalse(st.valid, ctx)
                self.assertFalse(st.longAllowed or st.shortAllowed, ctx)
                self.assertFalse(st.bullZoneRetest or st.bearZoneRetest, ctx)
                # Mirror must be blocked too.
                self.assertFalse(mst.valid or mst.longAllowed or mst.shortAllowed, ctx)
                continue

            self.assertTrue(st.valid, ctx)
            self.assertTrue(mst.valid, ctx)

            # Mode formulas.
            if cfg.mode == SMC_MODE_BASIC:
                self.assertEqual(st.longAllowed, st.bias == 1 and st.discount, ctx)
                self.assertEqual(st.shortAllowed, st.bias == -1 and st.premium, ctx)
            else:
                self.assertEqual(
                    st.longAllowed,
                    st.bias == 1 and st.discount and st.bullZoneRetest and st.bullInternalTrigger,
                    ctx,
                )
                self.assertEqual(
                    st.shortAllowed,
                    st.bias == -1 and st.premium and st.bearZoneRetest and st.bearInternalTrigger,
                    ctx,
                )
            self.assertFalse(st.longAllowed and st.shortAllowed, ctx)
            self.assertFalse(st.discount and st.premium, ctx)
            self.assertIn(st.bias, (-1, 0, 1), ctx)
            self.assertFalse(st.bullInternalTrigger and st.bearInternalTrigger, ctx)
            self.assertLessEqual(st.rangeLow, st.rangeHigh, ctx)
            self.assertAlmostEqual(st.equilibrium, (st.rangeHigh + st.rangeLow) / 2.0, places=12, msg=ctx)
            if st.rangeHigh > st.rangeLow:
                self.assertEqual(st.discount, bars[-1].close < st.equilibrium, ctx)
                self.assertEqual(st.premium, bars[-1].close > st.equilibrium, ctx)

            # Exact reflection symmetry (grid data are exactly representable in binary).
            self.assertEqual(mst.bias, -st.bias, ctx)
            self.assertEqual(mst.rangeHigh, 20.0 - st.rangeLow, ctx)
            self.assertEqual(mst.rangeLow, 20.0 - st.rangeHigh, ctx)
            self.assertEqual(mst.equilibrium, 20.0 - st.equilibrium, ctx)
            self.assertEqual(mst.discount, st.premium, ctx)
            self.assertEqual(mst.premium, st.discount, ctx)
            self.assertEqual(mst.bullZoneRetest, st.bearZoneRetest, ctx)
            self.assertEqual(mst.bearZoneRetest, st.bullZoneRetest, ctx)
            self.assertEqual(mst.bullInternalTrigger, st.bearInternalTrigger, ctx)
            self.assertEqual(mst.bearInternalTrigger, st.bullInternalTrigger, ctx)
            self.assertEqual(mst.longAllowed, st.shortAllowed, ctx)
            self.assertEqual(mst.shortAllowed, st.longAllowed, ctx)

            # Evaluation is deterministic and overwrites every state field.
            if case % 10 == 0:
                dirty = SmcState(
                    valid=not st.valid, bias=99, rangeHigh=-1.0, rangeLow=-2.0, equilibrium=-3.0,
                    discount=not st.discount, premium=not st.premium,
                    bullZoneRetest=not st.bullZoneRetest, bearZoneRetest=not st.bearZoneRetest,
                    bullInternalTrigger=not st.bullInternalTrigger,
                    bearInternalTrigger=not st.bearInternalTrigger,
                    longAllowed=not st.longAllowed, shortAllowed=not st.shortAllowed,
                )
                ok2 = evaluate(bars, atr, cfg, dirty)
                self.assertTrue(ok2, ctx)
                self.assertEqual(dirty, st, ctx)

    def test_insufficient_history_is_always_blocked(self):
        rng = random.Random(7)
        for case in range(150):
            s = rng.randint(1, 5)
            i = rng.randint(1, 5)
            n = rng.randint(0, max(2 * s + 1, 2 * i + 1) - 1)
            bars, atr = _random_series(rng, n)
            cfg = SmcConfig(
                mode=rng.choice([SMC_MODE_BASIC, SMC_MODE_STRICT]),
                swingLookback=s, internalLookback=i,
                rangeLookback=rng.choice([1, 3, 50]),
                zoneLookback=rng.choice([0, 5, 100]),
                retestBars=rng.choice([0, 1, 5]),
                triggerBars=rng.choice([0, 1, 5]),
                displacementAtr=1.0,
            )
            ok, st = run_ref(bars, atr, cfg)
            self.assertFalse(ok, f"case={case} n={n} cfg={cfg}")
            self.assertFalse(st.valid)
            self.assertFalse(st.longAllowed or st.shortAllowed)


if __name__ == "__main__":
    unittest.main(verbosity=2)
