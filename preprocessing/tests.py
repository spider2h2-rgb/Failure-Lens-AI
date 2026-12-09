from unittest import TestCase

import pandas as pd

from .pipeline import transform


class PipelineTests(TestCase):
    def test_recent_forward_fill_group_boundaries_and_training_only_fit(self):
        frame = pd.DataFrame({
            "t": pd.date_range("2026-01-01", periods=8, freq="5s", tz="UTC").astype(str),
            "device_id": ["A"] * 6 + ["B"] * 2,
            "cpu_pct": [10, 20, None, None, None, 100, None, None],
            "ram_pct": [20, 30, 40, 50, 60, 95, 80, 45],
        })
        config = {"timestamp": "t", "timestamp_unit": "iso", "entity": "device_id",
                  "numeric": ["cpu_pct", "ram_pct"], "conversions": {}, "align_seconds": 0,
                  "gap_seconds": 10, "missing": "forward", "train_fraction": .5, "window": 3, "scale": True}
        output, trained, _, _ = transform(frame, config)
        self.assertEqual(output.loc[2, "cpu_pct"], 20)
        self.assertTrue(pd.isna(output.loc[4, "cpu_pct"]))
        self.assertTrue(pd.isna(output.loc[6, "cpu_pct"]))
        self.assertTrue(output.loc[2, "fl_missing_cpu_pct"])
        changed = frame.copy()
        changed.loc[4:, "ram_pct"] = 99
        _, again, _, _ = transform(changed, config)
        self.assertEqual(trained, again)
        inference, _, _, _ = transform(changed.drop(columns="ram_pct"), config, fitted=trained)
        self.assertTrue(inference["fl_missing_ram_pct"].all())
        self.assertTrue((inference["fl_split"] == "inference").all())
