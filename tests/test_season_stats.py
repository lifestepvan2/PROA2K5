import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import scrape as scraper
from season_stats import COUNT_KEYS, available_seasons, history_stats, parse_season_totals, parse_team_results, player_history, pool_seasons, team_relative_plus_minus


def table(games=10, points=30, league="ProA", team=True, fouls=True, pm=None):
    header = ["", *(["Team"] if team else []), "G", "Min", "2P-A-R", "3P-A-R",
              "FT-A-R", "P", "A", "R: O-D-T", *(["F"] if fouls else []), "BL", "ST", "TO"]
    row = ["HR", *(["ABC"] if team else []), str(games), "100:30 10:03", "10 - 20",
           "2 - 8", "4 - 5", str(points), "8", "3 - 9 - 12",
           *(["15 1.5"] if fouls else []), "2", "4", "7"]
    if pm is not None:
        header.append("PM")
        row.append(pm)
    return (f"<h5>{league} - Example</h5><table><tr>" +
            "".join(f"<th>{c}</th>" for c in header) + "</tr><tr>" +
            "".join(f"<td>{c}</td>" for c in row) + "</tr></table>")


def selector(*years, selected=None):
    return '<select name="season">' + "".join(
        f'<option value="{y}/{y+1}"' + (' selected' if selected == y else '') +
        f'>{y}/{y+1}</option>' for y in years) + '</select>'


