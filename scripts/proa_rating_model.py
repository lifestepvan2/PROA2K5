"""Current-season OVR calibration followed by a stats-based shooting pass."""
from __future__ import annotations

import math
import re
import statistics
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, field

if __package__:
    from .proa_attr_model import ATTR_MIN, ATTR_MAX, PlayerContext, Ratings, build_ratings, player_context
    from .overall_data import player_extras
    from .overall_model import predict_overall
else:
    from proa_attr_model import ATTR_MIN, ATTR_MAX, PlayerContext, Ratings, build_ratings, player_context
    from overall_data import player_extras
    from overall_model import predict_overall

# Quality calibration; attributes and physical archetypes live in proa_attr_model.
OVR_MIN, OVR_MAX = 65.0, 94.0
TEAM_BOTTOM, TEAM_TOP = 75.0, 85.0
TEAM_FULL_GAMES = 11
ROTATION_MPG, ROTATION_MIN = 15.0, 70.0
YOUTH_AGE, YOUTH_MPG, YOUTH_MAX = 22, 5.0, 70.0
ROLE_WEIGHT, PRODUCTION_WEIGHT = 0.5, 2.0
ROLE_PRIOR_GAMES, RESERVE_MPG = 3.0, 8.0
PRODUCTION_PRIOR_MINUTES, REFERENCE_MINUTES = 200.0, 100.0
PRODUCTION_Z_CAP = 2.0
MAX_ABOVE_90 = 15
POSITION_MEAN_SPREAD = 2.0
MEDIAN_RANGE = (79.0, 81.0)

FT_MIN_ATTEMPTS = 12
THREE_MIN_GAMES, THREE_MIN_ATTEMPTS = 6, 5
THREE_PREVIOUS_WEIGHT = 0.4
THREE_PERCENTAGES = (0, 20, 30, 40, 50)
THREE_ATTEMPTS_PER_GAME = (0.5, 1, 2.5, 5, 10)
THREE_RATINGS = (
    (50, 50, 60, 65, 65),
    (50, 55, 65, 70, 75),
    (55, 60, 70, 80, 85),
    (55, 65, 75, 95, 99),
    (60, 65, 80, 99, 99),
)


@dataclass
class RatedPlayer:
    pid: int
    ctx: PlayerContext
    minutes: float
    efficiency: float
    score: float = 0.0
    lower: float = OVR_MIN
    upper: float = OVR_MAX
    target: float = 0.0
    overall: float = 0.0
    ratings: Ratings = field(default_factory=dict)


def _clamp(value: float, lower: float, upper: float) -> float:
    return max(lower, min(upper, value))


def _validate_counts(totals: dict, keys: tuple[str, ...], description: str) -> None:
    for key in keys:
        value = totals.get(key)
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value) or value < 0 or int(value) != value):
            raise ValueError(f"{description} {key}: invalid count {value!r}")
    if totals["GP"] == 0 and any(totals[k] for k in keys if k != "GP"):
        raise ValueError(f"{description}: counts recorded without games")
    for made, attempts in (("FGM", "FGA"), ("3PM", "3PA"), ("FTM", "FTA")):
        if made in keys and totals[made] > totals[attempts]:
            raise ValueError(f"{description}: {made} exceeds {attempts}")


