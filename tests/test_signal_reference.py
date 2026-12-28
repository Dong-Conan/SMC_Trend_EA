#!/usr/bin/env python3
"""Reference tests for the SMC Trend EA signal modules.

This file mirrors, in pure Python, the logic implemented in:
  - src/SuperTrend.mqh  (docs/STRATEGY_SPEC.md section 3.1)
  - src/EmaTrend.mqh    (docs/STRATEGY_SPEC.md sections 3.2 / 3.3, trend part)

It uses only the Python standard library so it can be run with:
    python tests/test_signal_reference.py

The SuperTrend reference is a line-by-line transcription of the MQL5 code
(oldest -> newest non-series bars, Wilder ATR/RMA, final-band ratchet,
close-confirmation flips, warm-up zeros). The tests combine hand-computed
values with deterministic synthetic-data properties (causality / prefix
consistency, flip flags, output sizing, invalid-input rejection).
"""

from __future__ import annotations

import math
import re
import sys
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

# ---------------------------------------------------------------------------
# Constants (mirror Types.mqh / MQL5)
# ---------------------------------------------------------------------------
ST_SOURCE_HL2 = 0
ST_SOURCE_CLOSE = 1

DIR_BUY = 1
DIR_SELL = -1
DIR_NONE = 0

EMPTY_VALUE = sys.float_info.max  # MQL5 EMPTY_VALUE == DBL_MAX
PRICE_SENTINEL_LIMIT = 1.0e300

ROOT = Path(__file__).resolve().parent.parent

Bar = Tuple[float, float, float]  # (high, low, close)


# ---------------------------------------------------------------------------
# SuperTrend reference (mirrors src/SuperTrend.mqh)
# ---------------------------------------------------------------------------
def is_valid_price(value: float) -> bool:
    """Reject NaN, +/-Inf, non-positive prices and EMPTY_VALUE-like sentinels."""
    if not math.isfinite(value):
        return False
    if value <= 0.0:
        return False
    if value == EMPTY_VALUE or value >= PRICE_SENTINEL_LIMIT:
        return False
    return True


def is_valid_bar(bar: Sequence[float]) -> bool:
    high, low, close = bar[0], bar[1], bar[2]
    if not (is_valid_price(high) and is_valid_price(low) and is_valid_price(close)):
        return False
    if high < low:
        return False
    return True


def _true_range(rates: Sequence[Sequence[float]], i: int) -> float:
    high, low = rates[i][0], rates[i][1]
    tr = high - low
    if i > 0:
        prev_close = rates[i - 1][2]
        up = abs(high - prev_close)
        dn = abs(low - prev_close)
        if up > tr:
            tr = up
        if dn > tr:
            tr = dn
    return tr


def supertrend_calculate(
    rates: Sequence[Sequence[float]],
    atr_period: int,
    multiplier: float,
    source: int,
) -> Tuple[bool, List[float], List[float], List[int]]:
    """Mirror CSuperTrend::Calculate.

    Returns (ok, atr, line, dirs). On failure the three output lists are empty
    (the MQL5 code resizes the caller's output arrays to 0 on every failure).
    """
    n = len(rates)
    # --- IsValidInputs ---
    if not isinstance(atr_period, int) or atr_period < 1:
        return False, [], [], []
    if not math.isfinite(multiplier) or multiplier <= 0.0:
        return False, [], [], []
    if source not in (ST_SOURCE_HL2, ST_SOURCE_CLOSE):
        return False, [], [], []
    if n <= 0 or atr_period + 2 > n:
        return False, [], [], []
    for bar in rates:
        if len(bar) < 3 or not is_valid_bar(bar):
            return False, [], [], []

    atr = [0.0] * n
    line = [0.0] * n
    dirs = [DIR_NONE] * n
    i0 = atr_period - 1
    period_d = float(atr_period)

    # 1) + 2 seed: ATR[i0] = average(TR[0..i0])
    tr_sum = 0.0
    for i in range(0, i0 + 1):
        tr_sum += _true_range(rates, i)
    atr[i0] = tr_sum / period_d

    # 2) Wilder smoothing (RMA): ATR[i] = (ATR[i-1]*(period-1) + TR[i]) / period
    for i in range(i0 + 1, n):
        atr[i] = (atr[i - 1] * (period_d - 1.0) + _true_range(rates, i)) / period_d

    # 3) Basic/final bands + direction
    final_upper = 0.0
    final_lower = 0.0
    direction = DIR_NONE
    for i in range(i0, n):
        high, low, close = rates[i][0], rates[i][1], rates[i][2]
        src = close if source == ST_SOURCE_CLOSE else (high + low) * 0.5
        basic_upper = src + multiplier * atr[i]
        basic_lower = src - multiplier * atr[i]
        if not (math.isfinite(basic_upper) and math.isfinite(basic_lower)):
            return False, [], [], []
        if i == i0:
            direction = DIR_SELL
            final_upper = basic_upper
            final_lower = basic_lower
            line[i] = final_upper
        else:
            prev_close = rates[i - 1][2]
            prev_upper = final_upper
            prev_lower = final_lower
            fu = basic_upper
            if not (basic_upper < prev_upper or prev_close > prev_upper):
                fu = prev_upper
            fl = basic_lower
            if not (basic_lower > prev_lower or prev_close < prev_lower):
                fl = prev_lower
            final_upper = fu
            final_lower = fl

            prev_dir = direction
            if prev_dir == DIR_SELL and close > final_upper:
                direction = DIR_BUY
            elif prev_dir == DIR_BUY and close < final_lower:
                direction = DIR_SELL
            line[i] = final_lower if direction == DIR_BUY else final_upper
        dirs[i] = direction
    return True, atr, line, dirs


