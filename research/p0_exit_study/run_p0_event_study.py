#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P0 exit-study: MFE/MAE telemetry and SuperTrend-reversal counterfactuals.

Reads the MT5 v1.11 backtest report, EA log and M1 history cache, then produces
per-trade diagnostics and a partial-equilibrium event study. No live order or
EA behaviour is changed by this script.

Usage (Anaconda Python 3.13 in this workspace):
  py -3.13 research/p0_exit_study/run_p0_event_study.py \
      --report  <.../smc_tester_report.htm> \
      --log     <.../current_run_v111b.log> \
      --hcc     <.../USDJPY/2026.hcc> \
      --hcc-reader <.../tmp/hcc-reader> \
      --out research/p0_exit_study/out
"""
from __future__ import annotations

import argparse
import io
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

CONTRACT = 100000.0
HORIZONS = (5, 15, 30, 60, 120)
END_DEFAULT = "2026-12-18 23:59"


def parse_args():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", required=True)
    ap.add_argument("--log", required=True)
    ap.add_argument("--hcc", required=True)
    ap.add_argument("--hcc-reader", required=True)
    ap.add_argument("--out", default=str(Path(__file__).parent / "out"))
    ap.add_argument("--end", default=END_DEFAULT)
    ap.add_argument("--spread", type=float, default=0.001, help="USDJPY spread in price units (1 point)")
    ap.add_argument("--bootstrap", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=20261229)
    return ap.parse_args()


def parse_report(path: Path) -> pd.DataFrame:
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
        raise RuntimeError("deals table with in/out rows not found in report")
    cols = ["time", "deal", "symbol", "type", "direction", "lots", "price", "order",
            "commission", "swap", "profit", "balance", "comment"]
    d = table.iloc[:, :13].copy()
    d.columns = cols
    d = d[d["direction"].isin(["in", "out"])].copy().reset_index(drop=True)
    for c in ("deal", "lots", "price", "commission", "swap", "profit", "balance"):
        d[c] = pd.to_numeric(d[c].astype(str).str.replace(" ", "", regex=False).str.replace(",", "", regex=False))
    if len(d) % 2 != 0:
        raise RuntimeError(f"unpaired deal rows: {len(d)}")
    ins = d.iloc[0::2].reset_index(drop=True)
    outs = d.iloc[1::2].reset_index(drop=True)
    if not ((ins["direction"] == "in").all() and (outs["direction"] == "out").all()):
        raise RuntimeError("deals are not alternating in/out")
    if not ((ins["type"].str.lower().map({"buy": 1, "sell": -1}) + outs["type"].str.lower().map({"buy": 1, "sell": -1})) == 0).all():
        raise RuntimeError("in/out types are not opposite")
    comment = outs["comment"].fillna("").astype(str)
    exit_type = np.where(comment.str.startswith("tp "), "TP",
                         np.where(comment.str.startswith("sl "), "SL", "ST_REVERSE"))
    tr = pd.DataFrame({
        "ticket": ins["deal"].astype(int),
        "out_ticket": outs["deal"].astype(int),
        "dir": ins["type"].str.lower().map({"buy": 1, "sell": -1}).astype(int),
        "lots": ins["lots"].astype(float),
        "entry": ins["price"].astype(float),
        "exit": outs["price"].astype(float),
        "in_time": pd.to_datetime(ins["time"]),
        "out_time": pd.to_datetime(outs["time"]),
        "gross_usd": outs["profit"].astype(float),
        "comm_in": ins["commission"].astype(float),
        "comm_out": outs["commission"].astype(float),
        "swap_usd": outs["swap"].astype(float),
        "exit_type": exit_type,
        "out_comment": comment,
    })
    tr["actual_net_usd"] = (tr["gross_usd"] + tr["comm_in"] + tr["comm_out"] + tr["swap_usd"]).round(2)
    return tr


def parse_log(log_path: Path):
    b = Path(log_path).read_bytes()
    text = b.decode("utf-16-be", "ignore") if (len(b) >= 2 and b[0] == 0 and b[1] != 0) else b.decode("utf-16", "ignore")
    lines = text.splitlines()
    init_idx = [i for i, l in enumerate(lines) if "[INFO][INIT]" in l]
    cur = lines[init_idx[-1]:] if init_idx else lines
    opens = {}
    signals = {}
    open_re = re.compile(
        r"(\d{4}\.\d{2}\.\d{2} \d{2}:\d{2}:\d{2}).*\[TRADE\]\[OPEN\] dir=(\w+) lots=([\d.]+) "
        r"risk=([\d.]+) sl=([\d.]+) tp=([\d.]+) slDist=([\d.]+) tpDist=([\d.]+) spread=(\d+) ticket=(\d+)"
    )
    sig_re = re.compile(r"bar=(\d{4}\.\d{2}\.\d{2} \d{2}:\d{2}) ST=(\w+) EMA=(\w+) rawL=(\d) rawS=(\d) trigL=(\d) trigS=(\d)")
    for l in cur:
        if "[TRADE][OPEN]" in l:
            m = open_re.search(l)
            if m:
                opens[int(m.group(10))] = {
                    "open_time": m.group(1), "dir": m.group(2), "lots": float(m.group(3)),
                    "risk": float(m.group(4)), "sl": float(m.group(5)), "tp": float(m.group(6)),
                    "sl_dist": float(m.group(7)), "tp_dist": float(m.group(8)),
                    "spread_pts": int(m.group(9)),
                }
        elif "[INFO][SIGNAL]" in l and "bar=" in l:
            m = sig_re.search(l)
            if m:
                signals[pd.Timestamp(m.group(1).replace(".", "-"))] = {
                    "st": m.group(2), "ema": m.group(3),
                    "rawL": int(m.group(4)), "rawS": int(m.group(5)),
                    "trigL": int(m.group(6)), "trigS": int(m.group(7)),
                }
    return opens, signals


def load_bars(hcc: Path, hcc_reader: Path, end: pd.Timestamp):
    sys.path.insert(0, str(hcc_reader))
    from hcc_reader import read_hcc
    df = read_hcc(str(hcc), as_dataframe=True)
    df["dt"] = df["datetime"].dt.tz_localize(None)
    df = df.sort_values("dt").reset_index(drop=True)
    df = df[df["dt"] <= end].reset_index(drop=True)
    return df


def state_at_exit(t: pd.Timestamp, signals: dict):
    """Latest closed-bar signal strictly before exit time (normally exit-1min)."""
    k = t.floor("min")
    for back in range(1, 6):
        key = k - pd.Timedelta(minutes=back)
        if key in signals:
            return signals[key]
    return {"st": "unknown", "ema": "unknown", "rawL": 0, "rawS": 0, "trigL": 0, "trigS": 0}


def bootstrap_mean_ci(values: np.ndarray, day_codes: np.ndarray, n_boot: int, seed: int):
    """Cluster bootstrap by exit date (days). Returns (lo, hi) 95% percentile CI."""
    v = np.asarray(values, dtype=float)
    if len(v) == 0:
        return [None, None]
    uniq = np.unique(day_codes)
    rng = np.random.default_rng(seed)
    means = np.empty(n_boot, dtype=float)
    # Pre-split by day for speed.
    parts = [v[day_codes == u] for u in uniq]
    for b in range(n_boot):
        draw = rng.integers(0, len(parts), len(parts))
        totals = sum(parts[j].sum() for j in draw)
        counts = sum(len(parts[j]) for j in draw)
        means[b] = totals / counts if counts else np.nan
    return [round(float(np.nanpercentile(means, 2.5)), 4), round(float(np.nanpercentile(means, 97.5)), 4)]


def pct(x, digits=1):
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return None
    return round(float(x) * 100.0, digits)


def describe(v):
    v = np.asarray(v, dtype=float)
    v = v[np.isfinite(v)]
    if len(v) == 0:
        return {"n": 0}
    return {
        "n": int(len(v)), "mean": round(float(v.mean()), 4), "median": round(float(np.median(v)), 4),
        "std": round(float(v.std(ddof=1)), 4) if len(v) > 1 else 0.0,
        "p10": round(float(np.percentile(v, 10)), 4), "p90": round(float(np.percentile(v, 90)), 4),
        "min": round(float(v.min()), 4), "max": round(float(v.max()), 4),
    }


def gross_usd(direction: int, entry: float, exit_price: float, lots: float) -> float:
    return round(direction * (exit_price - entry) * lots * CONTRACT / exit_price + 1e-9, 2)


def simulate(trade, sl, tp, i_start, dt, op, hi, lo, end_idx, spread, horizon_min=None):
    """Forward OHLC simulation from bar i_start. SL is checked before TP in the
    same bar (conservative). horizon_min=None means hold until TP/SL or data end.
    Returns dict or None if unresolved."""
    n = len(dt)
    if i_start < 0 or i_start >= n:
        return None
    end_idx = min(end_idx, n - 1)
    if i_start > end_idx:
        return None
    d = int(trade["dir"])
    t0 = trade["out_time"]
    target = (t0 + pd.Timedelta(minutes=horizon_min)) if horizon_min is not None else None
    if target is not None and target > dt[end_idx] + pd.Timedelta(seconds=59):
        return None
    last = end_idx
    for j in range(i_start, end_idx + 1):
        bt = dt[j]
        if target is not None and bt >= target:
            # Time-based exit at first bar open at/after target.
            px = float(op[j]) if d == 1 else float(op[j]) + spread
            return {"exit_time": bt, "exit_px": px, "reason": "TIME"}
        # If this bar starts after target, handled above; bar is entirely before target.
        if d == 1:
            hit_sl = lo[j] <= sl + 1e-12
            hit_tp = hi[j] >= tp - 1e-12
        else:
            hit_sl = hi[j] + spread >= sl - 1e-12
            hit_tp = lo[j] + spread <= tp + 1e-12
        if hit_sl:
            return {"exit_time": bt, "exit_px": float(sl), "reason": "SL"}
        if hit_tp:
            return {"exit_time": bt, "exit_px": float(tp), "reason": "TP"}
        if horizon_min is None and j == last:
            return None
    return None


def summarize_event_block(df: pd.DataFrame, args) -> dict:
    """Summarize one subset of ST-exit events."""
    out = {"n": int(len(df))}
    if len(df) == 0:
        return out
    out["actual_net_R"] = describe(df["actual_net_R"])
    out["actual_gross_R"] = describe(df["gross_R"])
    out["mfe_R"] = describe(df["MFE_R"])
    out["mae_R"] = describe(df["MAE_R"])
    out["pct_actual_net_positive"] = pct((df["actual_net_R"] > 0).mean())
    out["pct_mfe_ge_1R"] = pct((df["MFE_R"] >= 1.0).mean())
    out["pct_mfe_ge_1p5R"] = pct((df["MFE_R"] >= 1.5).mean())
    out["pct_mfe_ge_2R"] = pct((df["MFE_R"] >= 2.0).mean())
    day_codes = df["exit_date"].astype(str).to_numpy()
    scenarios = {}
    for h in HORIZONS:
        c = f"h{h}"
        sub = df[df[f"{c}_resolved"].astype(bool)]
        s = {"n": int(len(df)), "n_resolved": int(len(sub)), "n_unresolved": int(len(df) - len(sub))}
        if len(sub):
            s["delta_gross_R"] = describe(sub[f"{c}_delta_gross_R"])
            s["delta_net_R"] = describe(sub[f"{c}_delta_net_R"])
            s["cf_net_R"] = describe(sub[f"{c}_net_R"])
            s["pct_delta_positive"] = pct((sub[f"{c}_delta_gross_R"] > 0).mean())
            s["total_delta_gross_usd"] = round(float(sub[f"{c}_delta_gross_usd"].sum()), 2)
            s["total_delta_net_usd"] = round(float(sub[f"{c}_delta_net_usd"].sum()), 2)
            s["mean_ci95_gross_R"] = bootstrap_mean_ci(sub[f"{c}_delta_gross_R"].to_numpy(), sub["exit_date"].astype(str).to_numpy(), args.bootstrap, args.seed + h)
            s["mean_ci95_net_R"] = bootstrap_mean_ci(sub[f"{c}_delta_net_R"].to_numpy(), sub["exit_date"].astype(str).to_numpy(), args.bootstrap, args.seed + h + 1000)
            s["reason_counts"] = sub[f"{c}_reason"].value_counts().to_dict()
            s["hold_min"] = describe(sub[f"{c}_hold_min"])
        scenarios[c] = s
    c = "hold"
    sub = df[df[f"{c}_resolved"].astype(bool)]
    s = {"n": int(len(df)), "n_resolved": int(len(sub)), "n_unresolved": int(len(df) - len(sub))}
    if len(sub):
        s["delta_gross_R"] = describe(sub[f"{c}_delta_gross_R"])
        s["delta_net_R"] = describe(sub[f"{c}_delta_net_R"])
        s["cf_net_R"] = describe(sub[f"{c}_net_R"])
        s["pct_delta_positive"] = pct((sub[f"{c}_delta_gross_R"] > 0).mean())
        s["total_delta_gross_usd"] = round(float(sub[f"{c}_delta_gross_usd"].sum()), 2)
        s["total_delta_net_usd"] = round(float(sub[f"{c}_delta_net_usd"].sum()), 2)
        s["mean_ci95_gross_R"] = bootstrap_mean_ci(sub[f"{c}_delta_gross_R"].to_numpy(), sub["exit_date"].astype(str).to_numpy(), args.bootstrap, args.seed + 9000)
        s["mean_ci95_net_R"] = bootstrap_mean_ci(sub[f"{c}_delta_net_R"].to_numpy(), sub["exit_date"].astype(str).to_numpy(), args.bootstrap, args.seed + 9100)
        s["reason_counts"] = sub[f"{c}_reason"].value_counts().to_dict()
        s["hold_min"] = describe(sub[f"{c}_hold_min"])
    if "hold_mtm_delta_gross_R" in df.columns:
        unresolved = ~df[f"{c}_resolved"].astype(bool)
        s["unresolved_mtm_delta_gross_R"] = describe(df.loc[unresolved, "hold_mtm_delta_gross_R"])
        s["unresolved_mtm_delta_gross_usd"] = round(float(df.loc[unresolved, "hold_mtm_delta_gross_usd"].sum()), 2)
    scenarios[c] = s
    out["scenarios"] = scenarios
    return out


def main():
    args = parse_args()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    end = pd.Timestamp(args.end)
    spread = float(args.spread)

    tr = parse_report(Path(args.report))
    opens, signals = parse_log(Path(args.log))
    bars = load_bars(Path(args.hcc), Path(args.hcc_reader), end)
    dt = bars["dt"].to_numpy()
    op = bars["open"].to_numpy(np.float64)
    hi = bars["high"].to_numpy(np.float64)
    lo = bars["low"].to_numpy(np.float64)
    cl = bars["close"].to_numpy(np.float64)
    end_idx = len(dt) - 1

    # Join log risk / SL / TP.
    missing = [int(t) for t in tr["ticket"] if int(t) not in opens]
    if missing:
        raise RuntimeError(f"tickets missing in log OPEN lines: {missing[:5]} (total {len(missing)})")
    tr["risk_usd"] = tr["ticket"].map(lambda t: opens[int(t)]["risk"])
    tr["sl"] = tr["ticket"].map(lambda t: opens[int(t)]["sl"])
    tr["tp"] = tr["ticket"].map(lambda t: opens[int(t)]["tp"])
    tr["sl_dist"] = tr["ticket"].map(lambda t: opens[int(t)]["sl_dist"])
    tr["tp_dist"] = tr["ticket"].map(lambda t: opens[int(t)]["tp_dist"])
    tr["log_dir"] = tr["ticket"].map(lambda t: opens[int(t)]["dir"])
    if not ((tr["dir"].map({1: "BUY", -1: "SELL"}) == tr["log_dir"].str.upper()).all()):
        raise RuntimeError("direction mismatch between report and log")
    tr["actual_net_R"] = tr["actual_net_usd"] / tr["risk_usd"]
    tr["gross_R"] = tr["gross_usd"] / tr["risk_usd"]
    tr["R_price"] = (tr["sl"] - tr["entry"]).abs()

    # State at ST flip (latest closed-bar signal before exit).
    states = tr["out_time"].map(lambda t: state_at_exit(t, signals))
    tr["st_state"] = states.map(lambda s: s["st"])
    tr["ema_state"] = states.map(lambda s: s["ema"])
    tr["exit_date"] = tr["out_time"].dt.date.astype(str)
    tr["entry_hour"] = tr["in_time"].dt.hour
    tr["hold_minutes"] = (tr["out_time"] - tr["in_time"]).dt.total_seconds() / 60.0

    # MFE/MAE per trade (M1 OHLC bid approximation).
    mfe_r, mae_r, bars_held, mfe_min, mae_min = [], [], [], [], []
    for r in tr.itertuples(index=False):
        in_t = r.in_time
        out_t = r.out_time
        # First bar at/after entry time; a :30 entry starts at the next whole bar.
        i0 = int(np.searchsorted(dt, np.datetime64(in_t if in_t.second else in_t.floor("min")), side="left"))
        if r.exit_type == "ST_REVERSE":
            i1 = int(np.searchsorted(dt, np.datetime64(out_t.floor("min")), side="left")) - 1
        else:
            i1 = int(np.searchsorted(dt, np.datetime64(out_t.floor("min")), side="right")) - 1
        i0 = max(0, min(i0, end_idx))
        i1 = max(-1, min(i1, end_idx))
        if i1 >= i0:
            hmax = float(np.max(hi[i0:i1 + 1]))
            lmin = float(np.min(lo[i0:i1 + 1]))
            # Include actual entry/exit prices as path points.
            hmax = max(hmax, float(r.entry), float(r.exit))
            lmin = min(lmin, float(r.entry), float(r.exit))
            jmax = i0 + int(np.argmax(hi[i0:i1 + 1]))
            jmin = i0 + int(np.argmin(lo[i0:i1 + 1]))
            bars_held.append(i1 - i0 + 1)
            tmax = dt[jmax]
            tmin = dt[jmin]
        else:
            hmax = max(float(r.entry), float(r.exit))
            lmin = min(float(r.entry), float(r.exit))
            bars_held.append(0)
            tmax = tmin = in_t
        if r.dir == 1:
            mfe_p = hmax - r.entry
            mae_p = r.entry - lmin
        else:
            mfe_p = r.entry - lmin
            mae_p = hmax - r.entry
        rp = float(r.R_price) if r.R_price > 0 else 0.15
        mfe_r.append(mfe_p / rp)
        mae_r.append(mae_p / rp)
        mfe_min.append(max(0.0, (pd.Timestamp(tmax) - in_t).total_seconds() / 60.0))
        mae_min.append(max(0.0, (pd.Timestamp(tmin) - in_t).total_seconds() / 60.0))
    tr["MFE_R"] = np.round(mfe_r, 4)
    tr["MAE_R"] = np.round(mae_r, 4)
    tr["MFE_usd"] = (tr["MFE_R"] * tr["risk_usd"]).round(2)
    tr["MAE_usd"] = (tr["MAE_R"] * tr["risk_usd"]).round(2)
    tr["bars_held_ohlc"] = bars_held
    tr["minutes_to_MFE"] = np.round(mfe_min, 1)
    tr["minutes_to_MAE"] = np.round(mae_min, 1)
    tr["exit_efficiency_gross"] = np.where(tr["MFE_R"] > 1e-9, tr["gross_R"] / tr["MFE_R"], np.nan)
    tr["giveback_R"] = (tr["MFE_R"] - tr["gross_R"]).round(4)
    tr["mfe_ge_1R"] = tr["MFE_R"] >= 1.0
    tr["mfe_ge_1p5R"] = tr["MFE_R"] >= 1.5
    tr["mfe_ge_2R"] = tr["MFE_R"] >= 2.0

    # Counterfactual event study on SuperTrend-reversal exits.
    st = tr[tr["exit_type"] == "ST_REVERSE"].copy().reset_index(drop=True)
    ev = st[["ticket", "dir", "lots", "entry", "exit", "in_time", "out_time", "sl", "tp",
             "risk_usd", "gross_usd", "actual_net_usd", "actual_net_R", "gross_R", "MFE_R", "MAE_R",
             "exit_efficiency_gross", "giveback_R", "st_state", "ema_state", "exit_date",
             "minutes_to_MFE", "minutes_to_MAE", "hold_minutes"]].copy()
    ev.rename(columns={"exit": "actual_exit", "out_time": "event_time"}, inplace=True)
    # Time to exit for hold scenario.
    for h in HORIZONS:
        c = f"h{h}"
        cols = {f"{c}_resolved": [], f"{c}_reason": [], f"{c}_exit_time": [], f"{c}_exit_px": [],
                f"{c}_gross_usd": [], f"{c}_net_usd": [], f"{c}_gross_R": [], f"{c}_net_R": [],
                f"{c}_delta_gross_usd": [], f"{c}_delta_net_usd": [], f"{c}_delta_gross_R": [],
                f"{c}_delta_net_R": [], f"{c}_hold_min": []}
        for r in st.itertuples(index=False):
            i_start = int(np.searchsorted(dt, np.datetime64(r.out_time.floor("min")), side="left"))
            res = simulate(r._asdict(), float(r.sl), float(r.tp), i_start, dt, op, hi, lo, end_idx, spread, h)
            for k in cols:
                cols[k].append(False if k.endswith("_resolved") else None)
            if res is None:
                continue
            g = gross_usd(int(r.dir), float(r.entry), float(res["exit_px"]), float(r.lots))
            gr = g / float(r.risk_usd)
            delta_g = g - float(r.gross_usd)
            delta_gr = gr - float(r.gross_R)
            # Commission is unchanged; swap change from a longer hold is not modelled
            # (kept at the actual trade's swap), so incremental net == incremental gross.
            n = round(float(r.actual_net_usd) + delta_g, 2)
            nr = float(r.actual_net_R) + delta_gr
            k = len(cols[f"{c}_resolved"]) - 1
            cols[f"{c}_resolved"][k] = True
            cols[f"{c}_reason"][k] = res["reason"]
            cols[f"{c}_exit_time"][k] = res["exit_time"]
            cols[f"{c}_exit_px"][k] = res["exit_px"]
            cols[f"{c}_gross_usd"][k] = g
            cols[f"{c}_net_usd"][k] = n
            cols[f"{c}_gross_R"][k] = gr
            cols[f"{c}_net_R"][k] = nr
            cols[f"{c}_delta_gross_usd"][k] = round(delta_g, 2)
            cols[f"{c}_delta_net_usd"][k] = round(delta_g, 2)
            cols[f"{c}_delta_gross_R"][k] = delta_gr
            cols[f"{c}_delta_net_R"][k] = delta_gr
            cols[f"{c}_hold_min"][k] = (pd.Timestamp(res["exit_time"]) - r.out_time).total_seconds() / 60.0
        for k, v in cols.items():
            ev[k] = v
    # Hold until original TP/SL (no time limit).
    c = "hold"
    cols = {f"{c}_resolved": [], f"{c}_reason": [], f"{c}_exit_time": [], f"{c}_exit_px": [],
            f"{c}_gross_usd": [], f"{c}_net_usd": [], f"{c}_gross_R": [], f"{c}_net_R": [],
            f"{c}_delta_gross_usd": [], f"{c}_delta_net_usd": [], f"{c}_delta_gross_R": [],
            f"{c}_delta_net_R": [], f"{c}_hold_min": []}
    ev["hold_mtm_delta_gross_usd"] = np.nan
    ev["hold_mtm_delta_gross_R"] = np.nan
    for r in st.itertuples(index=False):
        i_start = int(np.searchsorted(dt, np.datetime64(r.out_time.floor("min")), side="left"))
        res = simulate(r._asdict(), float(r.sl), float(r.tp), i_start, dt, op, hi, lo, end_idx, spread, None)
        for k in cols:
            cols[k].append(False if k.endswith("_resolved") else None)
        k = len(cols[f"{c}_resolved"]) - 1
        if res is None:
            # Mark-to-market at last available close for transparency only.
            px = float(cl[end_idx]) if int(r.dir) == 1 else float(cl[end_idx]) + spread
            g = gross_usd(int(r.dir), float(r.entry), px, float(r.lots))
            ev.at[k, "hold_mtm_delta_gross_usd"] = round(g - float(r.gross_usd), 2)
            ev.at[k, "hold_mtm_delta_gross_R"] = (g - float(r.gross_usd)) / float(r.risk_usd)
            continue
        g = gross_usd(int(r.dir), float(r.entry), float(res["exit_px"]), float(r.lots))
        gr = g / float(r.risk_usd)
        delta_g = g - float(r.gross_usd)
        delta_gr = gr - float(r.gross_R)
        n = round(float(r.actual_net_usd) + delta_g, 2)
        nr = float(r.actual_net_R) + delta_gr
        cols[f"{c}_resolved"][k] = True
        cols[f"{c}_reason"][k] = res["reason"]
        cols[f"{c}_exit_time"][k] = res["exit_time"]
        cols[f"{c}_exit_px"][k] = res["exit_px"]
        cols[f"{c}_gross_usd"][k] = g
        cols[f"{c}_net_usd"][k] = n
        cols[f"{c}_gross_R"][k] = gr
        cols[f"{c}_net_R"][k] = nr
        cols[f"{c}_delta_gross_usd"][k] = round(delta_g, 2)
        cols[f"{c}_delta_net_usd"][k] = round(delta_g, 2)
        cols[f"{c}_delta_gross_R"][k] = delta_gr
        cols[f"{c}_delta_net_R"][k] = delta_gr
        cols[f"{c}_hold_min"][k] = (pd.Timestamp(res["exit_time"]) - r.out_time).total_seconds() / 60.0
    for k, v in cols.items():
        ev[k] = v
    ev["actual_giveback_R"] = ev["giveback_R"]

    # -------- summaries --------
    summary = {
        "meta": {
            "report": str(Path(args.report).resolve()),
            "log": str(Path(args.log).resolve()),
            "hcc": str(Path(args.hcc).resolve()),
            "bars_loaded": int(len(bars)),
            "last_bar": str(bars["dt"].iloc[-1]),
            "horizons_min": list(HORIZONS),
            "spread_points_assumed": spread / 0.001,
            "cost_rule": "commission unchanged; actual swap held constant (longer-hold swap change not modelled)",
            "intrabar_tie_rule": "SL before TP when both touched in the same M1 bar (conservative)",
            "bootstrap": {"unit": "exit calendar date", "n": args.bootstrap, "seed": args.seed},
        },
        "trades": {
            "n": int(len(tr)), "first_time": str(tr["in_time"].min()), "last_time": str(tr["out_time"].max()),
            "exit_type_counts": tr["exit_type"].value_counts().to_dict(),
            "gross_usd": round(float(tr["gross_usd"].sum()), 2),
            "commission_usd": round(float(tr["comm_in"].sum() + tr["comm_out"].sum()), 2),
            "swap_usd": round(float(tr["swap_usd"].sum()), 2),
            "net_usd": round(float(tr["actual_net_usd"].sum()), 2),
            "final_balance_check": round(1000.0 + float(tr["actual_net_usd"].sum()), 2),
            "actual_net_R": describe(tr["actual_net_R"]),
            "gross_R": describe(tr["gross_R"]),
            "hold_minutes": describe(tr["hold_minutes"]),
            "by_exit_type": {}, "by_dir": {},
        },
        "st_exit_events": {
            "all": summarize_event_block(ev, args),
            "by_dir": {}, "by_ema_state": {}, "by_st_state_after_flip": {},
            "by_actual_outcome": {}, "by_mfe_bucket": {},
        },
    }
    for et in ["ST_REVERSE", "TP", "SL"]:
        g = tr[tr["exit_type"] == et]
        block = {
            "n": int(len(g)),
            "net_usd": round(float(g["actual_net_usd"].sum()), 2),
            "gross_usd": round(float(g["gross_usd"].sum()), 2),
            "actual_net_R": describe(g["actual_net_R"]),
            "gross_R": describe(g["gross_R"]),
            "MFE_R": describe(g["MFE_R"]), "MAE_R": describe(g["MAE_R"]),
            "exit_efficiency_gross": describe(g["exit_efficiency_gross"].dropna()),
            "giveback_R": describe(g["giveback_R"]),
            "pct_mfe_positive": pct((g["MFE_R"] > 0).mean()),
            "pct_mfe_ge_1R": pct((g["MFE_R"] >= 1.0).mean()),
            "pct_mfe_ge_1p5R": pct((g["MFE_R"] >= 1.5).mean()),
            "pct_mfe_ge_2R": pct((g["MFE_R"] >= 2.0).mean()),
            "pct_net_positive": pct((g["actual_net_R"] > 0).mean()),
            "hold_minutes": describe(g["hold_minutes"]),
        }
        summary["trades"]["by_exit_type"][et] = block
    for d, g in tr.groupby("dir"):
        key = "BUY" if int(d) == 1 else "SELL"
        summary["trades"]["by_dir"][key] = {
            "n": int(len(g)), "net_usd": round(float(g["actual_net_usd"].sum()), 2),
            "gross_usd": round(float(g["gross_usd"].sum()), 2),
            "actual_net_R": describe(g["actual_net_R"]), "gross_R": describe(g["gross_R"]),
            "MFE_R": describe(g["MFE_R"]), "MAE_R": describe(g["MAE_R"]),
            "exit_efficiency_gross": describe(g["exit_efficiency_gross"].dropna()),
            "pct_mfe_ge_1R": pct((g["MFE_R"] >= 1.0).mean()),
            "pct_mfe_ge_1p5R": pct((g["MFE_R"] >= 1.5).mean()),
            "pct_mfe_ge_2R": pct((g["MFE_R"] >= 2.0).mean()),
        }
    # ST event subsets.
    for d, g in ev.groupby("dir"):
        summary["st_exit_events"]["by_dir"]["BUY" if int(d) == 1 else "SELL"] = summarize_event_block(g, args)
    for k, g in ev.groupby("ema_state"):
        summary["st_exit_events"]["by_ema_state"][str(k)] = summarize_event_block(g, args)
    for k, g in ev.groupby("st_state"):
        summary["st_exit_events"]["by_st_state_after_flip"][str(k)] = summarize_event_block(g, args)
    ev["actual_win"] = np.where(ev["actual_net_R"] > 0, "winner", "loser")
    for k, g in ev.groupby("actual_win"):
        summary["st_exit_events"]["by_actual_outcome"][str(k)] = summarize_event_block(g, args)
    ev["mfe_bucket"] = pd.cut(ev["MFE_R"], bins=[-np.inf, 0.0, 0.5, 1.0, 1.5, np.inf],
                              labels=["<=0R", "0-0.5R", "0.5-1.0R", "1.0-1.5R", ">=1.5R"]).astype(str)
    for k in ["<=0R", "0-0.5R", "0.5-1.0R", "1.0-1.5R", ">=1.5R"]:
        g = ev[ev["mfe_bucket"] == k]
        summary["st_exit_events"]["by_mfe_bucket"][k] = summarize_event_block(g, args)

    # Write outputs.
    tr_out = tr.drop(columns=["out_comment"]).copy()
    tr_out.to_csv(out_dir / "trades_enriched.csv", index=False, encoding="utf-8-sig")
    ev_out = ev.drop(columns=["actual_giveback_R"]).copy()
    ev_out.to_csv(out_dir / "st_exit_event_study.csv", index=False, encoding="utf-8-sig")
    (out_dir / "p0_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

    # Console smoke output.
    print("trades", len(tr), "exit types", tr["exit_type"].value_counts().to_dict(), "net", summary["trades"]["net_usd"])
    for et in ["ST_REVERSE", "TP", "SL"]:
        b = summary["trades"]["by_exit_type"][et]
        print(et, "n", b["n"], "net$", b["net_usd"], "MFE_R", b["MFE_R"]["mean"], "/", b["MFE_R"]["median"],
              "MAE_R", b["MAE_R"]["mean"], "/", b["MAE_R"]["median"], "eff", b["exit_efficiency_gross"]["mean"],
              "giveback", b["giveback_R"]["mean"], "mfe>=1R%", b["pct_mfe_ge_1R"], "mfe>=1.5R%", b["pct_mfe_ge_1p5R"])
    print("ST events", len(ev), "hold resolved", summary["st_exit_events"]["all"]["scenarios"]["hold"]["n_resolved"])
    for k in ["h5", "h15", "h30", "h60", "h120", "hold"]:
        s = summary["st_exit_events"]["all"]["scenarios"][k]
        if s.get("n_resolved"):
            print(k, "n_res", s["n_resolved"], "mean delta grossR", s["delta_gross_R"]["mean"], "CI", s["mean_ci95_gross_R"],
                  "median", s["delta_gross_R"]["median"], "pos%", s["pct_delta_positive"], "total$", s["total_delta_gross_usd"],
                  "reasons", s["reason_counts"])
    print("wrote", out_dir)


if __name__ == "__main__":
    main()