def current_player(player: dict, year: int) -> RatedPlayer:
    """Do not substitute pooled career rates when this season is missing or sparse."""
    pid = int(player["proa_id"])
    history = player.get("history")
    if not isinstance(history, dict) or not isinstance(history.get("seasons"), dict):
        raise ValueError(f"{pid}: current-season history is required; scrape without --no-stats")
    label = f"{year}_{year + 1}"
    season = history["seasons"].get(label)
    if season is None and label not in history.get("checked_seasons", []):
        raise ValueError(f"{pid}: season {label} has not been checked; regenerate the scrape cache")
    totals = season.get("totals") if season is not None else None
    if season is not None and not isinstance(totals, dict):
        raise ValueError(f"{pid}: missing current-season totals")
    keys = ("GP", "SEC", "PTS", "REB", "OREB", "DREB", "AST", "STL", "BLK", "TO",
            "FGM", "FGA", "3PM", "3PA", "FTM", "FTA")
    if totals is None:
        totals = dict.fromkeys(keys, 0)
    _validate_counts(totals, keys, f"{pid}: current-season")
    games, minutes = totals["GP"], totals["SEC"] / 60
    source = dict(player, games=games, minutes_total_sec=totals["SEC"])
    for name, key in (
        ("points_avg", "PTS"), ("rebounds_avg", "REB"), ("rebounds_off_avg", "OREB"),
        ("rebounds_def_avg", "DREB"), ("assists_avg", "AST"), ("steals_avg", "STL"),
        ("blocks_avg", "BLK"), ("turnovers_avg", "TO"), ("fga_avg", "FGA"),
    ):
        source[name] = totals[key] / games if games else 0.0
    for name, made, attempts in (("fg_pct", "FGM", "FGA"), ("fg3_pct", "3PM", "3PA"),
                                  ("ft_pct", "FTM", "FTA")):
        source[name] = 100 * totals[made] / totals[attempts] if totals[attempts] else 0.0
    fouls = totals.get("FLS")
    if fouls is not None and (isinstance(fouls, bool) or not isinstance(fouls, (int, float))
                              or not math.isfinite(fouls) or fouls < 0 or int(fouls) != fouls):
        raise ValueError(f"{pid}: invalid current-season FLS: {fouls!r}")
    source["fouls_per_min"] = fouls / minutes if fouls is not None and minutes else None
    ctx = player_context(source, year=year)
    if ctx.position not in ("PG", "SG", "SF", "PF", "C"):
        raise ValueError(f"{pid}: invalid rating position {ctx.position!r}")
    net = (sum(totals[k] for k in ("PTS", "REB", "AST", "STL", "BLK"))
           - (totals["FGA"] - totals["FGM"]) - (totals["FTA"] - totals["FTM"]) - totals["TO"])
    efficiency = 20 * net / max(minutes, 10 * games, 1)
    return RatedPlayer(pid, ctx, minutes, efficiency)


def three_point_rating(percentage: float, attempts_per_game: float) -> float:
    """Bilinear lookup, clamped to the table edges; round only after season blending."""
    if (not math.isfinite(percentage) or not 0 <= percentage <= 100
            or not math.isfinite(attempts_per_game) or attempts_per_game < 0):
        raise ValueError(f"Invalid three-point lookup inputs: {percentage}, {attempts_per_game}")

    def bracket(value: float, grid: tuple[float, ...]) -> tuple[int, float]:
        value = _clamp(value, grid[0], grid[-1])
        i = min(bisect_right(grid, value) - 1, len(grid) - 2)
        return i, (value - grid[i]) / (grid[i + 1] - grid[i])

    x, dx = bracket(percentage, THREE_PERCENTAGES)
    y, dy = bracket(attempts_per_game, THREE_ATTEMPTS_PER_GAME)
    low = THREE_RATINGS[y][x] * (1 - dx) + THREE_RATINGS[y][x + 1] * dx
    high = THREE_RATINGS[y + 1][x] * (1 - dx) + THREE_RATINGS[y + 1][x + 1] * dx
    return low * (1 - dy) + high * dy