def neutral_result() -> Dict[str, object]:
    return {
        "valid": False,
        "dir": DIR_NONE,
        "prevDir": DIR_NONE,
        "line": 0.0,
        "atr": 0.0,
        "flipUp": False,
        "flipDown": False,
    }


def supertrend_get_latest(
    rates: Sequence[Sequence[float]],
    atr_period: int,
    multiplier: float,
    source: int,
) -> Tuple[bool, Dict[str, object]]:
    """Mirror CSuperTrend::GetLatest."""
    res = neutral_result()
    ok, atr, line, dirs = supertrend_calculate(rates, atr_period, multiplier, source)
    if not ok:
        return False, res
    n = len(dirs)
    if n < 2:
        return False, res
    last_dir = dirs[n - 1]
    prev_dir = dirs[n - 2]
    if last_dir == DIR_NONE or prev_dir == DIR_NONE:
        return False, res
    res["dir"] = last_dir
    res["prevDir"] = prev_dir
    res["line"] = line[n - 1]
    res["atr"] = atr[n - 1]
    res["flipUp"] = last_dir == DIR_BUY and prev_dir == DIR_SELL
    res["flipDown"] = last_dir == DIR_SELL and prev_dir == DIR_BUY
    res["valid"] = True
    return True, res


# ---------------------------------------------------------------------------
# EMA trend reference (mirrors the decision part of CEmaTrend::Read)
# ---------------------------------------------------------------------------
def ema_trend(
    fast_now: float,
    fast_prev: float,
    slow_now: float,
    slow_prev: float,
    require_both_slopes: bool,
) -> Dict[str, object]:
    state: Dict[str, object] = {
        "valid": False,
        "bullish": False,
        "bearish": False,
        "fastNow": 0.0,
        "fastPrev": 0.0,
        "slowNow": 0.0,
        "slowPrev": 0.0,
    }
    values = (fast_now, fast_prev, slow_now, slow_prev)
    for v in values:
        if not (math.isfinite(v) and v > 0.0 and v != EMPTY_VALUE and v < PRICE_SENTINEL_LIMIT):
            return state
    state["fastNow"] = fast_now
    state["fastPrev"] = fast_prev
    state["slowNow"] = slow_now
    state["slowPrev"] = slow_prev

    bullish = False
    bearish = False
    if fast_now > slow_now:
        if (not require_both_slopes) or (fast_now > fast_prev and slow_now > slow_prev):
            bullish = True
    elif fast_now < slow_now:
        if (not require_both_slopes) or (fast_now < fast_prev and slow_now < slow_prev):
            bearish = True
    state["bullish"] = bullish
    state["bearish"] = bearish
    state["valid"] = True
    return state


# ---------------------------------------------------------------------------
# Test helpers
# ---------------------------------------------------------------------------
def assert_close(actual: float, expected: float, label: str = "", rel_tol: float = 1e-12, abs_tol: float = 1e-12) -> None:
    assert math.isfinite(actual), "%s: actual is not finite (%r)" % (label, actual)
    assert math.isclose(actual, expected, rel_tol=rel_tol, abs_tol=abs_tol), (
        "%s: actual=%.17g expected=%.17g (diff=%.3g)" % (label, actual, expected, actual - expected)
    )


