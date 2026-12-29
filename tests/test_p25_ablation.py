#!/usr/bin/env python3
"""Reference tests for the Phase 2.5 ablation runner/analyzer helpers.

These tests do not run MT5. They cover the frozen-run validity gate and the
risk-normalized day-cluster statistics used in the ablation report.

Run with:
    py -3.13 tests/test_p25_ablation.py
"""
from __future__ import annotations

import importlib.util
import math
import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


runner = load_module("p25_run_ablation", ROOT / "research/p2_5_ablation/run_ablation.py")
analyzer = load_module("p25_analyze_ablation", ROOT / "research/p2_5_ablation/analyze_ablation.py")


def good_headline(**overrides):
    h = {
        "total_trades": 100.0, "total_net_profit": -10.0, "profit_factor": 0.9,
        "leverage": "1:1000", "quality": "100%", "initial_deposit": 1000.0,
        "bars": 1000.0, "ticks": 5000.0, "ablation_input": "0",
    }
    h.update(overrides)
    return h


def synthetic_trades():
    rows = [
        # day, actual_net_usd, risk_usd, exit_type
        ("2021-05-03", 5.0, 10.0, "TP"),
        ("2021-05-03", -2.5, 10.0, "SL"),
        ("2021-05-04", 10.0, 10.0, "TP"),
        ("2021-05-04", -5.0, 10.0, "SL"),
    ]
    df = pd.DataFrame(rows, columns=["day", "actual_net_usd", "risk_usd", "exit_type"])
    df["actual_net_R"] = df["actual_net_usd"] / df["risk_usd"]
    df["gross_R"] = df["actual_net_R"]
    df["explicit_cost_R"] = 0.0
    df["spread_cost_R"] = 0.05
    df["lots"] = 0.10
    return df


class RunnerValidityTests(unittest.TestCase):
    def test_accepts_complete_report(self):
        ok, why = runner.headline_valid(good_headline(), "A")
        self.assertTrue(ok, why)

    def test_rejects_empty_2021_report(self):
        h = good_headline(quality="0%", leverage="1:0", initial_deposit=0.0,
                          total_trades=0.0, bars=0.0, ticks=0.0, ablation_input="")
        ok, why = runner.headline_valid(h, "A")
        self.assertFalse(ok)
        for token in ("quality", "leverage", "total_trades", "bars", "ticks", "ablation_input"):
            self.assertIn(token, why)

    def test_rejects_wrong_arm_or_deposit(self):
        ok, _ = runner.headline_valid(good_headline(ablation_input="5"), "A")
        self.assertFalse(ok)
        ok, _ = runner.headline_valid(good_headline(initial_deposit=500.0), "A")
        self.assertFalse(ok)
        ok, _ = runner.headline_valid(None, "A")
        self.assertFalse(ok)


class AnalyzerStatisticsTests(unittest.TestCase):
    def test_paired_arm_stats_known_values(self):
        st = analyzer.paired_arm_stats(synthetic_trades())
        self.assertEqual(st["n"], 4)
        self.assertEqual(st["days"], 2)
        self.assertAlmostEqual(st["mean_net_R"], 0.1875)
        # Sorted R values are -0.5, -0.25, 0.5, 1.0 -> median = (-0.25 + 0.5) / 2.
        self.assertAlmostEqual(st["median_net_R"], 0.125)
        self.assertAlmostEqual(st["total_net_usd"], 7.5)
        self.assertAlmostEqual(st["win_rate_pct"], 50.0)
        self.assertAlmostEqual(st["profit_factor"], 2.0)
        self.assertAlmostEqual(st["mean_risk_usd"], 10.0)
        self.assertEqual(st["exit_TP_n"], 2)
        self.assertEqual(st["exit_SL_n"], 2)
        self.assertEqual(st["exit_OTHER_n"], 0)
        self.assertAlmostEqual(st["exit_TP_pct"], 50.0)
        self.assertLessEqual(st["ci_low_R"], st["ci_high_R"])

    def test_day_cluster_bootstrap_is_deterministic(self):
        df = synthetic_trades()
        a = analyzer.paired_arm_stats(df)
        b = analyzer.paired_arm_stats(df)
        self.assertEqual(a, b)
        # Only two day clusters exist, so bootstrap means are the resampled
        # combinations of the two daily means (0.125 and 0.25).
        self.assertAlmostEqual(a["ci_low_R"], 0.125)
        self.assertAlmostEqual(a["ci_high_R"], 0.25)

    def test_bootstrap_diff_constant_arms(self):
        hi = synthetic_trades().assign(actual_net_R=1.0)
        lo = synthetic_trades().assign(actual_net_R=-1.0)
        diff, low, high = analyzer.bootstrap_diff(hi, lo)
        self.assertEqual(diff, 2.0)
        self.assertEqual(low, 2.0)
        self.assertEqual(high, 2.0)

    def test_clean_json_and_fmt_handle_nan(self):
        cleaned = analyzer.clean_json({"x": float("nan"), "y": [np.float64(1.5), np.int64(2)]})
        self.assertIsNone(cleaned["x"])
        self.assertEqual(cleaned["y"], [1.5, 2])
        self.assertEqual(analyzer.fmt(float("nan")), "—")
        self.assertEqual(analyzer.fmt(float("inf")), "—")
        self.assertTrue(math.isclose(cleaned["y"][0], 1.5))


if __name__ == "__main__":
    unittest.main(verbosity=2)
