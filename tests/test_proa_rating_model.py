import copy
import statistics
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from proa_attr_model import build_ratings
from overall_data import player_extras
from overall_model import predict_overall
from proa_rating_model import (
    apply_shooting_ratings, assign_targets, current_player, rate_rosters, three_point_rating,
)


def player(pid, mpg=20, games=11, birth=2000, position="PG"):
    totals = dict.fromkeys(("GP", "SEC", "PTS", "REB", "OREB", "DREB", "AST", "STL", "BLK",
                            "TO", "FGM", "FGA", "3PM", "3PA", "FTM", "FTA", "FLS"), 0)
    totals.update(GP=games, SEC=mpg * games * 60, PTS=games * 10, FGM=games * 4,
                  FGA=games * 10, FTM=games * 2, FTA=games * 3, FLS=games * 2)
    return {"proa_id": pid, "position": position, "birth_year": birth,
            "history": {"seasons": {"2026_2027": {"totals": totals}}}}


def result(wins, losses, margin=0):
    return {"wins": wins, "losses": losses, "points_for": 1000 + margin, "points_against": 1000}


class RatingModelTests(unittest.TestCase):
    def test_quality_ignores_historic_pm_and_pooled_minutes(self):
        source = player(1, mpg=8, games=4)
        original = current_player(source, 2026)
        source.update(games=100, minutes_total_sec=999999, plus_minus_avg=1000, points_avg=99)
        source["history"]["seasons"]["2025_2026"] = {"totals": {"GP": 34, "PM": 9999}}
        updated = current_player(source, 2026)
        self.assertEqual(updated.ctx, original.ctx)
        self.assertEqual(updated.efficiency, original.efficiency)
        self.assertEqual(updated.ctx.mpg, 8)

    def test_team_budgets_and_current_role_determine_targets(self):
        teams = {1: [current_player(player(i, mpg=m), 2026) for i, m in ((1, 10), (2, 20), (3, 30))],
                 2: [current_player(player(i, mpg=m), 2026) for i, m in ((4, 10), (5, 20), (6, 30))]}
        anchors = assign_targets(teams, {1: result(10, 1, 100), 2: result(1, 10, -100)})
        self.assertAlmostEqual(statistics.mean(p.target for p in teams[1]), 85)
        self.assertAlmostEqual(statistics.mean(p.target for p in teams[2]), 75)
        self.assertEqual(anchors, {1: 85, 2: 75})
        self.assertLess(teams[1][0].target, teams[1][2].target)
        self.assertGreater(teams[1][1].target, teams[2][1].target)

    def test_young_reserves_stay_low_and_infeasible_budget_is_explicit(self):
        teams = {1: [current_player(player(1, mpg=0, birth=2007), 2026),
                     current_player(player(2, mpg=25), 2026),
                     current_player(player(3, mpg=30), 2026)]}
        assign_targets(teams, {1: result(8, 3)})
        self.assertLessEqual(teams[1][0].target, 70)
        with self.assertRaisesRegex(ValueError, "infeasible"):
            assign_targets({1: teams[1][:1]}, {1: result(8, 3)})

    def test_one_appearance_is_not_a_star_and_early_team_strength_shrinks(self):
        teams = {1: [current_player(player(1, mpg=40, games=1), 2026),
                     current_player(player(2, mpg=25), 2026)],
                 2: [current_player(player(3, mpg=20), 2026)]}
        anchors = assign_targets(teams, {1: result(1, 0), 2: result(0, 1)})
        self.assertLess(teams[1][0].score, teams[1][1].score)
        self.assertTrue(80 < anchors[1] < 81)
        self.assertTrue(79 < anchors[2] < 80)

    def test_identical_team_records_have_equal_anchors(self):
        teams = {i: [current_player(player(i), 2026)] for i in (1, 2)}
        self.assertEqual(assign_targets(teams, {1: result(6, 5), 2: result(6, 5)}),
                         {1: 80, 2: 80})

    def test_missing_history_malformed_counts_and_results_fail(self):
        with self.assertRaisesRegex(ValueError, "current-season history"):
            current_player({"proa_id": 1}, 2026)
        source = player(1)
        for value in (float("nan"), -1, None, 1.5):
            malformed = copy.deepcopy(source)
            malformed["history"]["seasons"]["2026_2027"]["totals"]["SEC"] = value
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "current-season SEC"):
                current_player(malformed, 2026)
        with self.assertRaisesRegex(ValueError, "Missing regular-season"):
            assign_targets({1: [current_player(source, 2026)]}, {})
        with self.assertRaisesRegex(ValueError, "has not been checked"):
            current_player({**source, "history": {"seasons": {}}}, 2026)

    def test_generation_is_deterministic_and_reports_unoverridden_attributes(self):
        rosters = {1: [player(1, mpg=10), player(2, mpg=30, position="C")]}
        first, report = rate_rosters(rosters, {1: result(8, 3)}, 2026)
        self.assertEqual((first, report), rate_rosters(rosters, {1: result(8, 3)}, 2026))
        self.assertTrue(all(report["checks"].values()))
        self.assertAlmostEqual(report["teams"]["1"]["average"], 80, delta=.1)
        self.assertEqual(set(first), {1, 2})

    def test_baseline_acceptance_failures_are_reported_without_stopping_generation(self):
        with patch("proa_rating_model.predict_overall", return_value=60):
            generated, report = rate_rosters({1: [player(1)]}, {1: result(8, 3)}, 2026)
        self.assertIn(1, generated)
        self.assertFalse(report["baseline"]["checks"]["overall_bounds"])
        self.assertFalse(report["baseline"]["checks"]["team_calibration"])
        self.assertIn("Baseline: Rating acceptance failed: overall_bounds", report["warnings"])
        self.assertIn("Baseline: Rating acceptance failed: team_calibration", report["warnings"])
        self.assertTrue(any("Shooting-adjusted" in warning for warning in report["warnings"]))

    def test_shooting_drift_is_reported_without_refitting_other_attributes(self):
        source = player(1)
        source["history"]["seasons"]["2026_2027"]["totals"].update(FTM=0, FTA=12)
        generated, report = rate_rosters({1: [source]}, {1: result(8, 3)}, 2026)
        baseline = build_ratings(current_player(source, 2026).ctx, target_overall=80)
        final = generated[1]
        self.assertEqual(final["Free Throws"], 25)
        for attr in baseline.keys() - {"3pt Shot", "Free Throws"}:
            self.assertEqual(final[attr], baseline[attr], attr)
        entry = report["player_ratings"]["1"]
        actual = predict_overall("PG", final, 1.90, 85.0, player_extras(final, final))
        self.assertEqual(entry["predicted"], actual)
        self.assertAlmostEqual(entry["overall_delta"], actual - entry["baseline_predicted"])
        self.assertTrue(all(report["baseline"]["checks"].values()))
        self.assertFalse(report["checks"]["team_calibration"])
        self.assertTrue(any("not refitted" in warning for warning in report["warnings"]))
        self.assertEqual(entry["shooting"]["Free Throws"]["after"], final["Free Throws"])