def make_synthetic_rates(count: int, seed: int = 20261228) -> List[Tuple[float, float, float]]:
    """Deterministic pseudo-random walk with cyclic drift (no dependency on `random`)."""
    state = seed

    def next_unit() -> float:
        nonlocal state
        state = (1103515245 * state + 12345) & 0x7FFFFFFF
        return state / float(0x7FFFFFFF)

    price = 150.0
    rates: List[Tuple[float, float, float]] = []
    for i in range(count):
        drift = 0.06 * math.sin(i / 17.0) + 0.03 * math.cos(i / 7.0)
        move = (next_unit() - 0.5) * 0.8 + drift
        open_p = price
        close_p = max(1.0, open_p + move)
        high_p = max(open_p, close_p) + next_unit() * 0.35
        low_p = max(0.5, min(open_p, close_p) - next_unit() * 0.35)
        rates.append((high_p, low_p, close_p))
        price = close_p
    return rates


# Hand-computed dataset: period=3, multiplier=2.0, source=HL2.
# high, low, close (oldest -> newest)
HAND_RATES: List[Tuple[float, float, float]] = [
    (10.0, 9.0, 9.5),      # i=0  TR=1.0
    (11.0, 9.5, 10.5),     # i=1  TR=1.5  -> ATR[2]=(1.0+1.5+2.0)/3=1.5
    (12.0, 10.0, 11.0),    # i=2  TR=2.0  seed bar: dir=-1, upper=14, lower=8
    (11.5, 10.5, 10.6),    # i=3  TR=1.0  ATR=4/3
    (10.2, 9.0, 9.2),      # i=4  TR=1.6  ATR=64/45
    (15.0, 9.1, 14.5),     # i=5  TR=5.9  ATR=787/270   close>finalUpper -> flip up
    (15.5, 12.0, 15.0),    # i=6  TR=3.5  ATR=2519/810  stays bull, line=finalLower=25/3
    (13.0, 7.0, 7.5),      # i=7  TR=8.0  ATR=5759/1215 close<finalLower -> flip down
]

HAND_EXPECTED_ATR = [0.0, 0.0, 3.0 / 2.0, 4.0 / 3.0, 64.0 / 45.0, 787.0 / 270.0, 2519.0 / 810.0, 5759.0 / 1215.0]
HAND_EXPECTED_LINE = [0.0, 0.0, 14.0, 41.0 / 3.0, 112.0 / 9.0, 25.0 / 3.0, 25.0 / 3.0, 23668.0 / 1215.0]
HAND_EXPECTED_DIR = [0, 0, -1, -1, -1, 1, 1, -1]


# ---------------------------------------------------------------------------
# Tests: SuperTrend
# ---------------------------------------------------------------------------
def test_supertrend_hand_computed_values() -> None:
    rates_before = list(HAND_RATES)
    ok, atr, line, dirs = supertrend_calculate(HAND_RATES, 3, 2.0, ST_SOURCE_HL2)
    assert ok is True
    assert HAND_RATES == rates_before, "input rates must not be mutated"
    assert len(atr) == len(line) == len(dirs) == len(HAND_RATES)
    for i in range(len(HAND_RATES)):
        assert_close(atr[i], HAND_EXPECTED_ATR[i], "atr[%d]" % i)
        assert_close(line[i], HAND_EXPECTED_LINE[i], "line[%d]" % i)
        assert dirs[i] == HAND_EXPECTED_DIR[i], "dir[%d]: got %d expected %d" % (i, dirs[i], HAND_EXPECTED_DIR[i])
    # Warm-up region i < i0 is explicitly written as 0 / 0 / 0.
    for i in range(2):
        assert atr[i] == 0.0 and line[i] == 0.0 and dirs[i] == DIR_NONE
    # Seed bar i0=2: short by default, line is the upper band.
    assert dirs[2] == DIR_SELL
    assert_close(line[2], 14.0, "seed line")
    assert_close(atr[2], 1.5, "seed atr")


