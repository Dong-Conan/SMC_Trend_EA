#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Phase 2.5 SuperTrend ablation analyzer (read-only).

Parses the 36 annual Strategy Tester reports + EA logs produced by
research/p2_5_ablation/run_ablation.py, audits quality gates, joins per-trade risk
from [TRADE][OPEN] log lines, computes day-cluster bootstrap statistics, fixed
contrasts, and the frozen OOS candidate gate.

Design: docs/P2_5_ABLATION_PREREGISTRATION.md (commits 2744702, 1c2ccfc).
No EA/parameters/orders are changed here.

Usage:
  py -3.13 research/p2_5_ablation/analyze_ablation.py
"""
from __future__ import annotations

import io
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[2]
RUNS_ROOT = Path("D:/DeepSeek_works/tmp/mq5build/runs")
OUT = Path(__file__).resolve().parent / "out"
REPORT_NAME = "smc_ablation_report.htm"
POINT = 0.001
CONTRACT = 100000.0
BOOT = 2000
SEED = 20261229
YEARS = [2021, 2022, 2023, 2024, 2025, 2026]
ARMS = {
    "A": {"mode": 0, "name": "A_baseline"},
    "B": {"mode": 1, "name": "B_st_no_st_exit"},
    "C": {"mode": 2, "name": "C_ema_cross_only"},
    "D": {"mode": 3, "name": "D_ema_cross_st_filter"},
    "E": {"mode": 4, "name": "E_st_no_ema_no_st_exit"},
    "F": {"mode": 5, "name": "F_st_no_ema_st_exit"},
}
CONTRASTS = [("B", "A"), ("F", "E"), ("B", "C"), ("D", "C"), ("A", "F"), ("B", "E")]
OOS_YEARS = [2021, 2022]
REP_YEARS = [2023, 2024, 2025, 2026]
CHECK_ID = "A_check_2023"
P2A_SUMMARY = REPO / "research/p2a_attribution/out/attribution_summary.json"


def run_dir(arm: str, year: int) -> Path:
    return RUNS_ROOT / f"p25_{arm}_{year}"


def clean_num(s: str) -> str:
    return str(s).replace("\xa0", "").replace(" ", "").replace(",", "")


def parse_report(path: Path, logmeta: dict | None = None):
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

    summary = tables[0]
    rows = []
    for i in range(len(summary)):
        cells = [("" if pd.isna(v) else str(v)).strip() for v in summary.iloc[i].tolist()]
        rows.append(cells)
    meta: dict = {}

    def find_label(label_prefix: str):
        for cells in rows:
            if any(c.startswith(label_prefix) or c == label_prefix for c in cells):
                idx = next(i for i, c in enumerate(cells) if c.startswith(label_prefix) or c == label_prefix)
                rest = [c for c in cells[idx + 1:] if c and not c.endswith(":")]
                return cells, rest
        return None, []

    def first_num(rest, idx=0):
        vals = rest[idx:]
        for v in vals:
            m = re.search(r"-?\d+(?:\.\d+)?", clean_num(v))
            if m:
                return float(m.group(0))
        return None

    # simple meta rows
    for key, prefix in (("expert", "专家"), ("symbol", "交易品种"), ("period", "期间"),
                        ("currency", "货币"), ("leverage", "杠杆"), ("quality", "质量历史"),
                        ("initial_deposit", "初始入金"), ("total_net_profit", "总净盈利"),
                        ("profit_factor", "盈利因子"), ("total_trades", "交易总计")):
        cells, rest = find_label(prefix)
        if rest:
            if key in ("leverage", "quality"):
                meta[key] = clean_num(rest[0])
            else:
                meta[key] = rest[0]
    # bars / ticks row: 柱: | 369090 | 报价: | 1460588 ...
    for cells in rows:
        for i, c in enumerate(cells):
            if c.startswith("柱") and "bars" not in meta:
                for v in cells[i + 1:i + 4]:
                    if re.fullmatch(r"\d+", clean_num(v)):
                        meta["bars"] = float(clean_num(v)); break
            if c.startswith("报价") and "ticks" not in meta:
                for v in cells[i + 1:i + 3]:
                    if re.fullmatch(r"\d+", clean_num(v)):
                        meta["ticks"] = float(clean_num(v)); break
    # drawdown rows: 相对净值亏损: | 32.73% (339.17) ... ; 最大净值亏损: | 339.17 (32.73%)
    cells, rest = find_label("相对净值亏损")
    if rest:
        m = re.search(r"(\d+(?:\.\d+)?)%", clean_num(" ".join(rest)))
        if m:
            meta["max_drawdown_rel_pct"] = float(m.group(1))
    cells, rest = find_label("最大净值亏损")
    if rest and "max_drawdown_rel_pct" not in meta:
        m = re.search(r"(\d+(?:\.\d+)?)%", clean_num(" ".join(rest)))
        if m:
            meta["max_drawdown_rel_pct"] = float(m.group(1))
    cells, rest = find_label("最大结余亏损")
    if rest:
        m = re.search(r"(\d+(?:\.\d+)?)%", clean_num(" ".join(rest)))
        if m:
            meta["max_balance_drawdown_rel_pct"] = float(m.group(1))
    # settings
    for key, prefix in (("initial_deposit", "初始入金"), ("total_net_profit", "总净盈利"),
                        ("profit_factor", "盈利因子"), ("total_trades", "交易总计"),
                        ("bars", "柱"), ("ticks", "报价")):
        if key in meta:
            s = clean_num(meta[key])
            m = re.search(r"-?\d+(?:\.\d+)?", s)
            if m:
                # total_trades should stay integer-valued float
                meta[key] = float(m.group(0))
    # ablation input marker from the full report text
    all_joined = " | ".join(" | ".join(c for c in cells if c) for cells in rows)
    m = re.search(r"InpAblationMode=([^|\s]+)", all_joined)
    meta["ablation_input"] = m.group(1) if m else ""

    cols = ["time", "deal", "symbol", "type", "direction", "lots", "price", "order",
            "commission", "swap", "profit", "balance", "comment"]
    d = table.iloc[:, :13].copy()
    d.columns = cols
    d = d[d["direction"].isin(["in", "out"])].copy().reset_index(drop=True)
    for c in ("deal", "lots", "price", "commission", "swap", "profit", "balance"):
        d[c] = pd.to_numeric(d[c].astype(str).map(clean_num))
    dir_map = {"buy": 1, "sell": -1}
    ins = d[d["direction"] == "in"].reset_index(drop=True).copy()
    outs = d[d["direction"] == "out"].reset_index(drop=True).copy()
    if len(ins) != len(outs):
        raise RuntimeError(f"{path}: unequal in/out deal rows: {len(ins)} vs {len(outs)}")
    if ins.empty:
        raise RuntimeError(f"{path}: no deals")

    ins["type_l"] = ins["type"].str.lower()
    outs["type_l"] = outs["type"].str.lower()
    ins["net_usd"] = (ins["commission"] + ins["swap"]).round(2)  # profit is zero on entry
    outs["net_usd"] = (outs["profit"] + outs["commission"] + outs["swap"]).round(2)
    ins_dt = pd.to_datetime(ins["time"], format="mixed")
    out_dt = pd.to_datetime(outs["time"], format="mixed")
    ins_time = ins_dt.to_numpy()
    out_time = out_dt.to_numpy()

    matched = np.full(len(ins), -1, dtype=int)  # out row index for each in row
    used = np.zeros(len(outs), dtype=bool)
    ticket_to_row = {int(t): i for i, t in enumerate(ins["deal"].astype(int))}
    exp_events = (logmeta or {}).get("expectancies", [])
    exp_matched = 0
    exp_unmatched: list[int] = []

    def opposite(a: str, b: str) -> bool:
        return (a == "buy" and b == "sell") or (a == "sell" and b == "buy")

    # Primary pairing: EA [TRADE][EXPECTANCY] events carry the exact position id
    # and realized net. Hedging accounts can hold up to 3 positions, so report
    # rows are NOT strictly in/out alternating when an exit rule is disabled.
    for ev in exp_events:
        i = ticket_to_row.get(int(ev["id"]))
        if i is None or matched[i] >= 0:
            exp_unmatched.append(int(ev["id"]))
            continue
        # EXPECTANCY net includes the entry-side commission/swap too.
        cand_net = outs["net_usd"].to_numpy(float) + float(ins.loc[i, "commission"]) + float(ins.loc[i, "swap"])
        cand = np.where(
            (~used)
            & (outs["type_l"].to_numpy() == ("sell" if ins.loc[i, "type_l"] == "buy" else "buy"))
            & np.isclose(outs["lots"].to_numpy(float), float(ins.loc[i, "lots"]), rtol=0, atol=1e-8)
            & np.isclose(cand_net, float(ev["net"]), rtol=0, atol=0.021)
        )[0]
        if len(cand) == 0:
            exp_unmatched.append(int(ev["id"]))
            continue
        # Same timestamp batches can contain several positions with equal net;
        # a non-negative time distance picks the closest close event.
        ev_time = np.datetime64(ev["time"].to_datetime64() if hasattr(ev["time"], "to_datetime64") else ev["time"])
        dist = np.abs((out_time[cand] - ev_time).astype("timedelta64[ms]").astype(np.int64))
        j = int(cand[int(np.argmin(dist))])
        matched[i] = j
        used[j] = True
        exp_matched += 1

    # Remaining outs are tester-side closes not followed by an EXPECTANCY event
    # (typically positions still open when the test ends). Pair FIFO by
    # opposite direction + equal lots; their exit time/price is identical.
    fallback = 0
    for j in np.where(~used)[0]:
        cand = np.where(
            (matched < 0)
            & (ins["type_l"].to_numpy() == ("sell" if outs.loc[j, "type_l"] == "buy" else "buy"))
            & np.isclose(ins["lots"].to_numpy(float), float(outs.loc[j, "lots"]), rtol=0, atol=1e-8)
        )[0]
        if len(cand) == 0:
            raise RuntimeError(f"{path}: cannot pair out deal {int(outs.loc[j, 'deal'])}")
        i = int(cand[0])  # ins are chronological -> FIFO among bundled positions
        matched[i] = j
        used[j] = True
        fallback += 1
    if (matched < 0).any() or not used.all():
        raise RuntimeError(f"{path}: unpaired deals remain: ins={int((matched < 0).sum())}, outs={int((~used).sum())}")
    if logmeta is not None and (exp_unmatched or fallback > 3):
        # More than max positions (3) without an expectancy event suggests a
        # broken log join, not normal end-of-test liquidation.
        raise RuntimeError(f"{path}: weak expectancy join: unmatched={exp_unmatched[:5]}({len(exp_unmatched)}), fallback={fallback}")

    out_rows = outs.iloc[matched].reset_index(drop=True)
    if not ((ins["type_l"].map(dir_map) + out_rows["type_l"].map(dir_map)) == 0).all():
        raise RuntimeError(f"{path}: in/out types are not opposite")
    if not np.allclose(ins["lots"].to_numpy(float), out_rows["lots"].to_numpy(float)):
        raise RuntimeError(f"{path}: in/out lots differ")
    comment = out_rows["comment"].fillna("").astype(str)
    exit_type = np.where(comment.str.startswith("tp "), "TP",
                         np.where(comment.str.startswith("sl "), "SL", "OTHER"))
    tr = pd.DataFrame({
        "ticket": ins["deal"].astype(int),
        "out_ticket": out_rows["deal"].astype(int),
        "dir": ins["type_l"].map(dir_map).astype(int),
        "lots": ins["lots"].astype(float),
        "entry": ins["price"].astype(float),
        "exit": out_rows["price"].astype(float),
        "in_time": pd.to_datetime(ins["time"], format="mixed"),
        "out_time": pd.to_datetime(out_rows["time"], format="mixed"),
        "gross_usd": out_rows["profit"].astype(float),
        "comm_in": ins["commission"].astype(float),
        "comm_out": out_rows["commission"].astype(float),
        "swap_usd": out_rows["swap"].astype(float),
        "exit_type": exit_type,
        "out_comment": comment,
    })
    tr["actual_net_usd"] = (tr["gross_usd"] + tr["comm_in"] + tr["comm_out"] + tr["swap_usd"]).round(2)
    meta["_pairing"] = {"expectancy_matched": exp_matched, "fallback": fallback,
                        "expectancy_events": len(exp_events), "expectancy_unmatched": len(exp_unmatched)}
    return tr, meta


OPEN_RE = re.compile(
    r"(\d{4}\.\d{2}\.\d{2} \d{2}:\d{2}:\d{2}).*\[TRADE\]\[OPEN\] dir=(\w+) lots=([\d.]+) "
    r"risk=([\d.]+) sl=([\d.]+) tp=([\d.]+) slDist=([\d.]+) tpDist=([\d.]+) spread=(\d+) ticket=(\d+)"
)
INIT_VERSION_RE = re.compile(r"SMC Trend EA v([\d.]+)")
ACCT_RE = re.compile(r"Account=(\d+) leverage=1:(\d+) balance=([\d.]+) equity=([\d.]+) currency=(\w+)")
EXP_RE = re.compile(
    r"(\d{4}\.\d{2}\.\d{2} \d{2}:\d{2}:\d{2}).*\[TRADE\]\[EXPECTANCY\] realized id=(\d+) "
    r"net=(-?[\d.]+) risk=([\d.]+) R=(-?[\d.]+)"
)


def parse_log(path: Path):
    raw = Path(path).read_bytes()
    if len(raw) >= 2 and raw[0] == 0xFF and raw[1] == 0xFE:
        text = raw.decode("utf-16-le", errors="ignore")
    elif raw[:4] in (b"\xff\xfe\x00\x00", b"\xff\xfe\x00\x00"):
        text = raw.decode("utf-16-le", errors="ignore")
    else:
        try:
            text = raw.decode("utf-16-le", errors="strict")
            if "[INFO]" not in text:
                raise UnicodeError
        except UnicodeError:
            text = raw.decode("utf-8", errors="replace")
    # The last EA INIT line starts the last run; the Account INIT line follows it.
    # Do not start at the Account line (that would hide the EA version just above it).
    pos = text.rfind("[INFO][INIT] SMC Trend EA")
    if pos < 0:
        pos = text.rfind("[INFO][INIT]")
    if pos < 0:
        raise RuntimeError(f"{path}: no [INFO][INIT]")
    # include the beginning of the line containing last INIT
    line_start = text.rfind("\n", 0, pos) + 1
    seg = text[line_start:]
    opens: dict[int, dict] = {}
    open_lines = 0
    init_line = None
    acct = None
    expectancies: list[dict] = []
    exp_lines = 0
    for line in seg.splitlines():
        if "[INFO][INIT]" in line and "SMC Trend EA" in line and init_line is None:
            m = INIT_VERSION_RE.search(line)
            if m:
                init_line = {"version": m.group(1), "line": line[:300]}
        if "[INFO][INIT]" in line and "Account=" in line and acct is None:
            m = ACCT_RE.search(line)
            if m:
                acct = {"account": m.group(1), "leverage": int(m.group(2)),
                        "balance": float(m.group(3)), "equity": float(m.group(4)), "currency": m.group(5)}
        if "[TRADE][OPEN]" in line:
            open_lines += 1
            m = OPEN_RE.search(line)
            if m:
                ticket = int(m.group(10))
                opens[ticket] = {
                    "open_time": m.group(1), "dir": m.group(2), "lots": float(m.group(3)),
                    "risk": float(m.group(4)), "sl": float(m.group(5)), "tp": float(m.group(6)),
                    "sl_dist": float(m.group(7)), "tp_dist": float(m.group(8)),
                    "spread_pts": int(m.group(9)),
                }
        if "[TRADE][EXPECTANCY] realized id=" in line:
            exp_lines += 1
            m = EXP_RE.search(line)
            if m:
                expectancies.append({
                    "time": pd.Timestamp(m.group(1)),
                    "id": int(m.group(2)),
                    "net": float(m.group(3)),
                    "risk": float(m.group(4)),
                    "R": float(m.group(5)),
                })
    return opens, {"log_open_lines": open_lines, "init": init_line, "account": acct,
                   "expectancies": expectancies, "log_expectancy_lines": exp_lines,
                   "log_file": Path(path).name, "log_bytes": len(raw)}


def load_run(arm: str, year: int):
    rd = run_dir(arm, year)
    rp = rd / REPORT_NAME
    logs = sorted(rd.glob("*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
    errors: list[str] = []
    if not rp.exists():
        raise RuntimeError(f"missing report: {rp}")
    if not logs:
        raise RuntimeError(f"missing log in {rd}")
    opens, logmeta = parse_log(logs[0])
    tr, meta = parse_report(rp, logmeta)
    checks: dict = {}

    def chk(name, ok, detail=""):
        checks[name] = {"ok": bool(ok), "detail": detail}
        if not ok:
            errors.append(f"{name}: {detail}")

    chk("leverage_report", meta.get("leverage") == "1:1000", f"report={meta.get('leverage')}")
    chk("leverage_log", bool(logmeta["account"] and logmeta["account"]["leverage"] == 1000),
        f"log={logmeta['account']}")
    chk("initial_deposit", abs(float(meta.get("initial_deposit", 0)) - 1000.0) <= 0.001, f"report={meta.get('initial_deposit')}")
    chk("quality_100", meta.get("quality") == "100%", f"report={meta.get('quality')}")
    chk("symbol_USDJPY", meta.get("symbol") == "USDJPY", f"report={meta.get('symbol')}")
    chk("period_M1", str(meta.get("period", "")).startswith("M1"), f"report={meta.get('period')}")
    chk("expert", str(meta.get("expert", "")).startswith("SMC_Trend_EA"), f"report={meta.get('expert')}")
    chk("ablation_input", str(meta.get("ablation_input", "")) == str(ARMS[arm]["mode"]), f"report={meta.get('ablation_input')} expected={ARMS[arm]['mode']}")
    chk("ea_version", bool(logmeta["init"] and str(logmeta["init"]["version"]).startswith("1.12")), f"log={logmeta['init']}")
    report_trades = int(round(float(meta.get("total_trades", -1))))
    chk("report_trades_positive", report_trades > 0, f"report={report_trades}")
    chk("report_vs_parsed_trades", report_trades == len(tr), f"report={report_trades}, parsed={len(tr)}")
    chk("report_vs_log_open_lines", report_trades == logmeta["log_open_lines"], f"report={report_trades}, log_lines={logmeta['log_open_lines']}")
    chk("log_open_lines_parsed", logmeta["log_open_lines"] == len(opens), f"log_lines={logmeta['log_open_lines']}, parsed={len(opens)}")
    chk("expectancy_lines_parsed", logmeta["log_expectancy_lines"] == len(logmeta["expectancies"]),
        f"lines={logmeta['log_expectancy_lines']}, parsed={len(logmeta['expectancies'])}")
    chk("pairing_quality", meta.get("_pairing", {}).get("expectancy_unmatched", 99) == 0
        and meta.get("_pairing", {}).get("fallback", 99) <= 3, f"pairing={meta.get('_pairing')}")
    missing = sorted(set(int(t) for t in tr["ticket"]) - set(opens))
    extra = sorted(set(opens) - set(int(t) for t in tr["ticket"]))
    chk("tickets_match", not missing and not extra, f"missing={missing[:5]}({len(missing)}), extra={extra[:5]}({len(extra)})")
    if not missing and not extra:
        tr["risk_usd"] = tr["ticket"].map(lambda t: opens[int(t)]["risk"]).astype(float)
        tr["sl"] = tr["ticket"].map(lambda t: opens[int(t)]["sl"]).astype(float)
        tr["tp"] = tr["ticket"].map(lambda t: opens[int(t)]["tp"]).astype(float)
        tr["sl_dist"] = tr["ticket"].map(lambda t: opens[int(t)]["sl_dist"]).astype(float)
        tr["tp_dist"] = tr["ticket"].map(lambda t: opens[int(t)]["tp_dist"]).astype(float)
        tr["spread_pts"] = tr["ticket"].map(lambda t: opens[int(t)]["spread_pts"]).astype(int)
        log_dir = tr["ticket"].map(lambda t: opens[int(t)]["dir"]).str.upper()
        exp_dir = np.where(tr["dir"] == 1, "BUY", "SELL")
        chk("directions_match", bool((log_dir.to_numpy() == exp_dir).all()), "mismatch count=%d" % int((log_dir.to_numpy() != exp_dir).sum()))
        chk("lots_match", bool(np.allclose(tr["lots"].to_numpy(float), tr["ticket"].map(lambda t: opens[int(t)]["lots"]).to_numpy(float), rtol=0, atol=1e-8)), "log lots vs report lots")
        log_time = tr["ticket"].map(lambda t: opens[int(t)]["open_time"])
        rep_time = tr["in_time"].dt.strftime("%Y.%m.%d %H:%M:%S")
        n_tdiff = int((log_time.to_numpy() != rep_time.to_numpy()).sum())
        chk("open_times_match", n_tdiff == 0, f"mismatch count={n_tdiff}")
        chk("risk_positive", bool((tr["risk_usd"] > 0).all()), f"min risk={tr['risk_usd'].min() if len(tr) else None}")
        exp_by_id = {int(e["id"]): e for e in logmeta["expectancies"]}
        exp_diffs = []
        for _, rr in tr.iterrows():
            ee = exp_by_id.get(int(rr["ticket"]))
            if ee is not None:
                exp_diffs.append(abs(float(ee["R"]) - float(rr["actual_net_usd"]) / float(rr["risk_usd"])))
        if exp_diffs:
            chk("expectancy_R_matches", max(exp_diffs) <= 0.05,
                f"matched={len(exp_diffs)}, max_abs_diff={max(exp_diffs):.4f}R")
    if "risk_usd" in tr.columns:
        tr["actual_net_R"] = tr["actual_net_usd"] / tr["risk_usd"]
        tr["gross_R"] = tr["gross_usd"] / tr["risk_usd"]
        tr["explicit_cost_usd"] = -(tr["comm_in"] + tr["comm_out"] + tr["swap_usd"])
        tr["explicit_cost_R"] = tr["explicit_cost_usd"] / tr["risk_usd"]
        tr["spread_cost_usd"] = tr["spread_pts"].astype(float) * POINT * CONTRACT * tr["lots"] / tr["entry"]
        tr["spread_cost_R"] = tr["spread_cost_usd"] / tr["risk_usd"]
        tr["hold_minutes"] = (tr["out_time"] - tr["in_time"]).dt.total_seconds() / 60.0
        tr["day"] = tr["out_time"].dt.strftime("%Y-%m-%d")
        net_sum = float(tr["actual_net_usd"].sum())
        rep_net = float(meta.get("total_net_profit", 0.0))
        chk("net_sum_matches_report", abs(net_sum - rep_net) <= 0.05, f"sum={net_sum:.2f}, report={rep_net:.2f}, delta={net_sum - rep_net:.4f}")
    tr["arm"] = arm
    tr["year"] = year
    # add meta fields for convenience
    tr["report_max_dd_pct"] = meta.get("max_drawdown_rel_pct", np.nan)
    return tr, meta, logmeta, checks, errors


def paired_arm_stats(df: pd.DataFrame, meta: dict | None = None) -> dict:
    n = int(len(df))
    if n == 0:
        return {"n": 0}
    vals = df["actual_net_R"].to_numpy(float)
    days = df.groupby("day")["actual_net_R"].agg(["sum", "count"]).reset_index()
    rng = np.random.default_rng(SEED)
    m = len(days)
    idx = rng.integers(0, m, size=(BOOT, m))
    sums = days["sum"].to_numpy(float)[idx].sum(axis=1)
    counts = days["count"].to_numpy(float)[idx].sum(axis=1)
    boot_means = sums / counts
    ci_low, ci_high = np.percentile(boot_means, [2.5, 97.5])
    net = df["actual_net_usd"].to_numpy(float)
    wins = net > 0
    gp = float(net[wins].sum())
    gl = float(-net[~wins].sum())
    res = {
        "n": n,
        "days": int(df["day"].nunique()),
        "mean_net_R": float(np.mean(vals)),
        "median_net_R": float(np.median(vals)),
        "ci_low_R": float(ci_low),
        "ci_high_R": float(ci_high),
        "total_net_usd": float(net.sum()),
        "win_rate_pct": float(wins.mean() * 100.0),
        "profit_factor": (gp / gl) if gl > 0 else None,
        "gross_profit_usd": gp,
        "gross_loss_usd": gl,
        "mean_gross_R": float(df["gross_R"].mean()),
        "mean_explicit_cost_R": float(df["explicit_cost_R"].mean()),
        "mean_spread_cost_R": float(df["spread_cost_R"].mean()),
        "mean_risk_usd": float(df["risk_usd"].mean()),
        "mean_lots": float(df["lots"].mean()),
        "exit_TP_pct": float((df["exit_type"] == "TP").mean() * 100.0),
        "exit_SL_pct": float((df["exit_type"] == "SL").mean() * 100.0),
        "exit_OTHER_pct": float((df["exit_type"] == "OTHER").mean() * 100.0),
        "exit_TP_n": int((df["exit_type"] == "TP").sum()),
        "exit_SL_n": int((df["exit_type"] == "SL").sum()),
        "exit_OTHER_n": int((df["exit_type"] == "OTHER").sum()),
    }
    if meta is not None:
        res.update({
            "report_trades": int(round(float(meta.get("total_trades", 0)))),
            "report_total_net_profit": float(meta.get("total_net_profit", 0.0)),
            "report_profit_factor": float(meta.get("profit_factor", 0.0)),
            "report_bars": float(meta.get("bars", 0.0)),
            "report_ticks": float(meta.get("ticks", 0.0)),
            "report_max_drawdown_rel_pct": meta.get("max_drawdown_rel_pct", np.nan),
            "report_leverage": meta.get("leverage", ""),
            "report_quality": meta.get("quality", ""),
        })
    return res


def bootstrap_diff(df_hi: pd.DataFrame, df_lo: pd.DataFrame) -> tuple[float, float, float]:
    def day_means(df):
        days = df.groupby("day")["actual_net_R"].agg(["sum", "count"]).reset_index()
        rng = np.random.default_rng(SEED)
        m = len(days)
        idx = rng.integers(0, m, size=(BOOT, m))
        sums = days["sum"].to_numpy(float)[idx].sum(axis=1)
        counts = days["count"].to_numpy(float)[idx].sum(axis=1)
        return sums / counts
    hb = day_means(df_hi)
    lb = day_means(df_lo)
    diff = hb - lb
    return (float(np.mean(df_hi["actual_net_R"]) - np.mean(df_lo["actual_net_R"])),
            float(np.percentile(diff, 2.5)), float(np.percentile(diff, 97.5)))


def clean_json(obj):
    if isinstance(obj, dict):
        return {str(k): clean_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [clean_json(v) for v in obj]
    if isinstance(obj, (np.floating, float)):
        f = float(obj)
        if math.isnan(f) or math.isinf(f):
            return None
        return round(f, 6)
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (pd.Timestamp,)):
        return obj.isoformat()
    return obj


def fmt(x, nd=3):
    if x is None:
        return "—"
    if isinstance(x, (int, np.integer)):
        return f"{int(x)}"
    if isinstance(x, float) and (math.isnan(x) or math.isinf(x)):
        return "—"
    return f"{x:.{nd}f}"


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    all_errors: dict[str, list[str]] = {}
    trades_by_arm_year: dict[tuple[str, int], pd.DataFrame] = {}
    metas: dict[tuple[str, int], dict] = {}
    logmetas: dict[tuple[str, int], dict] = {}
    checks_by_run: dict[str, dict] = {}

    for arm in ARMS:
        for y in YEARS:
            run_id = f"{arm}_{y}"
            try:
                tr, meta, logmeta, checks, errors = load_run(arm, y)
                trades_by_arm_year[(arm, y)] = tr
                metas[(arm, y)] = meta
                logmetas[(arm, y)] = logmeta
                checks_by_run[run_id] = {"checks": checks, "errors": errors}
                if errors:
                    all_errors[run_id] = errors
            except Exception as ex:  # noqa: BLE001
                all_errors[run_id] = [repr(ex)]
                checks_by_run[run_id] = {"checks": {}, "errors": [repr(ex)]}

    # A_check consistency
    check_info: dict = {}
    try:
        # load from CHECK_ID directory with arm A semantics but separate path
        rd = RUNS_ROOT / f"p25_{CHECK_ID}"
        rp = rd / REPORT_NAME
        logs = sorted(rd.glob("*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
        copens, clogmeta = parse_log(logs[0])
        ctr, cmeta = parse_report(rp, clogmeta)
        p2a = json.loads(P2A_SUMMARY.read_text(encoding="utf-8"))["runs"]["2023"]
        check_info = {
            "report": str(rp), "report_trades": int(round(float(cmeta.get("total_trades", -1)))),
            "report_total_net_profit": float(cmeta.get("total_net_profit", 0.0)),
            "report_profit_factor": float(cmeta.get("profit_factor", 0.0)),
            "report_bars": float(cmeta.get("bars", 0.0)), "report_ticks": float(cmeta.get("ticks", 0.0)),
            "report_leverage": cmeta.get("leverage"), "report_quality": cmeta.get("quality"),
            "report_ablation_input": cmeta.get("ablation_input"),
            "p2a_trades": int(p2a["total_trades"]), "p2a_total_net_profit": float(p2a["total_net_profit"]),
            "p2a_profit_factor": float(p2a["profit_factor"]),
            "parsed_trades": len(ctr), "log_open_lines": clogmeta["log_open_lines"],
            "sum_net_usd": float(ctr["actual_net_usd"].sum()),
        }
        check_info["pass"] = bool(
            check_info["report_trades"] == check_info["p2a_trades"]
            and abs(check_info["report_total_net_profit"] - check_info["p2a_total_net_profit"]) <= 0.01
            and abs(check_info["report_profit_factor"] - check_info["p2a_profit_factor"]) <= 0.01
            and check_info["report_leverage"] == "1:1000"
            and check_info["parsed_trades"] == check_info["p2a_trades"]
            and check_info["log_open_lines"] == check_info["p2a_trades"]
            and abs(check_info["sum_net_usd"] - check_info["p2a_total_net_profit"]) <= 0.05
        )
    except Exception as ex:  # noqa: BLE001
        check_info = {"pass": False, "error": repr(ex)}

    audit = {
        "a_check_2023": check_info,
        "runs": checks_by_run,
        "errors_by_run": all_errors,
        "all_main_runs_present": len(trades_by_arm_year) == len(ARMS) * len(YEARS),
        "main_runs_with_errors": sorted(all_errors.keys()),
    }
    (OUT / "quality_audit.json").write_text(json.dumps(clean_json(audit), ensure_ascii=False, indent=2), encoding="utf-8")

    if not all_errors and len(trades_by_arm_year) == len(ARMS) * len(YEARS):
        pass
    else:
        # still try to write partial summaries for diagnostics if some runs loaded
        print("Quality gate failures detected; writing audit and aborting statistics.", flush=True)
        print(json.dumps(clean_json({"a_check_2023": check_info, "errors": all_errors}), ensure_ascii=False, indent=2), flush=True)
        return 2
    if not check_info.get("pass", False):
        print("A_check_2023 consistency gate failed; aborting main statistics.", flush=True)
        print(json.dumps(clean_json(check_info), ensure_ascii=False, indent=2), flush=True)
        return 3

    # Combine trade-level data
    all_tr = pd.concat([trades_by_arm_year[(arm, y)] for arm in ARMS for y in YEARS], ignore_index=True)
    keep_cols = ["arm", "year", "ticket", "out_ticket", "dir", "lots", "entry", "exit", "in_time", "out_time",
                 "gross_usd", "comm_in", "comm_out", "swap_usd", "exit_type", "out_comment", "risk_usd",
                 "sl", "tp", "sl_dist", "tp_dist", "spread_pts", "actual_net_usd", "actual_net_R", "gross_R",
                 "explicit_cost_usd", "explicit_cost_R", "spread_cost_usd", "spread_cost_R", "hold_minutes", "day",
                 "report_max_dd_pct"]
    all_tr = all_tr[keep_cols]
    all_tr.to_csv(OUT / "trades_ablation.csv", index=False, encoding="utf-8-sig")

    # Annual summary
    annual_rows = []
    for arm in ARMS:
        for y in YEARS:
            df = trades_by_arm_year[(arm, y)]
            st = paired_arm_stats(df, metas[(arm, y)])
            st.update({"arm": arm, "arm_name": ARMS[arm]["name"], "year": y, "period": f"{y}"})
            annual_rows.append(st)
    annual_df = pd.DataFrame(annual_rows)
    # reorder columns
    front = ["arm", "arm_name", "year", "n", "days", "mean_net_R", "median_net_R", "ci_low_R", "ci_high_R",
             "total_net_usd", "win_rate_pct", "profit_factor", "gross_profit_usd", "gross_loss_usd",
             "mean_gross_R", "mean_explicit_cost_R", "mean_spread_cost_R", "mean_risk_usd", "mean_lots",
             "exit_TP_n", "exit_SL_n", "exit_OTHER_n", "exit_TP_pct", "exit_SL_pct", "exit_OTHER_pct",
             "report_trades", "report_total_net_profit", "report_profit_factor", "report_bars", "report_ticks",
             "report_max_drawdown_rel_pct", "report_leverage", "report_quality"]
    annual_df = annual_df[front]
    annual_df.to_csv(OUT / "annual_summary.csv", index=False, encoding="utf-8-sig")

    # Period summaries: annual, OOS, replication, all
    summary_rows = []
    period_defs = [("OOS_2021_2022", OOS_YEARS), ("REP_2023_2026", REP_YEARS), ("ALL_2021_2026", YEARS)]
    pooled_dfs: dict[tuple[str, str], pd.DataFrame] = {}
    for arm in ARMS:
        for pname, yrs in period_defs:
            df = pd.concat([trades_by_arm_year[(arm, y)] for y in yrs], ignore_index=True)
            pooled_dfs[(arm, pname)] = df
            st = paired_arm_stats(df)
            annuals = annual_df[annual_df["arm"] == arm].set_index("year")
            # annual figures in the same row for convenience
            for y in YEARS:
                st[f"mean_R_{y}"] = float(annuals.loc[y, "mean_net_R"]) if y in annuals.index else None
                st[f"n_{y}"] = int(annuals.loc[y, "n"]) if y in annuals.index else None
            st.update({"arm": arm, "arm_name": ARMS[arm]["name"], "period": pname})
            summary_rows.append(st)
        # single-year rows too (copy from annual)
        for y in YEARS:
            row = annual_df[(annual_df["arm"] == arm) & (annual_df["year"] == y)].iloc[0].to_dict()
            row["period"] = str(y)
            summary_rows.append(row)
    summary_df = pd.DataFrame(summary_rows)
    # ensure consistent column order
    first_cols = ["arm", "arm_name", "period", "n", "days", "mean_net_R", "median_net_R", "ci_low_R", "ci_high_R",
                  "total_net_usd", "win_rate_pct", "profit_factor", "gross_profit_usd", "gross_loss_usd",
                  "mean_gross_R", "mean_explicit_cost_R", "mean_spread_cost_R", "mean_risk_usd", "mean_lots",
                  "exit_TP_n", "exit_SL_n", "exit_OTHER_n", "exit_TP_pct", "exit_SL_pct", "exit_OTHER_pct",
                  "report_max_drawdown_rel_pct"]
    for c in first_cols:
        if c not in summary_df.columns:
            summary_df[c] = np.nan
    extra_cols = [c for c in summary_df.columns if c not in first_cols]
    summary_df = summary_df[first_cols + extra_cols]
    summary_df.to_csv(OUT / "summary.csv", index=False, encoding="utf-8-sig")

    # Candidate gate (frozen definitions)
    gates: dict[str, dict] = {}
    for arm in ARMS:
        oos = summary_df[(summary_df["arm"] == arm) & (summary_df["period"] == "OOS_2021_2022")].iloc[0]
        rep = summary_df[(summary_df["arm"] == arm) & (summary_df["period"] == "REP_2023_2026")].iloc[0]
        a21 = annual_df[(annual_df["arm"] == arm) & (annual_df["year"] == 2021)].iloc[0]
        a22 = annual_df[(annual_df["arm"] == arm) & (annual_df["year"] == 2022)].iloc[0]
        a23 = annual_df[(annual_df["arm"] == arm) & (annual_df["year"] == 2023)].iloc[0]
        a24 = annual_df[(annual_df["arm"] == arm) & (annual_df["year"] == 2024)].iloc[0]
        a25 = annual_df[(annual_df["arm"] == arm) & (annual_df["year"] == 2025)].iloc[0]
        a26 = annual_df[(annual_df["arm"] == arm) & (annual_df["year"] == 2026)].iloc[0]
        underpowered = bool(oos["n"] < 100 or oos["days"] < 60)
        c1 = (oos["n"] >= 100) and (oos["days"] >= 60)
        c2 = (oos["mean_net_R"] > 0) and (oos["ci_low_R"] > 0)
        c3 = (a21["mean_net_R"] > 0) and (a22["mean_net_R"] > 0)
        c4 = (oos["total_net_usd"] > 0) and (float(a21["report_max_drawdown_rel_pct"]) < 25.0) and (float(a22["report_max_drawdown_rel_pct"]) < 25.0)
        c5 = (rep["mean_net_R"] > 0) and (rep["total_net_usd"] > 0)
        gates[arm] = {
            "underpowered": underpowered,
            "c1_n_days": bool(c1), "c2_oos_mean_ci": bool(c2), "c3_both_oos_years_positive": bool(c3),
            "c4_oos_total_and_drawdown": bool(c4), "c5_replication_positive": bool(c5),
            "OOS_positive_candidate": bool(c1 and c2 and c3 and c4 and c5),
            "oos_n": int(oos["n"]), "oos_days": int(oos["days"]), "oos_mean_net_R": float(oos["mean_net_R"]),
            "oos_ci_low_R": float(oos["ci_low_R"]), "oos_ci_high_R": float(oos["ci_high_R"]),
            "oos_total_net_usd": float(oos["total_net_usd"]),
            "rep_mean_net_R": float(rep["mean_net_R"]), "rep_total_net_usd": float(rep["total_net_usd"]),
            "year_mean_R": {str(y): float(annual_df[(annual_df["arm"] == arm) & (annual_df["year"] == y)].iloc[0]["mean_net_R"]) for y in YEARS},
            "year_n": {str(y): int(annual_df[(annual_df["arm"] == arm) & (annual_df["year"] == y)].iloc[0]["n"]) for y in YEARS},
            "year_total_net_usd": {str(y): float(annual_df[(annual_df["arm"] == arm) & (annual_df["year"] == y)].iloc[0]["total_net_usd"]) for y in YEARS},
        }

    # Contrasts for OOS and replication
    contrast_rows = []
    for pname in ("OOS_2021_2022", "REP_2023_2026"):
        for hi, lo in CONTRASTS:
            dh = pooled_dfs[(hi, pname)]
            dl = pooled_dfs[(lo, pname)]
            diff, cil, cih = bootstrap_diff(dh, dl)
            contrast_rows.append({
                "period": pname, "hi": hi, "lo": lo, "contrast": f"{hi}-{lo}",
                "n_hi": len(dh), "n_lo": len(dl),
                "mean_net_R_hi": float(dh["actual_net_R"].mean()),
                "mean_net_R_lo": float(dl["actual_net_R"].mean()),
                "delta_mean_net_R": diff, "ci_low_R": cil, "ci_high_R": cih,
                "ci_excludes_zero_positive": bool(cil > 0),
                "ci_excludes_zero_negative": bool(cih < 0),
            })
    contrast_df = pd.DataFrame(contrast_rows)
    contrast_df.to_csv(OUT / "contrasts.csv", index=False, encoding="utf-8-sig")

    analysis = {
        "study": "Phase 2.5 SuperTrend ablation",
        "preregistration": "docs/P2_5_ABLATION_PREREGISTRATION.md",
        "bootstrap": BOOT, "seed": SEED,
        "a_check_2023": check_info,
        "arms": ARMS,
        "candidate_gates": gates,
        "contrasts": contrast_rows,
        "summary_rows": len(summary_df), "annual_rows": len(annual_df),
        "total_trades_all": int(len(all_tr)),
    }
    (OUT / "analysis_summary.json").write_text(json.dumps(clean_json(analysis), ensure_ascii=False, indent=2), encoding="utf-8")

    # Markdown helper tables
    lines = []
    lines.append("### OOS 2021+2022 & replication summary\n")
    lines.append("| Arm | Period | n | days | mean net_R | 95% CI | total net USD | PF | win% | gross_R | explicit_R | spread_R | max DD% |")
    lines.append("|---|---|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|")
    for arm in ARMS:
        for pname in ("OOS_2021_2022", "REP_2023_2026", "ALL_2021_2026"):
            r = summary_df[(summary_df["arm"] == arm) & (summary_df["period"] == pname)].iloc[0]
            ci = f"[{r['ci_low_R']:.3f}, {r['ci_high_R']:.3f}]"
            lines.append(f"| {arm} | {pname} | {int(r['n'])} | {int(r['days'])} | {r['mean_net_R']:.4f} | {ci} | {r['total_net_usd']:.2f} | {fmt(r['profit_factor'],2)} | {r['win_rate_pct']:.1f} | {r['mean_gross_R']:.4f} | {r['mean_explicit_cost_R']:.4f} | {r['mean_spread_cost_R']:.4f} | {fmt(r['report_max_drawdown_rel_pct'],2)} |")
    lines.append("\n### Annual summary\n")
    lines.append("| Arm | Year | n | mean net_R | total net USD | PF | win% | max DD% | TP/SL/OTHER n |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---|")
    for arm in ARMS:
        for y in YEARS:
            r = annual_df[(annual_df["arm"] == arm) & (annual_df["year"] == y)].iloc[0]
            lines.append(f"| {arm} | {y} | {int(r['n'])} | {r['mean_net_R']:.4f} | {r['total_net_usd']:.2f} | {fmt(r['profit_factor'],2)} | {r['win_rate_pct']:.1f} | {fmt(r['report_max_drawdown_rel_pct'],2)} | {int(r['exit_TP_n'])}/{int(r['exit_SL_n'])}/{int(r['exit_OTHER_n'])} |")
    lines.append("\n### Contrasts (Δ mean net_R, day-cluster bootstrap)\n")
    lines.append("| Period | Contrast | Δ mean net_R | 95% CI | n_hi / n_lo |")
    lines.append("|---|---|---:|---|---|")
    for r in contrast_rows:
        lines.append(f"| {r['period']} | {r['contrast']} | {r['delta_mean_net_R']:.4f} | [{r['ci_low_R']:.4f}, {r['ci_high_R']:.4f}] | {r['n_hi']} / {r['n_lo']} |")
    lines.append("\n### Candidate gates\n")
    for arm, g in gates.items():
        lines.append(f"- **{arm}**: OOS_positive_candidate={g['OOS_positive_candidate']}, underpowered={g['underpowered']}, c1={g['c1_n_days']}, c2={g['c2_oos_mean_ci']}, c3={g['c3_both_oos_years_positive']}, c4={g['c4_oos_total_and_drawdown']}, c5={g['c5_replication_positive']}")
    (OUT / "tables.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print("ANALYSIS COMPLETE")
    print("A_check:", check_info.get("pass"))
    print("candidate gates:")
    for arm, g in gates.items():
        print(arm, "OOS_candidate=", g["OOS_positive_candidate"], "underpowered=", g["underpowered"],
              "OOS mean_R=%.4f CI=[%.4f,%.4f] n=%d" % (g["oos_mean_net_R"], g["oos_ci_low_R"], g["oos_ci_high_R"], g["oos_n"]),
              "REP mean_R=%.4f" % g["rep_mean_net_R"])
    print("outputs written to", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
