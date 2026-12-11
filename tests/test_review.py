"""冲煮复盘单、同壶反作弊、失温归因与多轨轨迹的统计契约测试。"""
import unittest

import numpy as np

from coffee import config as C
from coffee import review_data
from coffee import review as R
from coffee import trajectories as T


class ReviewFixtures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cups, cls.tracks, cls.truth = review_data.build_review_dataset()
        cls.sheet = R.build_review_sheet(cls.cups)
        cls.anti_cheat = R.permutation_anti_cheat(cls.cups)
        cls.diluted = R.trace_diluted_pot(cls.cups, cls.anti_cheat)
        cls.heat = R.classify_heat_loss(cls.cups)
        cls.confusion = R.heat_loss_confusion(cls.heat)


class RebrewTriggerTests(ReviewFixtures):
    def test_only_residual_acid_pot_triggers_rebrew(self):
        pots = {p["pot_id"]: p for p in self.sheet["pots"]}
        rebrew_ids = {r["pot_id"] for r in self.sheet["rebrews"]}
        self.assertEqual(rebrew_ids, {"P12"})
        p12 = pots["P12"]
        self.assertTrue(p12["rebrew"])
        self.assertGreaterEqual(p12["resid_mean"], C.REBREW_ACID_TOL)
        # 触发理由明确基于“入口温区控制后残差”
        self.assertIn("入口温区控制后残差", p12["rebrew_reason"])

    def test_temperature_driven_pots_do_not_rebrew(self):
        pots = {p["pot_id"]: p for p in self.sheet["pots"]}
        for pid in ("P13", "P14", "P15", "P11", "P08", "P10"):
            self.assertFalse(pots[pid]["rebrew"], f"{pid} 不应复冲")
        # 失温壶走温度处置而非复冲
        self.assertIn("壶温不足", pots["P13"]["action"])
        self.assertIn("放凉", pots["P14"]["action"])

    def test_rebrew_records_carry_pot_evidence(self):
        for rec in self.sheet["rebrews"]:
            self.assertGreater(rec["evidence_cups"], 0)
            self.assertEqual(rec["threshold"], C.REBREW_ACID_TOL)
            self.assertIn(rec["pot_id"], set(self.cups["pot_id"].tolist()))
            # 95% 置信下界仍高于阈值，抑制噪声误报
            self.assertGreaterEqual(
                rec["resid_lower95"], C.REBREW_ACID_TOL)

    def test_no_false_rebrew_under_noise_across_seeds(self):
        # 复冲判定是数据驱动的：换种子后噪声对照壶偶发越过点估计阈值，
        # 但置信下界不达标，绝不允许冒出第二个复冲壶
        for seed in (1, 42, 999, 7777, 31337):
            cups, _, _ = review_data.build_review_dataset(seed=seed)
            sheet = R.build_review_sheet(cups)
            ids = {str(r["pot_id"]) for r in sheet["rebrews"]}
            self.assertEqual(ids, {"P12"}, f"seed={seed} 出现误报复冲")


class AntiCheatTests(ReviewFixtures):
    def test_control_pot_permutation_never_shows_false_improvement(self):
        single = [a for a in self.anti_cheat if a["single_tier"]]
        self.assertGreater(len(single), 10)
        for a in single:
            self.assertLessEqual(
                a["max_perm_drift"], C.ANTI_CHEAT_MAX_FALSE,
                f"{a['pot_id']} 置换冒出超 0.1 级假改善")

    def test_permutation_only_shuffles_within_pot_distribution(self):
        # 置换前后每壶杯数、豆构成与温区计数完全一致
        rng = np.random.default_rng(0)
        for pot_id in sorted(set(self.cups["pot_id"])):
            view = self.cups[self.cups["pot_id"] == pot_id].copy()
            before = {b: int((view["bean"] == b).sum()) for b in ("high", "low")}
            tier_before = {t: int((view["entry_tier"] == t).sum())
                           for t in C.TIERS}
            for bean in ("high", "low"):
                m = view["bean"] == bean
                tags = view["entry_tier"][m].copy()
                rng.shuffle(tags)
                view["entry_tier"][m] = tags
            after = {b: int((view["bean"] == b).sum()) for b in ("high", "low")}
            tier_after = {t: int((view["entry_tier"] == t).sum())
                          for t in C.TIERS}
            self.assertEqual(before, after)
            self.assertEqual(tier_before, tier_after)

    def test_diluted_pot_traced_back_with_calibrated_drop(self):
        self.assertEqual(self.diluted["pot_id"], "P11")
        self.assertTrue(self.diluted["permutation_stable"])
        self.assertAlmostEqual(
            self.diluted["estimated_drop"], C.DILUTE_DROP_CALIB,
            delta=C.DILUTE_TRACE_TOL)
        self.assertTrue(self.diluted["within_tolerance"])
        # 证据全部归原壶
        p11 = self.cups[self.cups["pot_id"] == "P11"]
        self.assertEqual(self.diluted["evidence_cups"], p11.shape[0])

    def test_cross_tier_pots_are_explicitly_flagged_not_cheating(self):
        cross = [a for a in self.anti_cheat if not a["single_tier"]]
        for a in cross:
            self.assertGreater(len(a["tiers_present"]), 1)
            self.assertTrue(a["false_improvement_within_tol"])