def test_supertrend_ratchet_rules_hand_data() -> None:
    ok, atr, line, dirs = supertrend_calculate(HAND_RATES, 3, 2.0, ST_SOURCE_HL2)
    assert ok
    # i=4: basicLower = 304/45 (~6.76) < previous finalLower 25/3; prevClose=10.6 not < 25/3
    #      -> finalLower must stay 25/3; basicUpper 112/9 < 41/3 -> finalUpper tightens to 112/9.
    assert dirs[4] == DIR_SELL
    assert_close(line[4], 112.0 / 9.0, "line[4]")
    # i=5: close 14.5 > finalUpper 112/9 (~12.44) -> flip up, line switches to finalLower 25/3.
    assert dirs[5] == DIR_BUY
    assert_close(line[5], 25.0 / 3.0, "line[5]")
    # i=6: stays bull; finalLower still 25/3; finalUpper jumps to basicUpper 32351/1620 (~19.97).
    assert dirs[6] == DIR_BUY
    assert_close(line[6], 25.0 / 3.0, "line[6]")
    # i=7: close 7.5 < finalLower 25/3 -> flip down; line switches to finalUpper 23668/1215 (~19.48).
    assert dirs[7] == DIR_SELL
    assert_close(line[7], 23668.0 / 1215.0, "line[7]")


def test_supertrend_get_latest_flags() -> None:
    # Prefix ending at i=4 (5 bars = period+2, minimum allowed length): bearish, no flip.
    ok, res = supertrend_get_latest(HAND_RATES[:5], 3, 2.0, ST_SOURCE_HL2)
    assert ok and res["valid"] is True
    assert res["dir"] == DIR_SELL and res["prevDir"] == DIR_SELL
    assert res["flipUp"] is False and res["flipDown"] is False
    assert_close(res["line"], 112.0 / 9.0, "latest line i=4")
    assert_close(res["atr"], 64.0 / 45.0, "latest atr i=4")

    # Prefix ending at i=5: bull flip on the last bar.
    ok, res = supertrend_get_latest(HAND_RATES[:6], 3, 2.0, ST_SOURCE_HL2)
    assert ok and res["valid"] is True
    assert res["dir"] == DIR_BUY and res["prevDir"] == DIR_SELL
    assert res["flipUp"] is True and res["flipDown"] is False
    assert_close(res["line"], 25.0 / 3.0, "latest line i=5")
    assert_close(res["atr"], 787.0 / 270.0, "latest atr i=5")

    # Prefix ending at i=6: still bull, flip flags cleared.
    ok, res = supertrend_get_latest(HAND_RATES[:7], 3, 2.0, ST_SOURCE_HL2)
    assert ok and res["valid"] is True
    assert res["dir"] == DIR_BUY and res["prevDir"] == DIR_BUY
    assert res["flipUp"] is False and res["flipDown"] is False
    assert_close(res["line"], 25.0 / 3.0, "latest line i=6")
    assert_close(res["atr"], 2519.0 / 810.0, "latest atr i=6")

    # Full dataset ending at i=7: bear flip on the last bar.
    ok, res = supertrend_get_latest(HAND_RATES, 3, 2.0, ST_SOURCE_HL2)
    assert ok and res["valid"] is True
    assert res["dir"] == DIR_SELL and res["prevDir"] == DIR_BUY
    assert res["flipUp"] is False and res["flipDown"] is True
    assert_close(res["line"], 23668.0 / 1215.0, "latest line i=7")
    assert_close(res["atr"], 5759.0 / 1215.0, "latest atr i=7")


def test_supertrend_close_source_differs_from_hl2() -> None:
    ok_h, atr_h, line_h, dirs_h = supertrend_calculate(HAND_RATES, 3, 2.0, ST_SOURCE_HL2)
    ok_c, atr_c, line_c, dirs_c = supertrend_calculate(HAND_RATES, 3, 2.0, ST_SOURCE_CLOSE)
    assert ok_h and ok_c
    # ATR does not depend on the price source.
    for a, b in zip(atr_h, atr_c):
        assert_close(a, b, "atr source independence")
    # i=3: HL2=11.0 vs close=10.6 -> different basic bands.
    assert_close(line_h[3], 41.0 / 3.0, "HL2 line[3]")
    # CLOSE source i=3: basicUpper = 10.6 + 8/3 = 199/15 (~13.2667) < prevUpper 14.0
    # finalLower: basicLower = 10.6 - 8/3 = 119/15 (~7.9333) not > 8.0 and prevClose=11.0 not < 8.0 -> stays 8.0
    assert_close(line_c[3], 199.0 / 15.0, "CLOSE line[3]")
    assert dirs_h[3] == dirs_c[3] == DIR_SELL
    assert line_h[3] != line_c[3]


