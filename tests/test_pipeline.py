"""统计正确性与交互数据契约测试（纯 unittest，无第三方依赖）。"""
import math
import unittest

from coffee import config as C
from coffee import generate
from coffee.pipeline import run_pipeline


class PipelineStatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cups, cls.readings = generate.synthesize()
        cls.art = run_pipeline(cls.cups, cls.readings, workers=2)
        cls.by_ds = {r["dataset"]: r for r in cls.art["results"]}

    def test_record_scale_is_exactly_4m(self):
        self.assertEqual(self.readings.shape[0], 4_000_000)
        self.assertEqual(self.art["clean"]["total_records"], 4_000_000)

    def test_invalid_and_out_of_window_are_dropped(self):
        clean = self.art["clean"]
        rate = clean["dropped_records"] / clean["total_records"]
        self.assertAlmostEqual(rate, C.INVALID_RATE + C.WINDOW_MISS_RATE, delta=0.01)
        self.assertEqual(clean["cups_with_no_valid_reading"], 0)

    def test_group1_raw_flips_but_within_zone_stays_blind(self):
        r = self.by_ds["group1"]
        self.assertTrue(r["flip"])
        self.assertLess(r["raw"]["delta"], 0.0)
        for tier, d in r["tier_deltas"].items():
            self.assertAlmostEqual(d["delta"], C.BLIND_DELTA, delta=C.CALIB_TOL)
        self.assertAlmostEqual(
            r["standardized"]["delta"], C.BLIND_DELTA, delta=C.CALIB_TOL)

    def test_group2_common_support_and_missing_hot(self):
        r = self.by_ds["group2"]
        self.assertEqual(r["support"], ["cold", "mid"])
        self.assertEqual(r["missing"], ["hot"])
        self.assertEqual(r["cells"]["hot"]["high"]["n"], 0)
        self.assertGreater(r["cells"]["hot"]["low"]["n"], 0)
        # 共同温段上的总表同样翻面，且区内差值仍卡标定
        self.assertTrue(r["flip"])
        self.assertLess(r["raw"]["delta"], 0.0)
        for tier in r["support"]:
            self.assertAlmostEqual(
                r["tier_deltas"][tier]["delta"], C.BLIND_DELTA, delta=C.CALIB_TOL)
        self.assertAlmostEqual(
            r["standardized"]["delta"], C.BLIND_DELTA, delta=C.CALIB_TOL)

    def test_group2_within_zone_opposes_raw_table(self):
        r = self.by_ds["group2"]
        self.assertGreater(r["within_total"], 0.0)
        self.assertLess(r["raw"]["delta"], 0.0)
        self.assertLess(r["between_total"], 0.0)

    def test_calibration_check_all_blind_rows_pass(self):
        scopes = {(c["dataset"], c["scope"]) for c in self.art["checks"]}
        self.assertNotIn(("acid_batch", "standardized"), scopes)
        self.assertTrue(all(c["pass"] for c in self.art["checks"]))
        for c in self.art["checks"]:
            self.assertLessEqual(abs(c["error"]), C.CALIB_TOL)

    def test_acid_batch_detection(self):
        det = self.art["detection"]
        self.assertTrue(det["detected"])
        self.assertGreaterEqual(det["lift"], C.DETECT_MIN)
        # 实测增幅应回收生成端注入的真实额外豆效应
        self.assertAlmostEqual(det["lift"], C.EXTRA_ACID_BATCH, delta=0.15)
        acid = self.by_ds["acid_batch"]
        for tier, d in acid["tier_deltas"].items():
            self.assertAlmostEqual(
                d["delta"], C.BLIND_DELTA + C.EXTRA_ACID_BATCH, delta=C.CALIB_TOL + 0.1)

    def test_kitagawa_decomposition_reconstructs_raw_delta(self):
        for r in self.art["results"]:
            recon = r["between_total"] + r["within_total"]
            self.assertAlmostEqual(recon, r["raw"]["delta"], places=6)
            # 结构项必须是翻面的主导项（与原始差值同号且量级压过区内项）
            if r["flip"]:
                self.assertEqual(
                    math.copysign(1, r["between_total"]),
                    math.copysign(1, r["raw"]["delta"]))
                self.assertGreater(
                    abs(r["between_total"]), abs(r["within_total"]))

    def test_control_tasting_verifies_blind_delta_and_hot_refill(self):
        ctl = self.art["control"]
        for tier in C.TIERS:
            z = ctl["tiers"][tier]
            self.assertGreaterEqual(z["n_high"], C.CONTROL_CELL)
            self.assertGreaterEqual(z["n_low"], C.CONTROL_CELL)
            self.assertAlmostEqual(z["delta"], C.BLIND_DELTA, delta=C.CALIB_TOL)
        hot = ctl["tiers"]["hot"]
        self.assertEqual(
            hot["n_high"], C.CONTROL_CELL * C.CONTROL_REPEAT + C.CONTROL_HOT_EXTRA // 2)

    def test_measured_tier_reclassification_is_data_driven(self):
        # 分析端必须使用实测均温归区，而不是照搬名义温区
        report = self.art["report"]
        valid = report[report["measured_tier"] != "none"]
        for row in valid:
            lo, hi = C.TIER_BOUNDS[C.TIERS.index(row["measured_tier"])]
            self.assertGreaterEqual(row["measured_temp"], lo)
            self.assertLess(row["measured_temp"], hi)

    def test_render_payload_contract(self):
        from coffee.render import build_payload
        payload = build_payload(self.art)
        self.assertEqual(payload["clean"]["total_records"], 4_000_000)
        for ds in payload["datasets"]:
            self.assertIn("decomposition", ds)
            self.assertIn("missing", ds)
            self.assertTrue(all(t in C.TIERS for t in ds["support"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
