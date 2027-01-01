import json
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from gen_synth_techidx_24h import generate, parse_clock, summarize


class GeneratorTests(unittest.TestCase):
    def setUp(self):
        self.params = json.loads((ROOT / "params-hand-tuned.json").read_text(encoding="utf-8"))
        self.params["days"] = 1
        self.params["calendar"]["windows"][0].update(start="23:58", end="00:02")

    def test_relative_volume_compares_per_bar_averages(self):
        bars = [{"time": t, "close": 1, "volume": 10} for t in (0, 60, 120, 3600)]
        self.assertEqual(summarize(bars, 0)["hourRelativeVolume"], {"0": 1, "1": 1})
        bars[-1]["volume"] = 30
        self.assertEqual(summarize(bars, 0)["hourRelativeVolume"], {"0": 0.6667, "1": 2})

    def test_large_volumes_do_not_produce_nan_in_json(self):
        bars = [{"time": t, "close": 1, "volume": 10**308} for t in (0, 60, 3600)]
        summary = summarize(bars, 0)
        self.assertEqual(summary["hourRelativeVolume"], {"0": 1, "1": 1})
        json.dumps(summary, allow_nan=False)

    def test_overnight_bars_are_valid_and_repeatable(self):
        bars, meta = generate(self.params)
        self.assertEqual((bars, meta), generate(self.params))
        self.assertEqual(len(bars), 4)
        for i, bar in enumerate(bars):
            self.assertEqual(bar["time"], bars[0]["time"] + i * 60)
            self.assertGreaterEqual(bar["high"], max(bar["open"], bar["close"]))
            self.assertLessEqual(bar["low"], min(bar["open"], bar["close"]))
            self.assertGreaterEqual(bar["volume"], 0)
            self.assertTrue(all(math.isfinite(v) for v in bar.values()))

    def test_fine_tick_is_preserved(self):
        self.params.update(startPrice=1e-9, tickSize=1e-9, annualVolatility=0)
        bars, _ = generate(self.params)
        for field in ("open", "high", "low", "close"):
            self.assertEqual(bars[0][field], 1e-9)

    def test_quarter_tick_check_does_not_overflow(self):
        bars = [{"time": 0, "close": 1e308, "volume": 1}]
        self.assertTrue(summarize(bars, 0)["allClosesOnTick025"])
        bars[0]["close"] = 1.125
        self.assertFalse(summarize(bars, 0)["allClosesOnTick025"])

    def test_invalid_parameters_even_with_no_sessions(self):
        self.params["days"] = 0
        for key, value in (("tickSize", 0), ("tickSize", -0.25), ("tickSize", math.inf),
                           ("startPrice", math.nan), ("sessionGapVolatility", math.nan),
                           ("baseVolume", math.inf), ("annualVolatility", math.inf),
                           ("activityByHour", [1] * 23), ("activityByHour", [math.nan] * 24)):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                generate({**self.params, key: value})

    def test_unrepresentable_price_is_rejected(self):
        for changes in (dict(startPrice=1.7e308, tickSize=1e308, annualVolatility=0),
                        dict(annualVolatility=1e7)):
            with self.subTest(**changes), self.assertRaises(ValueError):
                generate({**self.params, **changes})

    def test_clock_does_not_roll_invalid_times_into_other_hours(self):
        self.assertEqual(parse_clock("24:00"), 1440)
        for clock in ("10:60", "24:01", "-1:30", "10:-1"):
            with self.subTest(clock=clock), self.assertRaises(ValueError):
                parse_clock(clock)
