import itertools
import unittest
from math import sqrt
from pathlib import Path
from statistics import stdev

import pandas as pd

import tools as t
from agent import MockClient, dispatch, run
from compare import replay


class Checks(unittest.TestCase):
    def test_replay_independent(self):
        report = replay(Path("sample"))
        frame = pd.read_csv("sample/prices.csv")
        for row in report["comparison"]:
            p = frame[row["code"]].tolist()
            daily = [b / a - 1 for a, b in itertools.pairwise(p)]
            self.assertAlmostEqual(
                row["annualized_vol_pct"], stdev(daily) * sqrt(252) * 100, delta=0.005
            )
            worst = min(b / a - 1 for i, a in enumerate(p) for b in p[i:])
            self.assertAlmostEqual(row["max_drawdown_pct"], worst * 100, delta=0.005)
            for n in [5, 20, 60]:
                growth = 1
                for r in daily[-n:]:
                    growth *= 1 + r
                self.assertAlmostEqual(
                    row[f"return_{n}d_pct"], (growth - 1) * 100, delta=0.005
                )

    def test_missing(self):
        dates = pd.date_range("2026-01-01", periods=4)
        with self.assertRaisesRegex(ValueError, "2026-01-02"):
            t.aligned(pd.Series([5, 6, 7], index=dates.delete(1)), dates)

    def test_bad_prices(self):
        d = pd.Timestamp("2026-01-02")
        row = ["2026-01-01", 2, 2, 3, 1, 50]
        for rows in [
            [row, row],
            [row[:2] + [float("nan")] + row[3:]],
            [row[:2] + [4] + row[3:]],
            [row[:-1] + [0]],
        ]:
            with self.assertRaises(ValueError):
                t.clean(rows, d)

    def test_intraday(self):
        rows = [[f"2026-01-0{i}", 2, i, 4, 1, 50] for i in (3, 1, 2)]
        self.assertEqual(t.clean(rows, pd.Timestamp("2026-01-02")).tolist(), [1, 2])

    def test_duplicate_codes(self):
        with self.assertRaises(ValueError):
            t.compare_stocks(["600519"] * 2)

    def test_bad_arguments(self):
        for name, args in [
            ("unknown", "{}"),
            ("compare_stocks", '{"codes":[],"_save":"x"}'),
            ("search_stock", "{"),
            ("get_price_stats", '{"code":"bad"}'),
        ]:
            self.assertIn("error", dispatch(name, args))

    def test_loop(self):
        history = []
        run("测试", MockClient(), "mock", history)
        self.assertEqual(
            [x["tool_call_id"] for x in history if x["role"] == "tool"],
            ["call_0", "call_1", "call_2"],
        )
        self.assertIn("上限", run("测试", MockClient(), "mock", max_steps=1))


if __name__ == "__main__":
    unittest.main()