def test_supertrend_minimum_length_boundary() -> None:
    for period in (1, 2, 3, 10):
        rates = make_synthetic_rates(40)
        ok_short, atr_s, line_s, dir_s = supertrend_calculate(rates[: period + 1], period, 3.0, ST_SOURCE_HL2)
        assert ok_short is False, "period=%d: n=period+1 must be rejected" % period
        assert atr_s == [] and line_s == [] and dir_s == []
        ok_min, atr_m, line_m, dir_m = supertrend_calculate(rates[: period + 2], period, 3.0, ST_SOURCE_HL2)
        assert ok_min is True, "period=%d: n=period+2 must be accepted" % period
        assert len(atr_m) == len(line_m) == len(dir_m) == period + 2
        assert dir_m[period - 1] == DIR_SELL, "seed bar at i0=period-1 is bearish"
        assert dir_m[period] in (DIR_BUY, DIR_SELL)
        ok_l, res = supertrend_get_latest(rates[: period + 2], period, 3.0, ST_SOURCE_HL2)
        assert ok_l and res["valid"] is True
        assert res["dir"] == dir_m[-1] and res["prevDir"] == dir_m[-2]


def test_supertrend_warmup_defaults_period_one() -> None:
    # period=1: i0=0, so there is no warm-up bar; seed bar is bar 0.
    rates = [(10.0, 9.0, 9.5), (11.0, 9.5, 10.5), (12.0, 10.0, 11.0)]
    ok, atr, line, dirs = supertrend_calculate(rates, 1, 1.0, ST_SOURCE_HL2)
    assert ok
    # i=0: TR=1.0; ATR=1.0; HL2=9.5; basicUpper=10.5; basicLower=8.5; dir=-1; line=upper=10.5.
    assert atr[0] == 1.0 and line[0] == 10.5 and dirs[0] == DIR_SELL
    # i=1: TR=max(1.5, |11-9.5|, |9.5-9.5|)=1.5; ATR=(1.0*0+1.5)/1=1.5; HL2=10.25
    assert_close(atr[1], 1.5, "atr[1]")
    # basicLower=8.75 > prevLower 8.5 -> finalLower=8.75.
    # basicUpper=11.75 not < prevUpper 10.5 and prevClose 9.5 not > 10.5 -> finalUpper stays 10.5.
    # close[1]=10.5 equals finalUpper 10.5 -> strict ">" fails, so NO flip (stays bearish, line=10.5).
    assert dirs[1] == DIR_SELL
    assert_close(line[1], 10.5, "line[1] (finalUpper unchanged)")
    # i=2: TR=max(2.0, |12-10.5|, |10-10.5|)=2.0; ATR=(1.5*0+2.0)/1=2.0; HL2=11.0
    # basicUpper=13.0, basicLower=9.0. prevUpper=10.5: basicUpper not < 10.5 and prevClose 10.5 not > 10.5
    # -> finalUpper stays 10.5. basicLower 9.0 > prevLower 8.75 -> finalLower=9.0.
    # close[2]=11.0 > finalUpper 10.5 -> flip up, line=finalLower=9.0.
    assert_close(atr[2], 2.0, "atr[2]")
    assert dirs[2] == DIR_BUY
    assert_close(line[2], 9.0, "line[2] (finalLower)")