def apply_shooting_ratings(player: dict, ratings: Ratings, year: int) -> dict:
    """Overwrite shooting after OVR fitting; current_player has validated current history."""
    history = player["history"]["seasons"]
    label = f"{year}_{year + 1}"
    current = history[label]["totals"] if label in history else {"FTM": 0, "FTA": 0}
    attempts = current["FTA"]
    percentage = 100 * current["FTM"] / attempts if attempts else None
    ft_before = ratings["Free Throws"]
    if percentage is not None and attempts >= FT_MIN_ATTEMPTS:
        ratings["Free Throws"] = round(_clamp(percentage, ATTR_MIN, ATTR_MAX))
    ft = {
        "before": ft_before, "after": ratings["Free Throws"],
        "applied": attempts >= FT_MIN_ATTEMPTS, "season": label,
        "made": current["FTM"], "attempts": attempts, "percentage": percentage,
        "reason": ("current-season FT percentage" if attempts >= FT_MIN_ATTEMPTS
                   else f"fewer than {FT_MIN_ATTEMPTS} current-season FTA; baseline retained"),
    }

    seasons = {}
    for season in history:
        match = re.fullmatch(r"(\d{4})_(\d{4})", season) if isinstance(season, str) else None
        if match is None or int(match[2]) != int(match[1]) + 1:
            raise ValueError(f"{player['proa_id']}: invalid history season {season!r}")
        if int(match[1]) <= year:
            seasons[int(match[1])] = season

    def eligible(start: int) -> dict | None:
        if start not in seasons:
            return None
        season = history[seasons[start]]
        totals = season.get("totals") if isinstance(season, dict) else None
        if not isinstance(totals, dict):
            raise ValueError(f"{player['proa_id']}: missing {seasons[start]} shooting totals")
        _validate_counts(totals, ("GP", "3PM", "3PA"), f"{player['proa_id']}: {seasons[start]}")
        if totals["GP"] < THREE_MIN_GAMES or totals["3PA"] < THREE_MIN_ATTEMPTS:
            return None
        percentage = 100 * totals["3PM"] / totals["3PA"]
        volume = totals["3PA"] / totals["GP"]
        return {
            "season": seasons[start], "games": totals["GP"], "made": totals["3PM"],
            "attempts": totals["3PA"], "percentage": percentage, "attempts_per_game": volume,
            "rating": three_point_rating(percentage, volume),
        }

    sources = []
    for start in sorted(seasons, reverse=True):
        primary = eligible(start)
        if primary is not None:
            sources.append(dict(primary, weight=1.0))
            previous = eligible(start - 1)
            if previous is not None:
                sources.append(dict(previous, weight=THREE_PREVIOUS_WEIGHT))
            break
    three_before = ratings["3pt Shot"]
    if sources:
        ratings["3pt Shot"] = round(sum(s["rating"] * s["weight"] for s in sources)
                                    / sum(s["weight"] for s in sources))
    return {
        "Free Throws": ft,
        "3pt Shot": {
            "before": three_before, "after": ratings["3pt Shot"],
            "applied": bool(sources), "sources": sources,
            "reason": ("eligible season lookup with previous-season blend" if len(sources) == 2
                       else "eligible season lookup; no eligible previous calendar season" if sources
                       else f"no season with {THREE_MIN_GAMES}+ games and "
                            f"{THREE_MIN_ATTEMPTS}+ 3PA; baseline retained"),
        },
    }