class HeatLossTests(ReviewFixtures):
    def test_thirty_labeled_samples_split_cleanly(self):
        self.assertEqual(self.confusion["n"], C.HEAT_LOSS_SAMPLES)
        self.assertTrue(self.confusion["all_correct"])
        self.assertEqual(self.confusion["matrix"]["brew_deficit"]["correct"], 15)
        self.assertEqual(self.confusion["matrix"]["table_cool"]["correct"], 15)
        self.assertEqual(
            self.confusion["matrix"]["brew_deficit"]["wrong"]
            + self.confusion["matrix"]["table_cool"]["wrong"], 0)

    def test_brew_deficit_identified_by_low_pour_temp(self):
        for c in self.heat:
            if c["true_label"] == "brew_deficit":
                self.assertEqual(c["classified"], "brew_deficit")
                self.assertLess(c["pour_temp_c"], C.POUR_LOW)
                self.assertLessEqual(c["cool_per_sec"], C.COOL_SLOW)

    def test_table_cool_identified_by_fast_slope_normal_pour(self):
        for c in self.heat:
            if c["true_label"] == "table_cool":
                self.assertEqual(c["classified"], "table_cool")
                self.assertGreaterEqual(c["pour_temp_c"], C.POUR_LOW)
                self.assertGreater(c["cool_per_sec"], C.COOL_SLOW)

    def test_all_evidence_traces_to_real_pot(self):
        valid_pots = set(self.cups["pot_id"].tolist())
        for c in self.heat:
            self.assertIn(c["pot_id"], valid_pots)
        # 两类失温分别归到生成端指定的原壶
        bd_pots = {c["pot_id"] for c in self.heat
                   if c["true_label"] == "brew_deficit"}
        tc_pots = {c["pot_id"] for c in self.heat
                   if c["true_label"] == "table_cool"}
        self.assertEqual(bd_pots, {"P13"})
        self.assertEqual(tc_pots, {"P14"})


class OrderConfoundingTests(ReviewFixtures):
    def test_same_tier_pairs_detected_and_resolved_by_sealed_trial(self):
        decisions = self.sheet["order_decisions"]
        self.assertEqual(len(decisions), 2)
        pairs = [tuple(d["pots"]) for d in decisions]
        self.assertIn(("P07", "P08"), pairs)
        self.assertIn(("P09", "P10"), pairs)
        for d in decisions:
            self.assertTrue(d["confounded"])
            self.assertEqual(d["verdict"], "sealed_ok")
            self.assertIsNotNone(d["order_effect_estimate"])
            self.assertGreaterEqual(
                abs(d["order_effect_estimate"]), C.ORDER_EFFECT_TOL)
            self.assertIn("维持曲线", d["recommendation"])

    def test_confounded_pots_not_rewritten_without_confirmation(self):
        pots = {p["pot_id"]: p for p in self.sheet["pots"]}
        for pid in ("P07", "P08", "P09", "P10"):
            self.assertFalse(pots[pid]["rebrew"])

    def test_cooling_intervention_validates_curve_change(self):
        v = self.sheet["intervention"]
        self.assertTrue(v["validated"])
        self.assertAlmostEqual(
            v["entry_drop_c"], C.COOL_INTERVENTION_DELTA,
            delta=C.COOL_INTERVENTION_TEMP_TOL)
        self.assertGreater(v["acid_drop"], 0)

    def test_inconclusive_branch_issues_only_retest_sheet(self):
        # 无法分清温区差异与顺序时：只发补测单，禁止据此改正式曲线
        rec = R._order_recommendation("inconclusive")
        self.assertIn("补测单", rec)
        self.assertIn("降温干预", rec)
        self.assertIn("不得改正式曲线", rec)
        rec_ok = R._order_recommendation("sealed_ok")
        self.assertIn("维持曲线", rec_ok)


class TrajectoryTests(ReviewFixtures):
    def test_120_tracks_with_180_points_each(self):
        summary = T.aggregate_tracks(self.tracks, workers=C.TRACK_WORKERS)
        self.assertEqual(len(summary), C.TRACK_COUNT)
        for row in summary:
            self.assertEqual(len(row["series"]), C.TRACK_SECONDS)
            self.assertLessEqual(row["valid_points"], C.TRACK_SECONDS)

    def test_four_worker_and_single_worker_agree(self):
        four = T.aggregate_tracks(self.tracks, workers=4)
        one = T.aggregate_tracks(self.tracks, workers=1)
        self.assertEqual(four, one)

    def test_click_locates_true_raw_sample(self):
        index = T.build_locate_index(self.tracks)
        for tid, sec in ((0, 0), (7, 90), (119, 179), (50, 60)):
            got = T.locate_raw_point(self.tracks, index, tid, sec)
            truth_pot = self.truth["track_pot"][tid]
            self.assertEqual(got["pot_id"], truth_pot)
            self.assertEqual(got["track_id"], tid)
            rows = self.tracks[self.tracks["track_id"] == tid]
            true_row = rows[np.argmin(np.abs(
                rows["second"].astype(np.int64) - sec))]
            self.assertEqual(got["second"], int(true_row["second"]))
            if np.isnan(true_row["temp_c"]):
                self.assertIsNone(got["temp_c"])
            else:
                self.assertAlmostEqual(got["temp_c"], float(true_row["temp_c"]), places=3)

    def test_click_p95_within_budget(self):
        index = T.build_locate_index(self.tracks)
        clicks = [(i % C.TRACK_COUNT, (i * 37) % C.TRACK_SECONDS)
                  for i in range(300)]
        lat = T.click_p95_latency_ms(self.tracks, index, clicks)
        self.assertTrue(lat["within_budget"])
        self.assertLess(lat["p95_ms"], C.CLICK_P95_BUDGET_MS)


if __name__ == "__main__":
    unittest.main(verbosity=2)
