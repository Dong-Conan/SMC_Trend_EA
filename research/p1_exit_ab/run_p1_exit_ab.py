#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P1 pre-registered exit-rule A/B/C event-level study (read-only).

The rules and decision gate are locked in docs/P1_PREREGISTRATION.md before
this script was run. This script does not modify the EA or place orders.

Usage:
  py -3.13 research/p1_exit_ab/run_p1_exit_ab.py \
      --baseline-dir research/p1_exit_ab/out/baseline \
      --hcc <.../USDJPY/2026.hcc> --hcc-reader <.../tmp/hcc-reader> \
      --out research/p1_exit_ab/out/ab
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

CONTRACT = 100000.0
POINT = 0.001
IS_START = pd.Timestamp("2026-09-01 00:00:00")
IS_END = pd.Timestamp("2026-10-31 23:59:59")
OOS_START = pd.Timestamp("2026-11-01 00:00:00")
OOS_END = pd.Timestamp("2026-12-20 23:59:59")


def parse_args():
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline-dir", required=True)
    ap.add_argument("--hcc", required=True)
    ap.add_argument("--hcc-reader", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--spread", type=float, default=POINT)
    ap.add_argument("--horizon-min", type=int, default=60)
    ap.add_argument("--mfe-cap", type=float, default=0.5)
    ap.add_argument("--bootstrap", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=20261229)
    ap.add_argument("--end", default="2026-12-18 23:59:59")
    return ap.parse_args()


def load_bars(hcc: Path, hcc_reader: Path, end: pd.Timestamp):
    sys.path.insert(0, str(hcc_reader))
    from hcc_reader import read_hcc
    df = read_hcc(str(hcc), as_dataframe=True)
    df["dt"] = df["datetime"].dt.tz_localize(None)
    df = df.sort_values("dt").reset_index(drop=True)
    df = df[df["dt"] <= end].reset_index(drop=True)
    return df


def gross_usd(direction: int, entry: float, exit_price: float, lots: float) -> float:
    # Mirrors research/p0_exit_study/run_p0_event_study.py and EA cent rounding.
    return round(direction * (exit_price - entry) * lots * CONTRACT / exit_price + 1e-9, 2)


def bootstrap_mean_ci(values: np.ndarray, day_codes: np.ndarray, n_boot: int, seed: int):
    v = np.asarray(values, dtype=float)
    if len(v) == 0:
        return [None, None]
    uniq = np.unique(day_codes)
    rng = np.random.default_rng(seed)
    means = np.empty(n_boot, dtype=float)
    parts = [v[day_codes == u] for u in uniq]
    for b in range(n_boot):
        draw = rng.integers(0, len(parts), len(parts))
        totals = sum(parts[j].sum() for j in draw)
        counts = sum(len(parts[j]) for j in draw)
        means[b] = totals / counts if counts else np.nan
    return [round(float(np.nanpercentile(means, 2.5)), 4),
            round(float(np.nanpercentile(means, 97.5)), 4)]


def describe(v):
    v = np.asarray(v, dtype=float)
    v = v[np.isfinite(v)]
    if len(v) == 0:
        return {"n": 0}
    return {
        "n": int(len(v)),
        "mean": round(float(v.mean()), 4),
        "median": round(float(np.median(v)), 4),
        "std": round(float(v.std(ddof=1)), 4) if len(v) > 1 else 0.0,
        "min": round(float(v.min()), 4),
        "max": round(float(v.max()), 4),
    }


def split_name(ts: pd.Timestamp) -> str:
    if IS_START <= ts <= IS_END:
        return "IS"
    if OOS_START <= ts <= OOS_END:
        return "OOS"
    return "OUTSIDE"


def simulate_grace(row, j0: int, dt, op, hi, lo, cl, spread: float,
                   horizon_min: int, guard: bool, F: float):
    """Simulate B (guard=False) or C (guard=True) from the first full bar at/after t0.

    Conservative within-bar order: SL -> [C net-breakeven guard] -> TP.
    If a bar starts at/after t0 + horizon, exit at that bar open (TIME).
    """
    d = int(row["dir"])
    entry = float(row["entry"])
    sl = float(row["sl"])
    tp = float(row["tp"])
    lots = float(row["lots"])
    t0 = pd.Timestamp(row["out_time"])
    deadline = t0 + pd.Timedelta(minutes=horizon_min)
    eps = 1e-12
    n = len(dt)
    if j0 < 0 or j0 >= n:
        return {"exit_time": t0, "exit_px": float(row["exit"]), "reason": "NO_DATA", "resolved": False}
    # Exact price at which gross_usd + F = 0 (before cent rounding).
    K = lots * CONTRACT
    if F < 0:
        be_px = K * entry / (K + F) if d == 1 else K * entry / (K - F)
    else:
        be_px = None
    for j in range(j0, n):
        bt = pd.Timestamp(dt[j])
        if bt >= deadline:
            px = float(op[j]) if d == 1 else float(op[j]) + spread
            return {"exit_time": bt, "exit_px": px, "reason": "TIME", "resolved": True}
        # 1) hard SL (same conservative convention as P0: SL before TP)
        if d == 1:
            hit_sl = float(lo[j]) <= sl + eps
            hit_tp = float(hi[j]) >= tp - eps
        else:
            hit_sl = float(hi[j]) + spread >= sl - eps
            hit_tp = float(lo[j]) + spread <= tp + eps
        if hit_sl:
            return {"exit_time": bt, "exit_px": sl, "reason": "SL", "resolved": True}
        # 2) C cost-aware net-breakeven guard, conservatively before TP
        if guard and be_px is not None:
            if d == 1:
                if float(op[j]) <= be_px + eps:
                    return {"exit_time": bt, "exit_px": float(op[j]), "reason": "BREAKEVEN_GUARD", "resolved": True}
                if float(lo[j]) <= be_px + eps:
                    return {"exit_time": bt, "exit_px": be_px, "reason": "BREAKEVEN_GUARD", "resolved": True}
            else:
                ask_open = float(op[j]) + spread
                ask_high = float(hi[j]) + spread
                if ask_open >= be_px - eps:
                    return {"exit_time": bt, "exit_px": ask_open, "reason": "BREAKEVEN_GUARD", "resolved": True}
                if ask_high >= be_px - eps:
                    return {"exit_time": bt, "exit_px": be_px, "reason": "BREAKEVEN_GUARD", "resolved": True}
        # 3) hard TP
        if hit_tp:
            return {"exit_time": bt, "exit_px": tp, "reason": "TP", "resolved": True}
        # 4) data ended before deadline: mark-to-market at final available close
        if j == n - 1:
            px = float(cl[j]) if d == 1 else float(cl[j]) + spread
            return {"exit_time": bt, "exit_px": px, "reason": "MTM_END", "resolved": False}
    return {"exit_time": t0, "exit_px": float(row["exit"]), "reason": "NO_DATA", "resolved": False}


def agg_block(df: pd.DataFrame, args) -> dict:
    out = {}
    for sc in ("B", "C"):
        d = df[f"{sc}_delta_net_R"].to_numpy(float)
        du = df[f"{sc}_delta_net_usd"].to_numpy(float)
        affected = df[f"{sc}_affected"].astype(bool).to_numpy()
        d_aff = d[affected]
        du_aff = du[affected]
        ci = bootstrap_mean_ci(d, df["t0_date"].astype(str).to_numpy(), args.bootstrap, args.seed)
        # best single day contribution and total excluding it
        day_sum = df.groupby("t0_date")[f"{sc}_delta_net_usd"].sum()
        best_day = str(day_sum.idxmax()) if len(day_sum) else None
        best_day_usd = round(float(day_sum.max()), 2) if len(day_sum) else 0.0
        ex_best_usd = round(float(du.sum() - day_sum.max()), 2) if len(day_sum) else 0.0
        out[sc] = {
            "n_all": int(len(df)),
            "n_affected": int(affected.sum()),
            "affected_share_pct": round(float(affected.mean() * 100.0), 1) if len(df) else None,
            "total_delta_net_usd": round(float(du.sum()), 2),
            "mean_delta_net_R_per_baseline_trade": round(float(d.mean()), 4) if len(d) else None,
            "ci95_mean_delta_net_R_per_baseline_trade": ci,
            "mean_delta_net_R_affected": round(float(d_aff.mean()), 4) if len(d_aff) else None,
            "median_delta_net_R_affected": round(float(np.median(d_aff)), 4) if len(d_aff) else None,
            "total_delta_net_usd_affected": round(float(du_aff.sum()), 2) if len(du_aff) else 0.0,
            "delta_net_R_affected": describe(d_aff),
            "pct_affected_delta_positive": round(float((d_aff > 0).mean() * 100.0), 1) if len(d_aff) else None,
            "best_day": best_day,
            "best_day_delta_net_usd": best_day_usd,
            "delta_net_usd_excluding_best_day": ex_best_usd,
            "reason_counts_affected": df.loc[affected, f"{sc}_reason"].value_counts().to_dict(),
            "hold_extra_min_affected": describe(df.loc[affected, f"{sc}_hold_extra_min"].to_numpy(float)),
            "unresolved_affected": int(df.loc[affected, f"{sc}_resolved"].eq(False).sum()),
        }
    return out


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    args = parse_args()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    trades = pd.read_csv(Path(args.baseline_dir) / "trades_enriched.csv")
    trades["in_time"] = pd.to_datetime(trades["in_time"])
    trades["out_time"] = pd.to_datetime(trades["out_time"])
    trades["t0_date"] = trades["out_time"].dt.date.astype(str)
    trades["sample"] = trades["out_time"].map(split_name)

    bars = load_bars(Path(args.hcc), Path(args.hcc_reader), pd.Timestamp(args.end))
    dt = bars["dt"].to_numpy()
    op = bars["open"].to_numpy(np.float64)
    hi = bars["high"].to_numpy(np.float64)
    lo = bars["low"].to_numpy(np.float64)
    cl = bars["close"].to_numpy(np.float64)

    # Initialize all scenarios to A (baseline), then override ST_REVERSE B/C rows.
    for sc in ("B", "C"):
        trades[f"{sc}_cf_exit_time"] = trades["out_time"]
        trades[f"{sc}_cf_exit_px"] = trades["exit"]
        trades[f"{sc}_reason"] = trades["exit_type"]
        trades[f"{sc}_cf_net_usd"] = trades["actual_net_usd"]
        trades[f"{sc}_delta_net_usd"] = 0.0
        trades[f"{sc}_delta_net_R"] = 0.0
        trades[f"{sc}_affected"] = False
        trades[f"{sc}_resolved"] = True
        trades[f"{sc}_hold_extra_min"] = 0.0
        trades[f"{sc}_guard_t0"] = False

    eligible_B_total = 0
    for idx, row in trades.iterrows():
        if row["exit_type"] != "ST_REVERSE":
            continue
        mfe = float(row["MFE_R"])
        eligible = (mfe > 0.0) and (mfe <= args.mfe_cap)
        if not eligible:
            continue
        eligible_B_total += 1
        t0 = pd.Timestamp(row["out_time"])
        # First whole M1 bar at/after t0: for :30 exits, use the next bar.
        decision_bar = t0 if t0.second == 0 else (t0.floor("min") + pd.Timedelta(minutes=1))
        j0 = int(np.searchsorted(dt, np.datetime64(decision_bar), side="left"))
        if j0 >= len(dt):
            continue

        # B
        simB = simulate_grace(row, j0, dt, op, hi, lo, cl, args.spread,
                              args.horizon_min, guard=False, F=0.0)
        cf_gross_B = gross_usd(int(row["dir"]), float(row["entry"]), float(simB["exit_px"]), float(row["lots"]))
        cf_net_B = round(cf_gross_B + float(row["comm_in"]) + float(row["comm_out"]) + float(row["swap_usd"]), 2)
        trades.at[idx, "B_cf_exit_time"] = pd.Timestamp(simB["exit_time"])
        trades.at[idx, "B_cf_exit_px"] = float(simB["exit_px"])
        trades.at[idx, "B_reason"] = simB["reason"]
        trades.at[idx, "B_cf_net_usd"] = cf_net_B
        trades.at[idx, "B_delta_net_usd"] = round(cf_net_B - float(row["actual_net_usd"]), 2)
        trades.at[idx, "B_delta_net_R"] = (cf_net_B - float(row["actual_net_usd"])) / float(row["risk_usd"])
        trades.at[idx, "B_affected"] = True
        trades.at[idx, "B_resolved"] = bool(simB["resolved"])
        trades.at[idx, "B_hold_extra_min"] = (pd.Timestamp(simB["exit_time"]) - t0).total_seconds() / 60.0

        # C: t0 cost gate, then guard during grace.
        F = float(row["comm_in"]) + float(row["comm_out"]) + float(row["swap_usd"])
        net0 = gross_usd(int(row["dir"]), float(row["entry"]), float(row["exit"]), float(row["lots"])) + F
        if net0 <= 0:
            # Immediate exit at the same baseline price: identical to A.
            trades.at[idx, "C_reason"] = "GUARD_T0"
            trades.at[idx, "C_guard_t0"] = True
            continue
        simC = simulate_grace(row, j0, dt, op, hi, lo, cl, args.spread,
                              args.horizon_min, guard=True, F=F)
        cf_gross_C = gross_usd(int(row["dir"]), float(row["entry"]), float(simC["exit_px"]), float(row["lots"]))
        cf_net_C = round(cf_gross_C + F, 2)
        trades.at[idx, "C_cf_exit_time"] = pd.Timestamp(simC["exit_time"])
        trades.at[idx, "C_cf_exit_px"] = float(simC["exit_px"])
        trades.at[idx, "C_reason"] = simC["reason"]
        trades.at[idx, "C_cf_net_usd"] = cf_net_C
        trades.at[idx, "C_delta_net_usd"] = round(cf_net_C - float(row["actual_net_usd"]), 2)
        trades.at[idx, "C_delta_net_R"] = (cf_net_C - float(row["actual_net_usd"])) / float(row["risk_usd"])
        trades.at[idx, "C_affected"] = True
        trades.at[idx, "C_resolved"] = bool(simC["resolved"])
        trades.at[idx, "C_hold_extra_min"] = (pd.Timestamp(simC["exit_time"]) - t0).total_seconds() / 60.0

    trades.to_csv(out_dir / "trades_ab.csv", index=False, encoding="utf-8-sig")

    # Summaries: all / IS / OOS, plus decision gate.
    blocks = {
        "all": trades,
        "IS": trades[trades["sample"] == "IS"],
        "OOS": trades[trades["sample"] == "OOS"],
    }
    summary = {
        "config": {
            "horizon_min": args.horizon_min, "mfe_cap_R": args.mfe_cap,
            "spread_price": args.spread, "bootstrap": args.bootstrap, "seed": args.seed,
            "baseline": str(args.baseline_dir), "out": str(out_dir),
            "preregistration": "docs/P1_PREREGISTRATION.md",
        },
        "baseline": {
            "n_trades": int(len(trades)),
            "net_usd": round(float(trades["actual_net_usd"].sum()), 2),
            "gross_usd": round(float(trades["gross_usd"].sum()), 2),
            "commission_usd": round(float((trades["comm_in"] + trades["comm_out"]).sum()), 2),
            "swap_usd": round(float(trades["swap_usd"].sum()), 2),
            "final_balance_from_1000": round(1000.0 + float(trades["actual_net_usd"].sum()), 2),
            "exit_types": trades["exit_type"].value_counts().to_dict(),
            "eligible_B_ST_trades": int(eligible_B_total),
            "eligible_C_trades": int(trades["C_affected"].sum()),
            "sample_counts": trades["sample"].value_counts().to_dict(),
            "IS_net_usd": round(float(trades.loc[trades["sample"] == "IS", "actual_net_usd"].sum()), 2),
            "OOS_net_usd": round(float(trades.loc[trades["sample"] == "OOS", "actual_net_usd"].sum()), 2),
        },
        "results": {},
        "decision": {},
    }
    for block_name, df in blocks.items():
        summary["results"][block_name] = agg_block(df, args)
    for sc in ("B", "C"):
        o = summary["results"]["OOS"][sc]
        ci = o["ci95_mean_delta_net_R_per_baseline_trade"]
        checks = {
            "total_delta_net_usd_gt_0": bool(o["total_delta_net_usd"] > 0),
            "ci95_lower_gt_0": bool(ci[0] is not None and ci[0] > 0),
            "affected_oos_n_ge_30": bool(o["n_affected"] >= 30),
            "delta_excluding_best_day_gt_0": bool(o["delta_net_usd_excluding_best_day"] > 0),
        }
        summary["decision"][sc] = {"checks": checks, "pass_oos_gate": bool(all(checks.values()))}
    summary["pass_any"] = any(v["pass_oos_gate"] for v in summary["decision"].values())
    with open(out_dir / "ab_summary.json", "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)

    print("wrote", out_dir)
    print("baseline:", summary["baseline"])
    for block_name in ("all", "IS", "OOS"):
        print("==", block_name)
        for sc in ("B", "C"):
            o = summary["results"][block_name][sc]
            print(sc, "affected", o["n_affected"], "delta$", o["total_delta_net_usd"],
                  "mean_dR(all)", o["mean_delta_net_R_per_baseline_trade"],
                  "CI", o["ci95_mean_delta_net_R_per_baseline_trade"],
                  "mean_dR(aff)", o["mean_delta_net_R_affected"],
                  "reasons", o["reason_counts_affected"],
                  "best_day$", o["best_day_delta_net_usd"], "ex_best$", o["delta_net_usd_excluding_best_day"])
    print("decision:", json.dumps(summary["decision"], ensure_ascii=False))


if __name__ == "__main__":
    main()