def assign_targets(teams: dict[int, list[RatedPlayer]], results: dict[int, dict]) -> dict[int, float]:
    """Bounded role/production scores shifted to each team's calibrated average."""
    if not teams or any(not players for players in teams.values()):
        raise ValueError("Rating generation requires nonempty team rosters")
    reference = defaultdict(list)
    for players in teams.values():
        for p in players:
            if p.minutes >= REFERENCE_MINUTES:
                reference[p.ctx.position].append(p.efficiency)
    for players in teams.values():
        for p in players:
            samples = reference[p.ctx.position]
            # A position without a meaningful sample has neutral production, not an invented ranking.
            z = ((p.efficiency - statistics.mean(samples)) / max(statistics.pstdev(samples), 1)
                 if samples else 0.0)
            production = _clamp(z, -PRODUCTION_Z_CAP, PRODUCTION_Z_CAP)
            production *= p.minutes / (p.minutes + PRODUCTION_PRIOR_MINUTES)
            reliability = p.ctx.games / (p.ctx.games + ROLE_PRIOR_GAMES)
            role = reliability * p.ctx.mpg + (1 - reliability) * min(p.ctx.mpg, RESERVE_MPG)
            p.score = ROLE_WEIGHT * role + PRODUCTION_WEIGHT * production
            p.lower = (ROTATION_MIN if p.ctx.mpg >= ROTATION_MPG else OVR_MIN) + 0.1
            p.upper = (min(OVR_MAX, YOUTH_MAX + max(0, p.ctx.mpg - YOUTH_MPG))
                       if p.ctx.age < YOUTH_AGE else OVR_MAX)

    def strength(tid: int) -> tuple[float, float]:
        r = results[tid]
        games = r["wins"] + r["losses"]
        return (r["wins"] / games if games else 0.5,
                (r["points_for"] - r["points_against"]) / games if games else 0.0)

    if set(teams) - set(results):
        raise ValueError(f"Missing regular-season team results: {sorted(set(teams) - set(results))}")
    for tid in teams:
        for key in ("wins", "losses", "points_for", "points_against"):
            value = results[tid].get(key)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"Team {tid}: invalid regular-season {key}: {value!r}")
    ranked = sorted(teams, key=lambda tid: (*strength(tid), -tid), reverse=True)
    anchors = {}
    for tid in ranked:
        tied_ranks = [i for i, other in enumerate(ranked) if strength(other) == strength(tid)]
        rank = statistics.mean(tied_ranks)
        full_anchor = (TEAM_TOP - (TEAM_TOP - TEAM_BOTTOM) * rank / (len(ranked) - 1)
                       if len(ranked) > 1 else statistics.mean((TEAM_TOP, TEAM_BOTTOM)))
        r = results[tid]
        trust = min((r["wins"] + r["losses"]) / TEAM_FULL_GAMES, 1.0)
        anchor = 80 + trust * (full_anchor - 80)
        anchors[tid] = anchor
        players = teams[tid]
        low_mean = statistics.mean(p.lower for p in players)
        high_mean = statistics.mean(p.upper for p in players)
        if not low_mean <= anchor <= high_mean:
            raise ValueError(f"Team {tid}: average {anchor:.2f} is infeasible within player limits "
                             f"({low_mean:.2f}..{high_mean:.2f})")
        lo = min(p.lower - p.score for p in players)
        hi = max(p.upper - p.score for p in players)
        for _ in range(60):
            shift = (lo + hi) / 2
            if statistics.mean(_clamp(p.score + shift, p.lower, p.upper) for p in players) < anchor:
                lo = shift
            else:
                hi = shift
        for p in players:
            p.target = _clamp(p.score + (lo + hi) / 2, p.lower, p.upper)
    return anchors