class SeasonStatsTests(unittest.TestCase):
    def test_team_results_exclude_cup_and_pending_fixtures(self):
        def row(values, tag="td"):
            return "<tr>" + "".join(f"<{tag}>{v}</{tag}>" for v in values) + "</tr>"
        html = ("<table>" + row(["", "G", "2P-A-R", "P"], "th")
                + row(["Example", "2", "", "160"]) + row(["Gegner", "2", "", "150"]) + "</table>"
                + "<table>" + row(["", "Spieltag", "Datum", "Uhrzeit", "Heim", "Gast", "Ergebnis"], "th")
                + row(["Runde HR", "", "", "", "Heim Example", "Gast Other", "Ergebnis 90:70"])
                + row(["Runde HR", "", "", "", "Heim Other", "Gast Example", "Ergebnis 80:70"])
                + row(["Runde BBLP", "", "", "", "Heim Example", "Gast Other", "Ergebnis 10:99"])
                + row(["Runde HR", "", "", "", "Heim Example", "Gast Other", "Ergebnis --:--"])
                + "</table>")
        self.assertEqual(parse_team_results(html),
                         {"wins": 1, "losses": 1, "points_for": 160, "points_against": 150})
        with self.assertRaisesRegex(ValueError, "disagree"):
            parse_team_results(html.replace("90:70", "91:70"))
        with self.assertRaisesRegex(ValueError, "no regular-season"):
            parse_team_results("<html></html>")
        with self.assertRaisesRegex(ValueError, "invalid regular-season"):
            parse_team_results(html.replace("90:70", "unfinished"))

    def test_relative_pm_uses_current_season_and_unweighted_other_teammates(self):
        players = []
        for pid, games, pm in ((1, 10, 30), (2, 20, -20), (3, 10, 50),
                               (4, 9, 900), (5, 20, 0), (6, 20, None)):
            players.append({"proa_id": pid, "plus_minus_avg": 999,
                            "history": {"seasons": {
                                "2026_2027": {"totals": {"GP": games, "PM": pm}},
                                "2025_2026": {"totals": {"GP": 30, "PM": 900}},
                            }}})
        result = team_relative_plus_minus(players, 2026)
        self.assertEqual(result, {1: 1, 2: -5, 3: 4, 4: None, 5: None, 6: None})
        self.assertEqual(team_relative_plus_minus(players[:1], 2026), {1: None})
        self.assertEqual(team_relative_plus_minus(players, 2024), dict.fromkeys(range(1, 7)))

    def test_signed_plus_minus_totals_and_missing_data(self):
        for cell, expected in (("-35 -3.2", -35), ("+25 +2.3", 25), ("0 0.0", 0)):
            with self.subTest(cell=cell):
                result = parse_season_totals(table(pm=cell), proa_only=True)
                self.assertEqual(result["pm"], expected)
                self.assertEqual(history_stats(result)["totals"]["PM"], expected)
                self.assertEqual(player_history({2026: result})["career"]["totals"]["PM"], expected)
        self.assertIsNone(parse_season_totals(table())["pm"])
        with self.assertRaisesRegex(ValueError, "PM"):
            parse_season_totals(table(pm="unavailable"))

    def test_plus_minus_combined_and_team_summaries(self):
        html = table(pm="-35 -3.5") + table(pm="+25 2.5")
        self.assertEqual(parse_season_totals(html)["pm"], -10)
        self.assertEqual(parse_season_totals(html + table(team=False, pm="7 0.35"))["pm"], 7)
        self.assertIsNone(parse_season_totals(html + table())["pm"])

    def test_plus_minus_pool_uses_only_seasons_with_ten_games_and_data(self):
        def totals(games, pm, mpg):
            result = parse_season_totals(table(games=games, pm=pm))
            result["sec"] = games * mpg * 60
            return result
        seasons = {2026: totals(9, "900 100", 40), 2025: totals(10, "-30 -3", 20),
                   2024: totals(20, "100 5", 30), 2023: totals(30, None, 5)}
        result = pool_seasons(seasons, 2026)
        self.assertAlmostEqual(result["plus_minus_avg"], (-30 + .8 * 100) / (10 + .8 * 20))
        self.assertAlmostEqual(result["plus_minus_mpg"], (10 * 20 + .8 * 20 * 30) / (10 + .8 * 20))
        self.assertEqual(result["games"], 69)
        self.assertIsNone(pool_seasons({2026: seasons[2026]}, 2026)["plus_minus_avg"])
        zero_pm = totals(30, "0 0", 40)
        only_zero = pool_seasons({2026: zero_pm}, 2026)
        self.assertIsNone(only_zero["plus_minus_avg"])
        self.assertIsNone(only_zero["plus_minus_mpg"])
        with_zero = pool_seasons({**seasons, 2022: zero_pm}, 2026)
        self.assertEqual(with_zero["plus_minus_avg"], result["plus_minus_avg"])
        self.assertEqual(with_zero["plus_minus_mpg"], result["plus_minus_mpg"])
        self.assertEqual(with_zero["games"], result["games"] + 30)

    def test_nonzero_seasons_can_cancel_to_zero_pooled_pm(self):
        positive = parse_season_totals(table(pm="30 3"))
        negative = parse_season_totals(table(pm="-30 -3"))
        result = pool_seasons({2026: positive, 2025: negative}, 2026)
        self.assertEqual(result["plus_minus_avg"], 0)
        self.assertGreater(result["plus_minus_mpg"], 0)

    def test_fouls_seconds_and_unknown_starts(self):
        t = parse_season_totals(table(), proa_only=True)
        stats = history_stats(t)
        self.assertEqual(stats["totals"]["SEC"], 6030)
        self.assertEqual(stats["totals"]["MIN"], 100.5)
        self.assertEqual(stats["totals"]["FLS"], 15)
        self.assertIsNone(stats["totals"]["GS"])
        self.assertEqual(stats["averages"]["FPG"], 1.5)

    def test_combined_summary_wins_over_team_rows(self):
        result = parse_season_totals(table() + table() + table(games=20, team=False), proa_only=True)
        self.assertEqual(result["g"], 20)

    def test_mixed_league_combined_summary_is_not_used(self):
        result = parse_season_totals(
            table() + table(league="ProB") + table(games=20, team=False, league="Gesamt"),
            proa_only=True)
        self.assertEqual(result["g"], 10)
        self.assertIsNone(parse_season_totals(table(league="ProB"), proa_only=True))
        self.assertIsNone(parse_season_totals(table(league="BBL"), proa_only=True))

    def test_team_summaries_are_added_when_no_combined(self):
        self.assertEqual(parse_season_totals(table() + table(), proa_only=True)["g"], 20)

    def test_unknown_league_and_incomplete_headers_fail(self):
        with self.assertRaises(ValueError):
            parse_season_totals(table(league="Unknown"), proa_only=True)
        with self.assertRaises(ValueError):
            parse_season_totals(table().replace("<th>TO</th>", "<th>?</th>"), proa_only=True)
        with self.assertRaises(ValueError):
            parse_season_totals(table().replace("<td>7</td>", "<td></td>"), proa_only=True)

    def test_unavailable_fouls_are_not_zero(self):
        stats = history_stats(parse_season_totals(table(fouls=False), proa_only=True))
        self.assertIsNone(stats["totals"]["FLS"])
        self.assertIsNone(stats["averages"]["FPG"])

    def test_career_uses_sums_not_mean_of_season_rates(self):
        a = parse_season_totals(table(games=10, points=100))
        b = parse_season_totals(table(games=20, points=50))
        b["p2m"], b["p2a"] = 30, 60
        result = player_history({2024: a, 2025: b, 2026: None})
        self.assertEqual(result["career"]["totals"]["PTS"], 150)
        self.assertEqual(result["career"]["averages"]["PPG"], 5)
        self.assertAlmostEqual(result["career"]["averages"]["FG%"], 100 * 44 / 96, places=3)
        self.assertEqual(len(result["seasons"]), 2)
        self.assertEqual(len(result["checked_seasons"]), 3)

    def test_empty_career_and_unchanged_rating_weights(self):
        self.assertEqual(player_history({2026: None})["career"]["totals"]["GP"], 0)
        t = parse_season_totals(table())
        self.assertEqual(pool_seasons({2026: t}, 2026)["games"], 10)
        self.assertEqual(set(COUNT_KEYS) - set(t), set())

    def test_source_rebound_inconsistency_is_preserved_and_reported(self):
        totals = parse_season_totals(table())
        totals["reb"] += 1
        stats = history_stats(totals)
        self.assertEqual(stats["totals"]["REB"], 13)
        self.assertEqual(stats["totals"]["OREB"] + stats["totals"]["DREB"], 12)
        self.assertIn("source figures preserved", stats["warnings"][0])

    def test_season_discovery_and_old_cache_reparse(self):
        pages = {
            "player_1": selector(2026, 2020, selected=2026) + table(pm="-35 -3.5"),
            "player_1__2020_2021": selector(2026, 2020, selected=2020) + table(),
        }
        self.assertEqual(available_seasons(pages["player_1"]), [2026, 2020])
        with patch.object(scraper, "fetch_html", side_effect=lambda u, s, k, **kw: pages[k]), \
                patch.object(scraper, "save_json_cache"):
            result = scraper.collect_player_seasons(1, "2026_2027", 0)
        self.assertEqual(set(result), {2020, 2026})
        self.assertEqual(result[2020]["fls"], 15)
        self.assertEqual(result[2026]["pm"], -35)

    def test_wrong_season_response_is_rejected(self):
        html = selector(2026, 2020, selected=2026) + table()
        with patch.object(scraper, "fetch_html", return_value=html), \
                patch.object(scraper, "save_json_cache"), self.assertRaises(ValueError):
            scraper.collect_player_seasons(1, "2026_2027", 5)

    def test_rating_input_is_preserved_separately_from_proa_archive(self):
        pages = {
            "player_1": selector(2026, 2025, selected=2026) + table(),
            "player_1__2025_2026": selector(2026, 2025, selected=2025) + table(league="ProB"),
        }
        ratings = {}
        with patch.object(scraper, "fetch_html", side_effect=lambda u, s, k, **kw: pages[k]), \
                patch.object(scraper, "save_json_cache"):
            result = scraper.collect_player_seasons(1, "2026_2027", 5, rating_seasons=ratings)
        self.assertIsNone(result[2025])
        self.assertEqual(ratings[2025]["g"], 10)
        self.assertEqual(pool_seasons(ratings, 2026)["games"], 20)

    def test_requested_prior_season_is_not_parsed_from_latest_get(self):
        pages = {
            "player_1": selector(2026, 2025, selected=2026) + table(points=99),
            "player_1__2025_2026": selector(2026, 2025, selected=2025) + table(points=30),
        }
        with patch.object(scraper, "fetch_html", side_effect=lambda u, s, k, **kw: pages[k]), \
                patch.object(scraper, "save_json_cache"):
            result = scraper.collect_player_seasons(1, "2025_2026", 0)
        self.assertEqual(result[2025]["pts"], 30)
        self.assertNotIn(2026, result)

    def test_roster_triage_drops_fewest_current_minutes_then_youngest(self):
        def player(pid, sec, born, prior=0):
            seasons = {"2025_2026": {"totals": {"SEC": prior}}}
            if sec is not None:
                seasons["2026_2027"] = {"totals": {"SEC": sec}}
            return {"proa_id": pid, "history_anchor": 2026, "history": {"seasons": seasons},
                    "birth_year": born[0], "birth_month": born[1], "birth_day": born[2]}

        players = [
            player(1, 600, (1995, 1, 1)),
            player(2, None, (2001, 5, 1), prior=90000),  # no current minutes; prior seasons do not count
            player(3, None, (2004, 3, 2)),
            player(4, 30, (2006, 1, 1)),
            player(5, None, (2004, 3, 1)),
            player(6, 900, (2007, 1, 1)),
        ]
        kept, dropped = scraper.triage_roster(players, 3)
        self.assertEqual([p["proa_id"] for p in dropped], [3, 5, 2])
        self.assertEqual([p["proa_id"] for p in kept], [1, 4, 6])
        self.assertEqual(scraper.triage_roster(players, 6), (players, []))

    def test_triage_uses_requested_year_not_cached_anchor(self):
        players = [
            {"proa_id": 1, "history_anchor": 2026, "history": {"seasons": {
                "2026_2027": {"totals": {"SEC": 600}},
                "2027_2028": {"totals": {"SEC": 0}}}}},
            {"proa_id": 2, "history_anchor": 2026, "history": {"seasons": {
                "2026_2027": {"totals": {"SEC": 0}},
                "2027_2028": {"totals": {"SEC": 600}}}}},
        ]
        kept, dropped = scraper.triage_roster(players, 1, year=2027)
        self.assertEqual([p["proa_id"] for p in kept], [2])
        self.assertEqual([p["proa_id"] for p in dropped], [1])


if __name__ == "__main__":
    unittest.main()
