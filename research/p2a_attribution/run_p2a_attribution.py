#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Phase 2A Trade Attribution (read-only).

Reads MT5 reports, last-run EA logs and USDJPY M1 HCC bars for four fresh-capital
annual backtests (2023-2026), joins per-trade costs/risk and causal ex-ante
features, and writes trade-level attribution plus grouped summaries.

No EA code, parameters or orders are changed by this script.
See docs/P2A_PREREGISTRATION.md for the frozen definitions.

Usage:
  py -3.13 research/p2a_attribution/run_p2a_attribution.py \
    --runs-root D:/DeepSeek_works/tmp/mq5build/runs \
    --hcc-dir D:/DeepSeek_works/tmp/mq5build/p2a_data/hcc \
    --hcc-reader D:/DeepSeek_works/tmp/hcc-reader \
    --out research/p2a_attribution/out
"""
from __future__ import annotations

import argparse
import io
import json
import math
import mmap
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

POINT = 0.001          # USDJPY 3-digit point
CONTRACT = 100000.0
BOOT = 2000
SEED = 20261229
YEARS = (2023, 2024, 2025, 2026)
MIN_YEAR_N = 30


def parse_args():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs-root", default="D:/DeepSeek_works/tmp/mq5build/runs")
    ap.add_argument("--hcc-dir", default="D:/DeepSeek_works/tmp/mq5build/p2a_data/hcc")
    ap.add_argument("--hcc-reader", default="D:/DeepSeek_works/tmp/hcc-reader")
    ap.add_argument("--out", default=str(Path(__file__).parent / "out"))
    ap.add_argument("--bootstrap", type=int, default=BOOT)
    ap.add_argument("--seed", type=int, default=SEED)
    return ap.parse_args()


# ----------------------------------------------------------------------------
# Report / log parsing
# ----------------------------------------------------------------------------
def parse_report(path: Path):
    html = Path(path).read_text(encoding="utf-16", errors="replace")
    tables = pd.read_html(io.StringIO(html), header=None)
    table = None
    for t in tables:
        if t.shape[1] < 13:
            continue
        vals = t.iloc[:, [4]].astype(str)
        if vals.isin(["in"]).any().any() and vals.isin(["out"]).any().any():
            table = t
            break
    if table is None:
        raise RuntimeError(f"deals table not found in {path}")

    # Headline metrics from the summary table.
    summary = tables[0]
    meta = {}
    keys = {
        "leverage": "杠杆",
        "quality": "质量历史",
        "initial_deposit": "初始入金",
        "total_net_profit": "总净盈利",
        "profit_factor": "盈利因子",
        "total_trades": "交易总计",
        "bars": "柱",
        "ticks": "报价",
    }
    for i in range(len(summary)):
        cells = [("" if pd.isna(v) else str(v)).strip() for v in summary.iloc[i].tolist()]
        joined = " | ".join(c for c in cells if c)
        for key, needle in keys.items():
            if key in meta or not any(needle in c for c in cells):
                continue
            # Find cell directly after the label cell.
            j = next(idx for idx, c in enumerate(cells) if needle in c)
            for k in range(j + 1, len(cells)):
                v = cells[k]
                if v and v != needle and not v.endswith(":"):
                    meta[key] = v
                    break
            if key not in meta:
                meta[key] = joined
    meta["leverage"] = meta.get("leverage", "").replace(" ", "")
    meta["quality"] = meta.get("quality", "").replace(" ", "")
    for numeric in ("initial_deposit", "total_net_profit", "profit_factor", "total_trades", "bars", "ticks"):
        if numeric in meta:
            s = str(meta[numeric]).replace(" ", "").replace(",", "").replace("\xa0", "")
            # Summary cells can contain more than one value; take first number.
            m = re.search(r"-?\d+(?:\.\d+)?", s)
            if m:
                meta[numeric] = float(m.group(0))

    cols = ["time", "deal", "symbol", "type", "direction", "lots", "price", "order",
            "commission", "swap", "profit", "balance", "comment"]
    d = table.iloc[:, :13].copy()
    d.columns = cols
    d = d[d["direction"].isin(["in", "out"])].copy().reset_index(drop=True)
    for c in ("deal", "lots", "price", "commission", "swap", "profit", "balance"):
        d[c] = pd.to_numeric(
            d[c].astype(str).str.replace("\xa0", "", regex=False).str.replace(" ", "", regex=False).str.replace(",", "", regex=False)
        )
    if len(d) % 2 != 0:
        raise RuntimeError(f"{path}: unpaired in/out deal rows: {len(d)}")
    ins = d.iloc[0::2].reset_index(drop=True)
    outs = d.iloc[1::2].reset_index(drop=True)
    if not ((ins["direction"] == "in").all() and (outs["direction"] == "out").all()):
        raise RuntimeError(f"{path}: deal rows do not alternate in/out")
    dir_map = {"buy": 1, "sell": -1}
    if not ((ins["type"].str.lower().map(dir_map) + outs["type"].str.lower().map(dir_map)) == 0).all():
        raise RuntimeError(f"{path}: in/out types are not opposite")
    if not np.allclose(ins["lots"].to_numpy(float), outs["lots"].to_numpy(float)):
        raise RuntimeError(f"{path}: in/out lots differ")
    comment = outs["comment"].fillna("").astype(str)
    exit_type = np.where(comment.str.startswith("tp "), "TP",
                         np.where(comment.str.startswith("sl "), "SL", "ST_REVERSE"))
    tr = pd.DataFrame({
        "ticket": ins["deal"].astype(int),
        "out_ticket": outs["deal"].astype(int),
        "dir": ins["type"].str.lower().map(dir_map).astype(int),
        "lots": ins["lots"].astype(float),
        "entry": ins["price"].astype(float),
        "exit": outs["price"].astype(float),
        "in_time": pd.to_datetime(ins["time"], format="mixed"),
        "out_time": pd.to_datetime(outs["time"], format="mixed"),
        "gross_usd": outs["profit"].astype(float),
        "comm_in": ins["commission"].astype(float),
        "comm_out": outs["commission"].astype(float),
        "swap_usd": outs["swap"].astype(float),
        "exit_type": exit_type,
        "out_comment": comment,
    })
    tr["actual_net_usd"] = (tr["gross_usd"] + tr["comm_in"] + tr["comm_out"] + tr["swap_usd"]).round(2)
    return tr, meta


def parse_last_run_log(path: Path):
    """Read from the last [INFO][INIT] record onward (same-day sandbox logs are cumulative)."""
    b = Path(path)
    size = b.stat().st_size
    with b.open("rb") as f:
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
            pos = mm.rfind("[INFO][INIT]".encode("utf-16-le"))
    if pos < 0:
        raise RuntimeError(f"{path}: no [INFO][INIT] found")
    open_re = re.compile(
        r"(\d{4}\.\d{2}\.\d{2} \d{2}:\d{2}:\d{2}).*\[TRADE\]\[OPEN\] dir=(\w+) lots=([\d.]+) "
        r"risk=([\d.]+) sl=([\d.]+) tp=([\d.]+) slDist=([\d.]+) tpDist=([\d.]+) spread=(\d+) ticket=(\d+)"
    )
    init_re = re.compile(r"bar=(\d{4}\.\d{2}\.\d{2} \d{2}:\d{2}:\d{2}).*\[INFO\]\[INIT\] SMC Trend EA v([\d.]+)")
    acct_re = re.compile(r"Account=(\d+) leverage=1:(\d+) balance=([\d.]+) equity=([\d.]+) currency=(\w+)")
    opens = {}
    init_line = None
    acct = None
    with b.open("rb") as f:
        f.seek(pos)
        txt = io.TextIOWrapper(f, encoding="utf-16-le", errors="ignore", newline=None)
        for line in txt:
            if "[INFO][INIT]" in line:
                if "Account=" in line and acct is None:
                    m = acct_re.search(line)
                    if m:
                        acct = {"account": m.group(1), "leverage": int(m.group(2)),
                                "balance": float(m.group(3)), "equity": float(m.group(4)), "currency": m.group(5)}
                if init_line is None and "SMC Trend EA" in line:
                    m = init_re.search(line)
                    if m:
                        init_line = {"time": m.group(1), "version": m.group(2)}
            elif "[TRADE][OPEN]" in line:
                m = open_re.search(line)
                if m:
                    opens[int(m.group(10))] = {
                        "open_time": m.group(1), "dir": m.group(2), "lots": float(m.group(3)),
                        "risk": float(m.group(4)), "sl": float(m.group(5)), "tp": float(m.group(6)),
                        "sl_dist": float(m.group(7)), "tp_dist": float(m.group(8)), "spread_pts": int(m.group(9)),
                    }
    return opens, {"init": init_line, "account": acct, "log_size": size, "init_offset": pos}


# ----------------------------------------------------------------------------
# Bars and causal features
# ----------------------------------------------------------------------------
def load_bars(hcc_dir: Path, hcc_reader: Path) -> pd.DataFrame:
    sys.path.insert(0, str(hcc_reader))
    from hcc_reader import read_hcc
    frames = []
    for y in YEARS:
        p = Path(hcc_dir) / f"{y}.hcc"
        df = read_hcc(str(p), as_dataframe=True)
        df = pd.DataFrame({
            "dt": df["datetime"].dt.tz_localize(None).to_numpy(),
            "open": df["open"].astype(float).to_numpy(),
            "high": df["high"].astype(float).to_numpy(),
            "low": df["low"].astype(float).to_numpy(),
            "close": df["close"].astype(float).to_numpy(),
        })
        frames.append(df)
    bars = pd.concat(frames, ignore_index=True).drop_duplicates("dt", keep="last").sort_values("dt").reset_index(drop=True)
    if not bars["dt"].is_monotonic_increasing:
        raise RuntimeError("bars not increasing")
    return bars


def wilder_rma(x: np.ndarray, period: int, seed_start: int = 0) -> np.ndarray:
    out = np.full(len(x), np.nan, dtype=float)
    if len(x) < seed_start + period:
        return out
    seed_i = seed_start + period - 1
    out[seed_i] = float(np.mean(x[seed_start:seed_start + period]))
    for i in range(seed_i + 1, len(x)):
        out[i] = (out[i - 1] * (period - 1.0) + x[i]) / period
    return out


def compute_features(bars: pd.DataFrame) -> pd.DataFrame:
    dt = bars["dt"].to_numpy()
    op = bars["open"].to_numpy(float)
    hi = bars["high"].to_numpy(float)
    lo = bars["low"].to_numpy(float)
    cl = bars["close"].to_numpy(float)
    n = len(bars)

    tr = np.empty(n, dtype=float)
    tr[0] = hi[0] - lo[0]
    tr[1:] = np.maximum.reduce([hi[1:] - lo[1:], np.abs(hi[1:] - cl[:-1]), np.abs(lo[1:] - cl[:-1])])

    atr10 = wilder_rma(tr, 10)
    atr14 = wilder_rma(tr, 14)

    # Wilder ADX(14).
    up = np.zeros(n, dtype=float)
    dn = np.zeros(n, dtype=float)
    up[1:] = hi[1:] - hi[:-1]
    dn[1:] = lo[:-1] - lo[1:]
    pdm = np.where((up > dn) & (up > 0), up, 0.0)
    ndm = np.where((dn > up) & (dn > 0), dn, 0.0)
    pdm[0] = 0.0
    ndm[0] = 0.0
    pdi = 100.0 * wilder_rma(pdm, 14) / atr14
    ndi = 100.0 * wilder_rma(ndm, 14) / atr14
    denom = pdi + ndi
    dx = np.where(denom > 0, 100.0 * np.abs(pdi - ndi) / denom, np.nan)
    # Seed ADX with mean DX over first 14 valid DX values (index 14..27).
    adx = np.full(n, np.nan, dtype=float)
    seed_start = 14
    seed_i = seed_start + 14 - 1
    adx[seed_i] = float(np.nanmean(dx[seed_start:seed_start + 14]))
    for i in range(seed_i + 1, n):
        adx[i] = (adx[i - 1] * 13.0 + dx[i]) / 14.0

    ema20 = pd.Series(cl).ewm(span=20, adjust=False).mean().to_numpy()
    ema50 = pd.Series(cl).ewm(span=50, adjust=False).mean().to_numpy()
    atr14_sma240 = pd.Series(atr14).rolling(240, min_periods=240).mean().to_numpy()

    # EA-compatible SuperTrend(10, 3.0, HL2), chronological loop.
    st_dir = np.zeros(n, dtype=np.int8)
    st_age = np.zeros(n, dtype=np.int32)
    i0 = 10 - 1
    direction = -1
    final_upper = 0.0
    final_lower = 0.0
    a10 = atr10
    for i in range(i0, n):
        src = (hi[i] + lo[i]) * 0.5
        bu = src + 3.0 * a10[i]
        bl = src - 3.0 * a10[i]
        if i == i0:
            direction = -1
            final_upper = bu
            final_lower = bl
        else:
            pc = cl[i - 1]
            pu = final_upper
            pl = final_lower
            final_upper = bu if (bu < pu or pc > pu) else pu
            final_lower = bl if (bl > pl or pc < pl) else pl
            if direction == -1 and cl[i] > final_upper:
                direction = 1
            elif direction == 1 and cl[i] < final_lower:
                direction = -1
        st_dir[i] = direction
        if i > i0 and st_dir[i] == st_dir[i - 1]:
            st_age[i] = st_age[i - 1] + 1
        else:
            st_age[i] = 1

    # H1 EMA50/200 trend state on completed H1 bars (causal: only bars closed before entry).
    s = pd.Series(cl, index=pd.DatetimeIndex(dt))
    h1c = s.resample("1h", label="left", closed="left").last().dropna()
    h1e50 = h1c.ewm(span=50, adjust=False).mean()
    h1e200 = h1c.ewm(span=200, adjust=False).mean()
    h1_up = (h1e50 > h1e200) & (h1e50 > h1e50.shift(3)) & (h1e200 > h1e200.shift(3))
    h1_dn = (h1e50 < h1e200) & (h1e50 < h1e50.shift(3)) & (h1e200 < h1e200.shift(3))
    h1_state = np.where(h1_up, 1, np.where(h1_dn, -1, 0)).astype(np.int8)
    h1_close_time = (h1c.index + pd.Timedelta(hours=1)).to_numpy()

    out = bars.copy()
    out["atr14"] = atr14
    out["adx14"] = adx
    out["atr_rel"] = atr14 / atr14_sma240
    out["ema20"] = ema20
    out["ema50"] = ema50
    out["ema_sep_atr"] = np.abs(ema20 - ema50) / atr14
    out["st_dir"] = st_dir
    out["st_age"] = st_age
    out.attrs["h1_state"] = h1_state
    out.attrs["h1_close_time"] = h1_close_time
    return out


def build_trade_features(tr: pd.DataFrame, opens: dict, bars: pd.DataFrame, run_year: int) -> pd.DataFrame:
    tr = tr.copy()
    missing = [int(t) for t in tr["ticket"] if int(t) not in opens]
    if missing:
        raise RuntimeError(f"tickets missing in log OPEN lines: {missing[:5]} (total {len(missing)})")
    if len(opens) != len(tr):
        raise RuntimeError(f"OPEN lines ({len(opens)}) != report trades ({len(tr)})")
    tr["risk_usd"] = tr["ticket"].map(lambda t: opens[int(t)]["risk"])
    tr["sl"] = tr["ticket"].map(lambda t: opens[int(t)]["sl"])
    tr["tp"] = tr["ticket"].map(lambda t: opens[int(t)]["tp"])
    tr["sl_dist"] = tr["ticket"].map(lambda t: opens[int(t)]["sl_dist"])
    tr["tp_dist"] = tr["ticket"].map(lambda t: opens[int(t)]["tp_dist"])
    tr["spread_pts"] = tr["ticket"].map(lambda t: opens[int(t)]["spread_pts"]).astype(int)
    log_dir = tr["ticket"].map(lambda t: opens[int(t)]["dir"]).str.upper()
    if not ((tr["dir"].map({1: "BUY", -1: "SELL"}) == log_dir).all()):
        raise RuntimeError("direction mismatch between report and log")
    tr["run_year"] = int(run_year)

    tr["actual_net_R"] = tr["actual_net_usd"] / tr["risk_usd"]
    tr["gross_R"] = tr["gross_usd"] / tr["risk_usd"]
    # Net explicit trading cost = commissions + swap. Keep swap credits negative
    # (a credit) instead of clipping them to zero; net_R already uses the signed
    # actual_net_usd, so clipping would understate explicit cost by the credits.
    tr["explicit_cost_usd"] = -(tr["comm_in"] + tr["comm_out"] + tr["swap_usd"])
    tr["explicit_cost_R"] = tr["explicit_cost_usd"] / tr["risk_usd"]
    tr["spread_cost_usd"] = tr["spread_pts"] * POINT * CONTRACT * tr["lots"] / tr["entry"]
    tr["spread_cost_R"] = tr["spread_cost_usd"] / tr["risk_usd"]
    tr["total_cost_usd"] = tr["explicit_cost_usd"] + tr["spread_cost_usd"]
    tr["total_cost_R"] = tr["total_cost_usd"] / tr["risk_usd"]

    dt = bars["dt"].to_numpy()
    in_min = tr["in_time"].dt.floor("min").to_numpy()
    i_entry = np.searchsorted(dt, in_min, side="left")
    j = i_entry - 1
    if (j < 0).any() or (i_entry >= len(dt)).any():
        raise RuntimeError("trade entry time outside bar range")
    # Verify entry minute exists as an M1 bar open (or at least the previous bar is strictly earlier).
    has_bar = (dt[i_entry] == in_min)
    tr["entry_bar_exact"] = has_bar

    dirs = tr["dir"].to_numpy(int)
    tr["entry_hour"] = tr["in_time"].dt.hour.astype(int)
    tr["dow"] = tr["in_time"].dt.day_name().str[:3]
    tr["session"] = np.select(
        [tr["entry_hour"] <= 6, tr["entry_hour"] <= 12, tr["entry_hour"] <= 20],
        ["Asia", "London", "NewYork"], default="Rollover")
    tr["hold_minutes"] = (tr["out_time"] - tr["in_time"]).dt.total_seconds() / 60.0
    tr["exit_date"] = tr["out_time"].dt.date.astype(str)

    atr14 = bars["atr14"].to_numpy(float)
    adx14 = bars["adx14"].to_numpy(float)
    atr_rel = bars["atr_rel"].to_numpy(float)
    ema_sep = bars["ema_sep_atr"].to_numpy(float)
    st_dir = bars["st_dir"].to_numpy(np.int8)
    st_age = bars["st_age"].to_numpy(np.int32)
    ema20 = bars["ema20"].to_numpy(float)
    ema50 = bars["ema50"].to_numpy(float)

    tr["adx14"] = adx14[j]
    tr["atr_rel"] = atr_rel[j]
    tr["ema_sep_atr"] = ema_sep[j]
    tr["st_recomputed_dir"] = np.where(st_dir[j] > 0, "BUY", "SELL")
    tr["st_is_flip"] = (st_dir[j] != st_dir[j - 1])
    tr["st_feature_ok"] = (st_dir[j] == dirs) & tr["st_is_flip"].to_numpy()
    # For a flip bar j, trend age at j-1 is the duration of the just-ended opposite trend.
    prior_age = np.where(st_dir[j] != st_dir[j - 1], st_age[j - 1], -1)
    tr["prior_st_trend_bars"] = prior_age.astype(int)
    tr["ema_both_slope_align"] = (
        ((dirs == 1) & (ema20[j] > ema20[j - 1]) & (ema50[j] > ema50[j - 1])) |
        ((dirs == -1) & (ema20[j] < ema20[j - 1]) & (ema50[j] < ema50[j - 1]))
    )

    h1_state = bars.attrs["h1_state"]
    h1_close_time = bars.attrs["h1_close_time"]
    in_ns = tr["in_time"].to_numpy()
    ih = np.searchsorted(h1_close_time, in_ns, side="left") - 1
    ih = np.clip(ih, 0, len(h1_state) - 1)
    tr["htf_state"] = np.where(h1_state[ih] > 0, "Up", np.where(h1_state[ih] < 0, "Down", "Neutral"))
    tr["htf_align"] = np.where(h1_state[ih] == dirs, "Aligned",
                              np.where(h1_state[ih] == -dirs, "Opposed", "Neutral"))

    tr["adx_regime"] = np.select([tr["adx14"] < 20, tr["adx14"] < 25], ["Range", "Transition"], default="Trend")
    tr["atr_regime"] = np.select([tr["atr_rel"] < 0.8, tr["atr_rel"] <= 1.2], ["Low", "Normal"], default="High")
    tr["ema_sep_bucket"] = np.select([tr["ema_sep_atr"] < 0.5, tr["ema_sep_atr"] < 1.0], ["Weak", "Medium"], default="Strong")
    tr["prior_trend_bucket"] = np.select([tr["prior_st_trend_bars"] <= 15, tr["prior_st_trend_bars"] <= 60], ["Short", "Medium"], default="Long")
    tr["hold_bucket"] = np.select([tr["hold_minutes"] < 5, tr["hold_minutes"] < 15, tr["hold_minutes"] < 60, tr["hold_minutes"] <= 240],
                                  ["<5m", "5-15m", "15-60m", "1-4h"], default=">4h")
    # Any missing indicator feature (warm-up) is explicit.
    tr["feature_na"] = tr[["adx14", "atr_rel", "ema_sep_atr"]].isna().any(axis=1)
    return tr


# ----------------------------------------------------------------------------
# Attribution aggregation
# ----------------------------------------------------------------------------
def day_bootstrap_ci(values: np.ndarray, day_codes: np.ndarray, n_boot: int, seed: int):
    v = np.asarray(values, dtype=float)
    if len(v) == 0:
        return [None, None]
    codes, inv = np.unique(day_codes, return_inverse=True)
    dsum = np.bincount(inv, weights=v)
    dcnt = np.bincount(inv)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(codes), size=(n_boot, len(codes)))
    sums = dsum[idx].sum(axis=1)
    cnts = dcnt[idx].sum(axis=1)
    means = sums / cnts
    return [round(float(np.percentile(means, 2.5)), 4), round(float(np.percentile(means, 97.5)), 4)]


def group_stats(df: pd.DataFrame, group: str, level, n_boot: int, seed: int, candidate_eligible: bool):
    n = int(len(df))
    if n == 0:
        return None
    netR = df["actual_net_R"].to_numpy(float)
    net = df["actual_net_usd"].to_numpy(float)
    grossR = df["gross_R"].to_numpy(float)
    expR = df["explicit_cost_R"].to_numpy(float)
    sprR = df["spread_cost_R"].to_numpy(float)
    totR = df["total_cost_R"].to_numpy(float)
    wins = net > 0
    pos = net[net > 0].sum()
    neg = -net[net < 0].sum()
    pf = float(pos / neg) if neg > 0 else (float("inf") if pos > 0 else None)
    ci_lo, ci_hi = day_bootstrap_ci(netR, df["exit_date"].to_numpy(), n_boot, seed)
    gross_profit_sum = float(df.loc[df["gross_usd"] > 0, "gross_usd"].sum())
    total_cost = float(df["total_cost_usd"].sum())
    explicit_cost = float(df["explicit_cost_usd"].sum())
    spread_cost = float(df["spread_cost_usd"].sum())
    row = {
        "group": group, "level": str(level), "candidate_eligible": bool(candidate_eligible),
        "n": n, "share_pct": round(100.0 * n / len(df_all_ref), 2),
        "days": int(df["exit_date"].nunique()),
        "mean_net_R": round(float(netR.mean()), 4),
        "median_net_R": round(float(np.median(netR)), 4),
        "ci_low_R": ci_lo, "ci_high_R": ci_hi,
        "total_net_usd": round(float(net.sum()), 2),
        "win_rate_pct": round(100.0 * float(wins.mean()), 2),
        "profit_factor": None if pf is None or math.isinf(pf) else round(pf, 3),
        "mean_gross_R": round(float(grossR.mean()), 4),
        "mean_explicit_cost_R": round(float(expR.mean()), 4),
        "mean_spread_cost_R": round(float(sprR.mean()), 4),
        "mean_total_cost_R": round(float(totR.mean()), 4),
        "gross_profit_sum": round(gross_profit_sum, 2),
        "total_cost_usd": round(total_cost, 2),
        "explicit_cost_usd": round(explicit_cost, 2),
        "spread_cost_usd": round(spread_cost, 2),
        "cost_pct_gross_profit": round(100.0 * total_cost / gross_profit_sum, 2) if gross_profit_sum > 0 else None,
        "explicit_pct_gross_profit": round(100.0 * explicit_cost / gross_profit_sum, 2) if gross_profit_sum > 0 else None,
        "spread_pct_gross_profit": round(100.0 * spread_cost / gross_profit_sum, 2) if gross_profit_sum > 0 else None,
    }
    year_ok = True
    for y in YEARS:
        dy = df[df["run_year"] == y]
        row[f"n_{y}"] = int(len(dy))
        row[f"mean_R_{y}"] = round(float(dy["actual_net_R"].mean()), 4) if len(dy) else None
        if y in (2023, 2024, 2025):
            if len(dy) < MIN_YEAR_N or float(dy["actual_net_R"].mean()) <= 0:
                year_ok = False
        else:
            if len(dy) < MIN_YEAR_N or float(dy["actual_net_R"].mean()) <= 0:
                year_ok = False
    row["all_year_stable_positive"] = bool(year_ok)
    row["candidate_positive"] = bool(candidate_eligible and n >= 300 and row["days"] >= 100 and
                                     row["mean_net_R"] > 0 and (ci_lo is not None and ci_lo > 0) and year_ok)
    # include averages for context only when useful.
    row["mean_risk_usd"] = round(float(df["risk_usd"].mean()), 2)
    row["mean_lots"] = round(float(df["lots"].mean()), 4)
    return row


df_all_ref = None  # set in main before group_stats calls


def clean_json(obj):
    if isinstance(obj, dict):
        return {k: clean_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [clean_json(v) for v in obj]
    if isinstance(obj, (np.floating, float)):
        if obj is None or math.isnan(float(obj)) or math.isinf(float(obj)):
            return None
        return float(obj)
    if isinstance(obj, (np.integer, int)):
        return int(obj)
    if isinstance(obj, (np.bool_, bool)):
        return bool(obj)
    return obj


def main():
    global df_all_ref
    args = parse_args()
    runs_root = Path(args.runs_root)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    print("loading bars...")
    bars = load_bars(Path(args.hcc_dir), Path(args.hcc_reader))
    print(f"bars: {len(bars)} | {bars['dt'].min()} .. {bars['dt'].max()}")
    print("computing causal features...")
    bars = compute_features(bars)

    all_tr = []
    run_quality = {}
    run_meta = {}
    for y in YEARS:
        run_dir = runs_root / f"p2a_year_{y}"
        report_path = run_dir / "smc_tester_report.htm"
        logs = sorted(run_dir.glob("*.log"), key=lambda p: p.stat().st_size)
        if not report_path.exists() or not logs:
            raise RuntimeError(f"missing report/log for year {y}: {run_dir}")
        log_path = logs[-1]
        print(f"[{y}] parsing {report_path.name} and {log_path.name} ...")
        tr, meta = parse_report(report_path)
        opens, log_meta = parse_last_run_log(log_path)
        acct = log_meta["account"] or {}
        checks = {
            "report_trades": int(len(tr)),
            "log_open_lines": int(len(opens)),
            "report_total_net_profit": meta.get("total_net_profit"),
            "sum_trade_net_usd": round(float(tr["actual_net_usd"].sum()), 2),
            "report_leverage": meta.get("leverage"),
            "log_leverage": acct.get("leverage"),
            "report_quality": meta.get("quality"),
            "report_profit_factor": meta.get("profit_factor"),
            "report_bars": meta.get("bars"),
            "report_ticks": meta.get("ticks"),
            "init": log_meta.get("init"),
            "account": acct,
            "trade_first_in": str(tr["in_time"].min()),
            "trade_last_out": str(tr["out_time"].max()),
        }
        if checks["report_trades"] != checks["log_open_lines"]:
            raise RuntimeError(f"{y}: report trades {checks['report_trades']} != log opens {checks['log_open_lines']}")
        if meta.get("leverage") != "1:1000" or acct.get("leverage") != 1000:
            raise RuntimeError(f"{y}: leverage not 1:1000: report={meta.get('leverage')} log={acct.get('leverage')}")
        if meta.get("quality") != "100%":
            raise RuntimeError(f"{y}: report data quality is {meta.get('quality')} != 100%")
        if abs(checks["sum_trade_net_usd"] - float(meta.get("total_net_profit", 0.0))) > 0.05:
            raise RuntimeError(f"{y}: sum net {checks['sum_trade_net_usd']} != report total {meta.get('total_net_profit')}")
        feat = build_trade_features(tr, opens, bars, y)
        run_quality[str(y)] = checks
        run_meta[str(y)] = meta
        all_tr.append(feat)

    df_all = pd.concat(all_tr, ignore_index=True)
    df_all["dir_name"] = df_all["dir"].map({1: "BUY", -1: "SELL"})
    df_all_ref = df_all
    if not df_all["entry_bar_exact"].all():
        print(f"warning: {(~df_all['entry_bar_exact']).sum()} entries without exact minute bar; features still use prior bar")
    print(f"total trades: {len(df_all)}")
    print("ST recompute check:", round(100.0 * df_all["st_feature_ok"].mean(), 2), "% | ema slope align:",
          round(100.0 * df_all["ema_both_slope_align"].mean(), 2), "% | feature_na:", int(df_all["feature_na"].sum()))
    if df_all["st_feature_ok"].mean() < 0.95:
        print("WARNING: SuperTrend recompute matches <95% of entries; check before interpreting prior_trend_bucket")
    if df_all["feature_na"].any():
        raise RuntimeError("missing feature values in trade sample; check warm-up")

    # Summary groups.
    rows = []
    def add_group(group, level_col, eligible=False, mask=None):
        sub = df_all if mask is None else df_all[mask]
        r = group_stats(sub, group, str(level_col), args.bootstrap, args.seed, eligible)
        if r is not None:
            rows.append(r)

    add_group("overall", "ALL", eligible=False)
    add_group("year", "run_year", eligible=False)
    for col, name, elig in [
        ("dir_name", "dir", True), ("session", "session", True), ("entry_hour", "hour", False),
        ("dow", "dow", False), ("adx_regime", "adx_regime", True), ("atr_regime", "atr_regime", True),
        ("ema_sep_bucket", "ema_sep_bucket", True), ("prior_trend_bucket", "prior_trend_bucket", True),
        ("htf_align", "htf_align", True), ("exit_type", "exit_type", False), ("hold_bucket", "hold_bucket", False),
    ]:
        for lv in sorted(df_all[col].unique()):
            add_group(name, lv, elig, df_all[col] == lv)
    # Cross groups (exploratory only; never candidate_positive).
    crosses = [
        ("dir_name", "adx_regime", "dir_x_adx"),
        ("dir_name", "session", "dir_x_session"),
        ("dir_name", "atr_regime", "dir_x_atr"),
        ("dir_name", "htf_align", "dir_x_htf"),
        ("adx_regime", "atr_regime", "adx_x_atr"),
        ("dir_name", "prior_trend_bucket", "dir_x_prior_trend"),
    ]
    for c1, c2, name in crosses:
        for lv1 in sorted(df_all[c1].unique()):
            for lv2 in sorted(df_all[c2].unique()):
                add_group(name, f"{lv1}|{lv2}", False, (df_all[c1] == lv1) & (df_all[c2] == lv2))

    summary = pd.DataFrame(rows)
    # stable ordering: overall, year, then groups in fixed order.
    order = ["overall", "year", "dir", "session", "hour", "dow", "adx_regime", "atr_regime",
             "ema_sep_bucket", "prior_trend_bucket", "htf_align", "exit_type", "hold_bucket",
             "dir_x_adx", "dir_x_session", "dir_x_atr", "dir_x_htf", "adx_x_atr", "dir_x_prior_trend"]
    summary["_ord"] = summary["group"].map({g: i for i, g in enumerate(order)})
    summary = summary.sort_values(["_ord", "level"], kind="stable").drop(columns=["_ord"]).reset_index(drop=True)

    # Optional continuous-run comparison (whole run parsed only for overall sanity).
    cont = None
    cont_dir = runs_root / "p2a_extended_lev1000"
    if (cont_dir / "smc_tester_report.htm").exists():
        try:
            ctr, cmeta = parse_report(cont_dir / "smc_tester_report.htm")
            clogs = sorted(cont_dir.glob("*.log"), key=lambda p: p.stat().st_size)
            copens, clog = parse_last_run_log(clogs[-1]) if clogs else ({}, {})
            last_run = ctr[ctr["in_time"] >= pd.Timestamp("2023-03-01")]
            cont = {
                "report_total_net_profit": cmeta.get("total_net_profit"),
                "report_trades": cmeta.get("total_trades"),
                "report_leverage": cmeta.get("leverage"),
                "report_profit_factor": cmeta.get("profit_factor"),
                "report_quality": cmeta.get("quality"),
                "parsed_trades": int(len(ctr)),
                "log_open_lines": int(len(copens)),
                "sum_trade_net_usd": round(float(ctr["actual_net_usd"].sum()), 2),
                "first_in": str(ctr["in_time"].min()), "last_out": str(ctr["out_time"].max()),
                "log_leverage": (clog.get("account") or {}).get("leverage"),
                "trades_by_year": {str(y): int((ctr["in_time"].dt.year == y).sum()) for y in YEARS},
                "net_usd_by_year": {str(y): round(float(ctr.loc[ctr["in_time"].dt.year == y, "actual_net_usd"].sum()), 2) for y in YEARS},
            }
        except Exception as e:
            cont = {"error": str(e)}

    # Outputs.
    trade_cols = [
        "ticket", "out_ticket", "run_year", "dir", "lots", "entry", "exit", "in_time", "out_time",
        "gross_usd", "comm_in", "comm_out", "swap_usd", "actual_net_usd", "exit_type", "hold_minutes",
        "risk_usd", "sl", "tp", "sl_dist", "tp_dist", "spread_pts", "actual_net_R", "gross_R",
        "explicit_cost_usd", "explicit_cost_R", "spread_cost_usd", "spread_cost_R", "total_cost_usd", "total_cost_R",
        "entry_hour", "session", "dow", "hold_bucket", "exit_date", "adx14", "adx_regime", "atr_rel", "atr_regime",
        "ema_sep_atr", "ema_sep_bucket", "prior_st_trend_bars", "prior_trend_bucket", "htf_state", "htf_align",
        "st_recomputed_dir", "st_is_flip", "st_feature_ok", "ema_both_slope_align", "entry_bar_exact", "feature_na",
    ]
    trades_out = df_all[trade_cols].copy()
    trades_out["dir_name"] = trades_out["dir"].map({1: "BUY", -1: "SELL"})
    trades_out.to_csv(out_dir / "trades_attribution.csv", index=False, encoding="utf-8-sig")
    summary.to_csv(out_dir / "attribution_summary.csv", index=False, encoding="utf-8-sig")

    payload = {
        "study": "Phase 2A Trade Attribution v1.0",
        "preregistration": "docs/P2A_PREREGISTRATION.md",
        "seed": args.seed, "bootstrap": args.bootstrap,
        "bars": {"n": int(len(bars)), "first": str(bars["dt"].min()), "last": str(bars["dt"].max())},
        "runs": run_meta, "quality": run_quality, "continuous_run_comparison": cont,
        "feature_check": {
            "st_recompute_match_pct": round(100.0 * float(df_all["st_feature_ok"].mean()), 2),
            "ema_slope_align_pct": round(100.0 * float(df_all["ema_both_slope_align"].mean()), 2),
            "feature_na": int(df_all["feature_na"].sum()),
            "entry_bar_exact_pct": round(100.0 * float(df_all["entry_bar_exact"].mean()), 2),
            "trades_total": int(len(df_all)),
            "first_in": str(df_all["in_time"].min()), "last_out": str(df_all["out_time"].max()),
            "sum_net_usd": round(float(df_all["actual_net_usd"].sum()), 2),
            "sum_gross_usd": round(float(df_all["gross_usd"].sum()), 2),
            "sum_explicit_cost_usd": round(float(df_all["explicit_cost_usd"].sum()), 2),
            "sum_spread_cost_usd": round(float(df_all["spread_cost_usd"].sum()), 2),
            "sum_total_cost_usd": round(float(df_all["total_cost_usd"].sum()), 2),
            "mean_net_R": round(float(df_all["actual_net_R"].mean()), 4),
            "mean_gross_R": round(float(df_all["gross_R"].mean()), 4),
            "mean_explicit_cost_R": round(float(df_all["explicit_cost_R"].mean()), 4),
            "mean_spread_cost_R": round(float(df_all["spread_cost_R"].mean()), 4),
            "mean_total_cost_R": round(float(df_all["total_cost_R"].mean()), 4),
        },
        "n_groups": int(len(summary)),
        "candidate_positive_groups": summary.loc[summary["candidate_positive"], ["group", "level", "n", "mean_net_R", "ci_low_R", "ci_high_R"]].to_dict("records") if "candidate_positive" in summary else [],
        "summary": summary.to_dict("records"),
    }
    (out_dir / "attribution_summary.json").write_text(
        json.dumps(clean_json(payload), ensure_ascii=False, indent=2), encoding="utf-8")
    print("wrote", out_dir)
    print("overall:", summary.iloc[0][["n", "mean_net_R", "ci_low_R", "ci_high_R", "total_net_usd", "win_rate_pct", "profit_factor", "mean_gross_R", "mean_explicit_cost_R", "mean_spread_cost_R", "cost_pct_gross_profit"]].to_dict())
    print("candidates:", payload["candidate_positive_groups"])


if __name__ == "__main__":
    main()