def _rating_report(teams: dict[int, list[RatedPlayer]], anchors: dict[int, float],
                   results: dict[int, dict]) -> dict:
    players = [p for team in teams.values() for p in team]
    values = [p.overall for p in players]
    positions = {pos: statistics.mean(p.overall for p in players if p.ctx.position == pos)
                 for pos in sorted({p.ctx.position for p in players})}
    team_means = {tid: statistics.mean(p.overall for p in team) for tid, team in teams.items()}
    median = statistics.median(values)
    checks = {
        "overall_bounds": all(OVR_MIN <= v <= 95 for v in values),
        "elite_count": sum(v > 90 for v in values) <= MAX_ABOVE_90,
        "rotation_floor": all(p.overall >= ROTATION_MIN for p in players if p.ctx.mpg >= ROTATION_MPG),
        "youth_ceiling": all(p.overall <= YOUTH_MAX + 0.11 for p in players
                             if p.ctx.age < YOUTH_AGE and p.ctx.mpg <= YOUTH_MPG),
        "team_calibration": all(abs(team_means[tid] - anchor) < 0.2 for tid, anchor in anchors.items()),
    }
    # League distribution criteria are not meaningful for a partial/single-team export.
    if len(teams) >= 6:
        checks["median"] = MEDIAN_RANGE[0] <= median <= MEDIAN_RANGE[1]
        checks["position_balance"] = max(positions.values()) - min(positions.values()) <= POSITION_MEAN_SPREAD
        ranked = sorted(anchors, key=lambda tid: anchors[tid], reverse=True)
        mature = [tid for tid in ranked if results[tid]["wins"] + results[tid]["losses"] >= TEAM_FULL_GAMES]
        stars = [p for tid in mature[:max(1, len(teams) // 3)]
                 for p in sorted(teams[tid], key=lambda p: p.ctx.mpg, reverse=True)[:2]]
        if len(mature) == len(teams):
            checks["top_team_stars"] = all(p.overall >= 85 for p in stars)
    warnings = [f"Team {tid} has no generated player above 80"
                for tid, team in teams.items() if max(p.overall for p in team) <= 80]
    report = {
        "players": len(players), "mean": statistics.mean(values), "median": median,
        "minimum": min(values), "maximum": max(values), "above_90": sum(v > 90 for v in values),
        "position_means": positions, "teams": {
            str(tid): {"average": team_means[tid], "target_average": anchors[tid], **results[tid]}
            for tid in teams},
        "checks": checks, "warnings": warnings,
        "player_ratings": {
            str(p.pid): {"target": p.target, "predicted": p.overall, "mpg": p.ctx.mpg,
                         "score": p.score, "position": p.ctx.position} for p in players},
    }
    return report


def validate_ratings(teams: dict[int, list[RatedPlayer]], anchors: dict[int, float],
                     results: dict[int, dict]) -> dict:
    """Reject baseline acceptance failures before the intentional shooting adjustments."""
    report = _rating_report(teams, anchors, results)
    failed = [name for name, passed in report["checks"].items() if not passed]
    if failed:
        raise ValueError(f"Generated rating acceptance failed: {', '.join(failed)}; "
                         f"median={report['median']:.2f}, "
                         f"range={report['minimum']:.2f}..{report['maximum']:.2f}, "
                         f">90={report['above_90']}. Tune proa_rating_model calibration, not OVR weights.")
    return report


def rate_rosters(rosters: dict[int, list[dict]], results: dict[int, dict],
                 year: int) -> tuple[dict[int, Ratings], dict]:
    teams = {tid: [current_player(p, year) for p in players] for tid, players in rosters.items()}
    players = [p for team in teams.values() for p in team]
    if len({p.pid for p in players}) != len(players):
        raise ValueError("A player appears on multiple current rosters")
    anchors = assign_targets(teams, results)
    played = [p for p in players if p.minutes > 0]
    defense = (statistics.mean(p.ctx.steals_avg for p in played),
               statistics.mean(p.ctx.blocks_avg for p in played)) if played else (0.0, 0.0)
    for p in players:
        p.ctx.league_steals_avg, p.ctx.league_blocks_avg = defense
        p.ratings = build_ratings(p.ctx, target_overall=p.target)
        overall = predict_overall(p.ctx.position, p.ratings, p.ctx.height_m, p.ctx.weight_kg,
                                  player_extras(p.ratings, p.ratings))
        if overall is None or not math.isfinite(overall):
            raise ValueError(f"{p.pid}: missing fitted Overall prediction")
        p.overall = overall
    baseline = validate_ratings(teams, anchors, results)
    baseline["stage"] = "baseline"
    source_players = {int(p["proa_id"]): p for team in rosters.values() for p in team}
    shooting = {}
    for p in players:
        shooting[p.pid] = apply_shooting_ratings(source_players[p.pid], p.ratings, year)
        overall = predict_overall(p.ctx.position, p.ratings, p.ctx.height_m, p.ctx.weight_kg,
                                  player_extras(p.ratings, p.ratings))
        if overall is None or not math.isfinite(overall):
            raise ValueError(f"{p.pid}: missing shooting-adjusted Overall prediction")
        p.overall = overall
    report = _rating_report(teams, anchors, results)
    report["stage"] = "shooting_adjusted"
    report["baseline"] = baseline
    report["warnings"] += [f"Baseline: {message}" for message in baseline["warnings"]]
    report["warnings"] += [
        f"Shooting-adjusted OVR departs from baseline acceptance: {name} (not refitted)"
        for name, passed in report["checks"].items() if not passed
    ]
    for p in players:
        before = baseline["player_ratings"][str(p.pid)]["predicted"]
        report["player_ratings"][str(p.pid)].update(
            baseline_predicted=before, overall_delta=p.overall - before, shooting=shooting[p.pid])
    return {p.pid: p.ratings for p in players}, report