def test_supertrend_invalid_inputs_and_outputs_cleared() -> None:
    good = list(HAND_RATES)

    def expect_fail(rates, period, mult, source, label):
        ok, atr, line, dirs = supertrend_calculate(rates, period, mult, source)
        assert ok is False, "Calculate should fail: %s" % label
        assert atr == [] and line == [] and dirs == [], "outputs must be cleared on failure: %s" % label
        ok_l, res = supertrend_get_latest(rates, period, mult, source)
        assert ok_l is False, "GetLatest should fail: %s" % label
        assert res == neutral_result(), "GetLatest must return neutral res on failure: %s" % label

    expect_fail([], 3, 2.0, ST_SOURCE_HL2, "empty rates")
    expect_fail(good[:4], 3, 2.0, ST_SOURCE_HL2, "n=period+1")
    expect_fail(good[:2], 3, 2.0, ST_SOURCE_HL2, "n < period")
    expect_fail(good, 0, 2.0, ST_SOURCE_HL2, "period=0")
    expect_fail(good, -3, 2.0, ST_SOURCE_HL2, "period negative")
    expect_fail(good, 3, 0.0, ST_SOURCE_HL2, "multiplier=0")
    expect_fail(good, 3, -1.0, ST_SOURCE_HL2, "multiplier negative")
    expect_fail(good, 3, float("nan"), ST_SOURCE_HL2, "multiplier NaN")
    expect_fail(good, 3, float("inf"), ST_SOURCE_HL2, "multiplier Inf")
    expect_fail(good, 3, 2.0, 2, "unknown source enum")
    expect_fail(good, 3, 2.0, -1, "unknown source enum -1")

    # Bad bar data in every position (including warm-up bars, which still feed TR/close).
    bad_cases = {
        "zero high": (0.0, 1.0, 10.0),
        "negative low": (10.0, -1.0, 10.0),
        "zero close": (10.0, 8.0, 0.0),
        "NaN high": (float("nan"), 9.0, 9.5),
        "Inf low": (10.0, float("inf"), 9.5),
        "EMPTY_VALUE close": (10.0, 9.0, EMPTY_VALUE),
        "huge sentinel high": (1.0e300, 9.0, 9.5),
        "high below low": (8.0, 9.0, 8.5),
    }
    for label, bad_bar in bad_cases.items():
        for pos in (0, 2, 5, len(good) - 1):
            mutated = list(good)
            mutated[pos] = bad_bar
            expect_fail(mutated, 3, 2.0, ST_SOURCE_HL2, "%s at index %d" % (label, pos))

    # Finite inputs whose basic band overflows to Inf must also fail cleanly.
    overflow = [(9.0e299, 1.0, 1.0), (9.0e299, 1.0, 1.0), (9.0e299, 1.0, 1.0), (9.0e299, 1.0, 1.0)]
    expect_fail(overflow, 3, 1.0e300, ST_SOURCE_HL2, "basic band overflow")


def test_supertrend_prefix_consistency_and_flip_flags() -> None:
    rates = make_synthetic_rates(200)
    configs = [
        (10, 3.0, ST_SOURCE_HL2),
        (10, 3.0, ST_SOURCE_CLOSE),
        (3, 1.5, ST_SOURCE_HL2),
        (3, 1.5, ST_SOURCE_CLOSE),
        (14, 2.0, ST_SOURCE_HL2),
    ]
    for period, mult, source in configs:
        tag = "period=%d mult=%s source=%d" % (period, mult, source)
        ok, atr, line, dirs = supertrend_calculate(rates, period, mult, source)
        assert ok, tag
        n = len(rates)
        assert len(atr) == len(line) == len(dirs) == n
        # Warm-up: indices [0, period-2] are exactly 0 / 0 / 0.
        for i in range(period - 1):
            assert atr[i] == 0.0 and line[i] == 0.0 and dirs[i] == DIR_NONE, tag
        for i in range(period - 1, n):
            assert atr[i] > 0.0 and math.isfinite(atr[i]), tag
            assert dirs[i] in (DIR_BUY, DIR_SELL), tag
            assert math.isfinite(line[i]) and line[i] > 0.0, tag

        flip_up = 0
        flip_down = 0
        for i in range(period + 1, n):
            prefix = rates[: i + 1]
            ok_p, atr_p, line_p, dirs_p = supertrend_calculate(prefix, period, mult, source)
            assert ok_p and len(dirs_p) == i + 1, tag
            # Batch recalculation on a longer history must not revise the prefix:
            # no look-ahead and stable recursive state.
            assert dirs_p[i] == dirs[i], tag
            assert_close(atr_p[i], atr[i], tag + " prefix atr[%d]" % i)
            assert_close(line_p[i], line[i], tag + " prefix line[%d]" % i)
            # Latest-bar API must agree with the batch arrays.
            ok_l, res = supertrend_get_latest(prefix, period, mult, source)
            assert ok_l and res["valid"] is True, tag
            assert res["dir"] == dirs[i] and res["prevDir"] == dirs[i - 1], tag
            assert res["line"] == line_p[i] and res["atr"] == atr_p[i], tag
            assert res["flipUp"] == (dirs[i] == DIR_BUY and dirs[i - 1] == DIR_SELL), tag
            assert res["flipDown"] == (dirs[i] == DIR_SELL and dirs[i - 1] == DIR_BUY), tag
            assert not (res["flipUp"] and res["flipDown"]), tag
            if res["flipUp"]:
                flip_up += 1
            if res["flipDown"]:
                flip_down += 1
        # The synthetic series must exercise both flip directions for each config.
        assert flip_up > 0 and flip_down > 0, "%s: flips up=%d down=%d" % (tag, flip_up, flip_down)
        # Prefix too short for the last two directions must be rejected.
        ok_s, res_s = supertrend_get_latest(rates[: period + 1], period, mult, source)
        assert ok_s is False and res_s["valid"] is False, tag