class ShootingTests(unittest.TestCase):
    def test_lookup_interpolates_both_axes_and_clamps_edges(self):
        for percentage, volume, expected in (
            (35, 3.75, 80), (20, 1, 55), (0, 10, 60), (0, 0.1, 50), (100, 15, 99),
        ):
            with self.subTest(percentage=percentage, volume=volume):
                self.assertAlmostEqual(three_point_rating(percentage, volume), expected)
        for percentage, volume in ((float("nan"), 1), (30, float("inf")), (30, -1), (101, 2)):
            with self.subTest(percentage=percentage, volume=volume), self.assertRaises(ValueError):
                three_point_rating(percentage, volume)

    def test_ft_uses_current_percentage_at_12_attempts_and_keeps_low_sample_baseline(self):
        for made, attempts, expected in ((8, 11, 77), (6, 12, 50), (0, 12, 25), (12, 12, 99)):
            with self.subTest(made=made, attempts=attempts):
                source = player(1, games=1)
                source["history"]["seasons"]["2026_2027"]["totals"].update(FTM=made, FTA=attempts)
                source["history"]["seasons"]["2025_2026"] = {
                    "totals": {"GP": 20, "3PM": 0, "3PA": 0, "FTM": 100, "FTA": 100}}
                ratings = {"Free Throws": 77, "3pt Shot": 70}
                report = apply_shooting_ratings(source, ratings, 2026)
                self.assertEqual(ratings["Free Throws"], expected)
                self.assertEqual(report["Free Throws"]["applied"], attempts >= 12)

    def test_three_blends_unrounded_season_ratings_with_normalized_weight(self):
        source = player(1, games=10)
        source["history"]["seasons"]["2026_2027"]["totals"].update(
            **{"3PM": 20, "3PA": 50})
        source["history"]["seasons"]["2025_2026"] = {
            "totals": {"GP": 10, "3PM": 15, "3PA": 50}}
        ratings = {"Free Throws": 77, "3pt Shot": 70, "Speed": 83, "Fastbreak": 83}
        report = apply_shooting_ratings(source, ratings, 2026)
        self.assertEqual(ratings["3pt Shot"], 89)  # (95 + 0.4 * 75) / 1.4
        self.assertEqual([s["weight"] for s in report["3pt Shot"]["sources"]], [1, .4])
        self.assertEqual(ratings["Speed"], 83)
        self.assertEqual(ratings["Fastbreak"], 83)

        source["history"]["seasons"]["2026_2027"]["totals"].update(
            **{"3PM": 3, "3PA": 5, "GP": 6})
        source["history"]["seasons"]["2025_2026"]["totals"].update(
            **{"3PM": 1, "3PA": 5, "GP": 6})
        report = apply_shooting_ratings(source, ratings, 2026)
        samples = report["3pt Shot"]["sources"]
        self.assertEqual(ratings["3pt Shot"], 66)
        prematurely_rounded = round((round(samples[0]["rating"]) + .4 * round(samples[1]["rating"])) / 1.4)
        self.assertEqual(prematurely_rounded, 67)

    def test_three_thresholds_and_missing_previous_season(self):
        for games, attempts, applied in ((5, 5, False), (6, 4, False), (6, 5, True)):
            with self.subTest(games=games, attempts=attempts):
                source = player(1, games=games)
                source["history"]["seasons"]["2026_2027"]["totals"].update(
                    **{"3PM": 0, "3PA": attempts})
                ratings = {"Free Throws": 77, "3pt Shot": 77}
                report = apply_shooting_ratings(source, ratings, 2026)
                self.assertEqual(report["3pt Shot"]["applied"], applied)
                self.assertEqual(ratings["3pt Shot"], 50 if applied else 77)
                if applied:
                    self.assertEqual(len(report["3pt Shot"]["sources"]), 1)

    def test_three_falls_back_to_old_season_without_crossing_gap_or_using_future(self):
        source = player(1, games=5)
        source["history"]["seasons"].update({
            "2022_2023": {"totals": {"GP": 10, "3PM": 20, "3PA": 50}},
            "2020_2021": {"totals": {"GP": 10, "3PM": 0, "3PA": 50}},
            "2027_2028": {"totals": {"GP": 10, "3PM": 0, "3PA": 50}},
        })
        ratings = {"Free Throws": 77, "3pt Shot": 70}
        report = apply_shooting_ratings(source, ratings, 2026)
        self.assertEqual(ratings["3pt Shot"], 95)
        self.assertEqual([s["season"] for s in report["3pt Shot"]["sources"]], ["2022_2023"])

    def test_malformed_historical_shooting_is_not_silently_discarded(self):
        for totals in ({"GP": 10, "3PM": 6, "3PA": 5},
                       {"GP": 0, "3PM": 0, "3PA": 5},
                       {"GP": 10, "3PM": 0, "3PA": float("nan")},
                       {"GP": 10, "3PM": 0}):
            with self.subTest(totals=totals):
                source = player(1)
                source["history"]["seasons"]["2025_2026"] = {"totals": totals}
                with self.assertRaises(ValueError):
                    apply_shooting_ratings(source, {"Free Throws": 77, "3pt Shot": 70}, 2026)


if __name__ == "__main__":
    unittest.main()
