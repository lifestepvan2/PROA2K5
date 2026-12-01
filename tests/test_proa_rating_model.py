import copy
import statistics
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from proa_rating_model import assign_targets, current_player, rate_rosters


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

    def test_bad_generated_output_is_rejected_before_publication(self):
        with patch("proa_rating_model.predict_overall", return_value=60), \
                self.assertRaisesRegex(ValueError, "acceptance failed: overall_bounds"):
            rate_rosters({1: [player(1)]}, {1: result(8, 3)}, 2026)


if __name__ == "__main__":
    unittest.main()