# ---------------------------------------------------------------------------
# Tests: EMA trend logic
# ---------------------------------------------------------------------------
def test_ema_trend_bullish_and_bearish_with_slopes() -> None:
    st = ema_trend(60.0, 58.0, 50.0, 48.0, True)
    assert st["valid"] is True and st["bullish"] is True and st["bearish"] is False
    st = ema_trend(40.0, 42.0, 50.0, 52.0, True)
    assert st["valid"] is True and st["bearish"] is True and st["bullish"] is False


def test_ema_trend_transition_states() -> None:
    # fast above slow but slow EMA falling -> no trend when slopes are required.
    st = ema_trend(60.0, 58.0, 50.0, 52.0, True)
    assert st["valid"] is True and st["bullish"] is False and st["bearish"] is False
    # ... but bullish when slopes are not required.
    st = ema_trend(60.0, 58.0, 50.0, 52.0, False)
    assert st["valid"] is True and st["bullish"] is True and st["bearish"] is False

    # fast below slow and falling, slow EMA rising -> no trend when slopes required.
    st = ema_trend(40.0, 42.0, 50.0, 48.0, True)
    assert st["valid"] is True and st["bullish"] is False and st["bearish"] is False
    st = ema_trend(40.0, 42.0, 50.0, 48.0, False)
    assert st["valid"] is True and st["bearish"] is True and st["bullish"] is False

    # fast above slow, both slopes falling -> both false when slopes required.
    st = ema_trend(60.0, 62.0, 50.0, 52.0, True)
    assert st["valid"] is True and st["bullish"] is False and st["bearish"] is False
    # fast below slow, both slopes rising -> both false when slopes required.
    st = ema_trend(40.0, 38.0, 50.0, 48.0, True)
    assert st["valid"] is True and st["bullish"] is False and st["bearish"] is False


def test_ema_trend_flat_and_equal_cases() -> None:
    # Equal fast/slow -> neither trend even when slopes are not required.
    st = ema_trend(50.0, 49.0, 50.0, 48.0, False)
    assert st["valid"] is True and st["bullish"] is False and st["bearish"] is False
    # Flat fast EMA in a bull alignment -> not bullish when slopes are required.
    st = ema_trend(60.0, 60.0, 50.0, 48.0, True)
    assert st["valid"] is True and st["bullish"] is False and st["bearish"] is False
    # Flat slow EMA in a bear alignment -> not bearish when slopes are required.
    st = ema_trend(40.0, 42.0, 50.0, 50.0, True)
    assert st["valid"] is True and st["bearish"] is False and st["bullish"] is False
    # Without slope requirement, flat EMA is still allowed if fast vs slow is ordered.
    st = ema_trend(60.0, 60.0, 50.0, 50.0, False)
    assert st["valid"] is True and st["bullish"] is True
    st = ema_trend(40.0, 40.0, 50.0, 50.0, False)
    assert st["valid"] is True and st["bearish"] is True


def test_ema_trend_invalid_values() -> None:
    bad_sets = [
        (0.0, 1.0, 2.0, 3.0),
        (1.0, 0.0, 2.0, 3.0),
        (1.0, 2.0, 0.0, 3.0),
        (1.0, 2.0, 3.0, 0.0),
        (float("nan"), 2.0, 3.0, 4.0),
        (5.0, float("inf"), 3.0, 4.0),
        (5.0, 4.0, 3.0, EMPTY_VALUE),
        (-1.0, 2.0, 3.0, 4.0),
    ]
    for vals in bad_sets:
        st = ema_trend(vals[0], vals[1], vals[2], vals[3], True)
        assert st["valid"] is False, "invalid EMA values must be rejected: %r" % (vals,)
        assert st["bullish"] is False and st["bearish"] is False
        assert st["fastNow"] == 0.0 and st["fastPrev"] == 0.0 and st["slowNow"] == 0.0 and st["slowPrev"] == 0.0


# ---------------------------------------------------------------------------
# Static source-contract checks (guard names, API signatures, no Sleep/inputs)
# ---------------------------------------------------------------------------
def test_header_source_contract() -> None:
    st_path = ROOT / "src" / "SuperTrend.mqh"
    ema_path = ROOT / "src" / "EmaTrend.mqh"
    st_src = st_path.read_text(encoding="utf-8")
    ema_src = ema_path.read_text(encoding="utf-8")

    # Header guards mandated by docs/ARCHITECTURE.md
    assert "#ifndef SMCTREND_SUPERTREND_MQH" in st_src and "#define SMCTREND_SUPERTREND_MQH" in st_src
    assert "#ifndef SMCTREND_EMATREND_MQH" in ema_src and "#define SMCTREND_EMATREND_MQH" in ema_src

    # SuperTrend API signatures
    assert "class CSuperTrend" in st_src
    assert "static bool Calculate(const MqlRates &rates[], int atrPeriod, double multiplier, ENUM_ST_SOURCE source," in st_src
    assert "double &atrOut[], double &lineOut[], int &dirOut[])" in st_src
    assert "static bool GetLatest(const MqlRates &rates[], int atrPeriod, double multiplier, ENUM_ST_SOURCE source," in st_src
    assert "STResult &res)" in st_src
    assert "ArrayResize(atrOut, n)" in st_src
    assert "ArrayInitialize(atrOut, 0.0)" in st_src and "ArrayInitialize(lineOut, 0.0)" in st_src
    assert "ArrayInitialize(dirOut, 0)" in st_src
    assert "MathIsValidNumber" in st_src

    # EmaTrend API signatures and handle lifecycle
    assert "class CEmaTrend" in ema_src
    assert "CEmaTrend()" in ema_src and "~CEmaTrend()" in ema_src
    assert "bool Init(const string symbol, ENUM_TIMEFRAMES tf, int fastPeriod, int slowPeriod)" in ema_src
    assert "void Deinit()" in ema_src
    assert "bool Read(EmaTrendState &state, bool requireBothSlopes) const" in ema_src
    assert "iMA(symbol, tf, fastPeriod, 0, MODE_EMA, PRICE_CLOSE)" in ema_src
    assert "iMA(symbol, tf, slowPeriod, 0, MODE_EMA, PRICE_CLOSE)" in ema_src
    assert "CopyBuffer(m_fastHandle, 0, 1, 2, fastBuf)" in ema_src
    assert "CopyBuffer(m_slowHandle, 0, 1, 2, slowBuf)" in ema_src
    assert "ArraySetAsSeries(fastBuf, true)" in ema_src
    assert "ArraySetAsSeries(slowBuf, true)" in ema_src
    assert "IndicatorRelease" in ema_src

    # Common restrictions: no inputs in headers, no blocking waits, no popups.
    for name, src in (("SuperTrend.mqh", st_src), ("EmaTrend.mqh", ema_src)):
        assert not re.search(r"^\s*input\s+", src, re.M), "%s must not declare inputs" % name
        assert "Sleep(" not in src, "%s must not call Sleep" % name
        assert "MessageBox" not in src and "Alert(" not in src, "%s must not use dialogs" % name
        # Balanced preprocessor guard.
        assert src.count("#ifndef") == src.count("#endif"), "%s: unbalanced guard directives" % name
        # Headers include only Types.mqh.
        includes = re.findall(r'^\s*#include\s+"([^"]+)"', src, re.M)
        assert includes == ["Types.mqh"], "%s includes %r" % (name, includes)


# ---------------------------------------------------------------------------
# Minimal runner (no pytest dependency)
# ---------------------------------------------------------------------------
def main() -> int:
    tests = [(name, fn) for name, fn in sorted(globals().items()) if name.startswith("test_") and callable(fn)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print("PASS  %s" % name)
        except AssertionError as exc:
            failed += 1
            print("FAIL  %s: %s" % (name, exc))
        except Exception as exc:  # noqa: BLE001 - report any unexpected error as a failure
            failed += 1
            print("ERROR %s: %s: %s" % (name, type(exc).__name__, exc))
    print("\n%d passed, %d failed, %d total" % (len(tests) - failed, failed, len(tests)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
