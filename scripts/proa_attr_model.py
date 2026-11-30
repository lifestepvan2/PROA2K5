"""
proa_attr_model.py
==================
Stats-driven attribute model for ProA roster imports. It outputs the 19 NBA 2K5 (PS2) attributes directly
(see rating_map_2k5.py for their byte offsets in the player record).

Pipeline overview
-----------------
Each step is a function with signature (ratings: Ratings, ctx: PlayerContext) -> None.
Visible-stat steps mutate *ratings* in-place in the order listed in PIPELINE.
The final quality balance runs after hidden attributes have been generated.
To disable a step, comment it out of PIPELINE. To add a new rule, add a function
and append it to PIPELINE — no other wiring is required.

Steps
-----
1. apply_position_baseline     – Set all 19 attrs from positional archetype
2. apply_impact_scaling        – Adjust all attrs by normalized plus/minus, plus scoring load
2b. apply_relative_impact_scaling – Current-season teammate-relative PM, weighted by position
3. apply_stat_modifiers        – Targeted deltas per individual stat (3P%, AST, REB …)
4. apply_physical_modifiers    – Height and weight → athleticism / size adjustments
5. apply_age_modifiers         – Career arc: raw youth vs IQ of veterans
6. apply_positional_floors     – Guarantee no position is "unplayable"
7. apply_quality_balance       – Rebalance actual attributes using the fitted OVR

The final balance runs after hidden attributes, since they contribute to OVR.

Attribute names are the column names of proa_scraped.xlsx (ALL_ATTRS).

Several 2K5 attributes bundle what the former 2K26-style model (34 attributes plus a conversion step) rated separately.
Where a rule used to touch one component of a bundle, the 2K5 attribute gets the matching share of the delta, e.g. a
rule on "Passing IQ" only moves "Passing" by a third (it was the average of three components).
"""

from __future__ import annotations

import datetime
import math
import random
import warnings
from dataclasses import dataclass
from typing import Callable
if __package__:
    from .rating_map_2k5 import HIDDEN_ATTR_OFFSETS
else:
    from rating_map_2k5 import HIDDEN_ATTR_OFFSETS

HIDDEN_ATTRS = tuple(HIDDEN_ATTR_OFFSETS)

# ---------------------------------------------------------------------------
# Types
# ---------------------------------------------------------------------------

Ratings = dict[str, int]
ModifierFn = Callable[[Ratings, "PlayerContext"], None]

# The 19 NBA 2K5 attributes written to the Excel file (column order of proa_scraped.xlsx).
# Byte offsets: ATTR_OFFSETS in rating_map_2k5.py.
ALL_ATTRS: tuple[str, ...] = (
    "Close Shot",
    "Midrange Shot",
    "3pt Shot",
    "Free Throws",
    "Layup",
    "Dunk",
    "Ball Handling",
    "Passing",
    "Post Offense",
    "Post Defense",
    "Block",
    "Steal",
    "Offensive Rebound",
    "Defensive Rebound",
    "Speed",
    "Stamina",
    "Durability",         # no ProA statistic behind it: follows the hustle-type rules (offensive rebounding, floors)
    "Defensive Awareness",
    "Offensive Awareness",
)

ATTR_MIN = 25
ATTR_MAX = 99

# ---------------------------------------------------------------------------
# PlayerContext
# ---------------------------------------------------------------------------

@dataclass
class PlayerContext:
    """
    All scraped data for a single player.
    Derived fields (mpg, age) are computed automatically from raw fields.
    Pass 0 / sensible defaults for any field not available from the scraper.
    """
    # --- Vitals ---
    position:   str   = "PG"    # One of: PG, SG, SF, PF, C
    birth_year: int   = 1995
    height_m:   float = 1.90    # metres
    weight_kg:  float = 85.0    # kilograms

    # --- Season stats ---
    games:            int   = 0
    minutes_total_sec: int  = 0   # total minutes played across all games (seconds)
    points_avg:       float = 0.0
    assists_avg:      float = 0.0
    rebounds_avg:     float = 0.0
    rebounds_off_avg: float = 0.0
    rebounds_def_avg: float = 0.0
    steals_avg:       float = 0.0
    blocks_avg:       float = 0.0
    turnovers_avg:    float = 0.0
    fg_pct:           float = 0.0  # 0–100 scale as returned by scraper
    fg3_pct:          float = 0.0  # 0–100 scale
    ft_pct:           float = 0.0  # 0–100 scale
    fga_avg:          float = 0.0
    fouls_per_min:    float | None = None
    rating_year:      int | None = None
    league_steals_avg: float = 0.0
    league_blocks_avg: float = 0.0
    plus_minus_avg:   float | None = None  # pooled only from seasons with >=10 games
    plus_minus_mpg:   float | None = None  # minutes from those same seasons
    relative_plus_minus: float | None = None

    # --- Derived (read-only properties) ---

    @property
    def mpg(self) -> float:
        """Average minutes per game. Minutes_total_sec is in seconds."""
        if self.games <= 0:
            return 0.0
        return (self.minutes_total_sec / 60) / self.games

    @property
    def age(self) -> int:
        """Age as of the current season (prorated from birth year only)."""
        return (self.rating_year or datetime.date.today().year) - self.birth_year

    @property
    def height_cm(self) -> float:
        return self.height_m * 100.0

    @property
    def ast_to_ratio(self) -> float:
        """Assist-to-turnover ratio. Returns 0 when turnovers == 0."""
        if self.turnovers_avg <= 0:
            return 0.0
        return self.assists_avg / self.turnovers_avg


# ---------------------------------------------------------------------------
# Primitive helpers
# ---------------------------------------------------------------------------

def _add(ratings: Ratings, attr: str, delta: float) -> None:
    """Add *delta* (rounded) to an attribute, clamping the result to [ATTR_MIN, ATTR_MAX]."""
    ratings[attr] = max(ATTR_MIN, min(ATTR_MAX, ratings[attr] + int(round(delta))))


def _floor(ratings: Ratings, attr: str, minimum: int) -> None:
    """Raise an attribute to at least *minimum* (never lower it)."""
    ratings[attr] = max(ratings[attr], minimum)


def _ceil(ratings: Ratings, attr: str, maximum: int) -> None:
    """Lower an attribute to at most *maximum* (never raise it)."""
    ratings[attr] = min(ratings[attr], maximum)


def _add_many(ratings: Ratings, attrs: list[str], delta: float) -> None:
    for attr in attrs:
        _add(ratings, attr, delta)


def _add_shares(ratings: Ratings, delta: float, shares: dict[str, float]) -> None:
    """Add *delta* scaled by a per-attribute share (for attributes that bundle several old components)."""
    for attr, share in shares.items():
        _add(ratings, attr, delta * share)


def _blank_ratings() -> Ratings:
    return {attr: 50 for attr in ALL_ATTRS}


# ---------------------------------------------------------------------------
# Step 1 – Positional baseline
# ---------------------------------------------------------------------------
# Every attribute gets an initial value that reflects the positional archetype.
# These are the "average ProA player" values for each position.
# Adjust these dicts to shift the entire floor for a position.

## note: 50 is the lower limit in NBA 2k5!

_POSITION_BASELINES: dict[str, Ratings] = {
    "PG": {
        "Close Shot": 70, "Midrange Shot": 75, "3pt Shot": 70, "Free Throws": 80,
        "Layup": 78, "Dunk": 57,
        "Ball Handling": 82, "Passing": 82,
        "Post Offense": 50, "Post Defense": 50,
        "Block": 50, "Steal": 82,
        "Offensive Rebound": 50, "Defensive Rebound": 50,
        "Speed": 80, "Stamina": 77, "Durability": 72,
        "Defensive Awareness": 69, "Offensive Awareness": 71,
    },
    "SG": {
        "Close Shot": 72, "Midrange Shot": 75, "3pt Shot": 77, "Free Throws": 77,
        "Layup": 76, "Dunk": 60,
        "Ball Handling": 74, "Passing": 67,
        "Post Offense": 52, "Post Defense": 55,
        "Block": 55, "Steal": 72,
        "Offensive Rebound": 50, "Defensive Rebound": 55,
        "Speed": 78, "Stamina": 77, "Durability": 71,
        "Defensive Awareness": 69, "Offensive Awareness": 71,
    },
    "SF": {
        "Close Shot": 73, "Midrange Shot": 73, "3pt Shot": 66, "Free Throws": 73,
        "Layup": 77, "Dunk": 67,
        "Ball Handling": 68, "Passing": 64,
        "Post Offense": 55, "Post Defense": 65,
        "Block": 60, "Steal": 67,
        "Offensive Rebound": 62, "Defensive Rebound": 62,
        "Speed": 73, "Stamina": 76, "Durability": 72,
        "Defensive Awareness": 69, "Offensive Awareness": 71,
    },
    "PF": {
        "Close Shot": 75, "Midrange Shot": 67, "3pt Shot": 63, "Free Throws": 65,
        "Layup": 72, "Dunk": 72,
        "Ball Handling": 58, "Passing": 60,
        "Post Offense": 71, "Post Defense": 74,
        "Block": 70, "Steal": 60,
        "Offensive Rebound": 78, "Defensive Rebound": 76,
        "Speed": 62, "Stamina": 77, "Durability": 77,
        "Defensive Awareness": 65, "Offensive Awareness": 67,
    },
    "C": {
        "Close Shot": 79, "Midrange Shot": 62, "3pt Shot": 50, "Free Throws": 62,
        "Layup": 70, "Dunk": 77,
        "Ball Handling": 50, "Passing": 53,
        "Post Offense": 74, "Post Defense": 79,
        "Block": 79, "Steal": 55,
        "Offensive Rebound": 80, "Defensive Rebound": 80,
        "Speed": 52, "Stamina": 79, "Durability": 78,
        "Defensive Awareness": 62, "Offensive Awareness": 66,
    },
}


def apply_position_baseline(ratings: Ratings, ctx: PlayerContext) -> None:
    """
    Step 1: Overwrite all attributes with the positional archetype values.
    This always runs first and establishes everything — subsequent steps
    layer deltas on top of these values.
    Falls back to SG baseline for any unrecognised position string.
    """
    baseline = _POSITION_BASELINES.get(ctx.position, _POSITION_BASELINES["SG"])
    ratings.update(baseline)


# ---------------------------------------------------------------------------
# Step 2 – Impact scaling (plus/minus + scoring)
# ---------------------------------------------------------------------------
# Point-scoring bonus: only applied to offensive attributes, so a dominant
# scorer stands out offensively without becoming a superhuman defender.
# Shares < 1: the old model boosted only part of the components of that attribute.

_SCORING_SHARES: dict[str, float] = {
    "Close Shot": 1, "Midrange Shot": 1, "3pt Shot": 1, "Layup": 1,
    "Post Offense": 2 / 3, "Dunk": 1 / 2, "Offensive Awareness": 2 / 3,
}

def apply_impact_scaling(ratings: Ratings, ctx: PlayerContext) -> None:
    """
    Step 2: Apply normalized plus/minus from eligible seasons (>=10 games),
    plus a targeted scoring bonus for high-usage offensive players.
    """
    if ctx.plus_minus_avg is not None:
        if (ctx.plus_minus_mpg is None or not math.isfinite(ctx.plus_minus_avg)
                or not math.isfinite(ctx.plus_minus_mpg) or ctx.plus_minus_mpg < 0):
            raise ValueError("Plus/minus requires finite PM and nonnegative matching MPG")
        impact_bonus = max(-3, min(10, round(32 * ctx.plus_minus_avg / max(ctx.plus_minus_mpg, 10))))
        _add_many(ratings, list(ALL_ATTRS), impact_bonus)

    # Scoring bonus layered on top of the PM adjustment
    pts = ctx.points_avg
    if pts > 20:
        _add_shares(ratings, 6, _SCORING_SHARES)
    elif pts > 15:
        _add_shares(ratings, 4, _SCORING_SHARES)
    elif pts > 10:
        _add_shares(ratings, 2, _SCORING_SHARES)


def apply_relative_impact_scaling(ratings: Ratings, ctx: PlayerContext) -> None:
    """Apply capped RPM, proportionally weighted by positive positional OVR coefficients."""
    if ctx.relative_plus_minus is None:
        return
    if not math.isfinite(ctx.relative_plus_minus):
        raise ValueError("Relative plus/minus requires a finite RPM")
    if __package__:
        from .overall_model import load_model
    else:
        from overall_model import load_model
    model = load_model()
    if model is None:
        raise ValueError("Relative plus/minus requires the fitted Overall model")
    position = ctx.position if ctx.position in _POSITION_BASELINES else "SG"
    weights = model["positions"][position]["weights"]
    maximum = max(weights)
    if maximum <= 0 or not all(math.isfinite(w) for w in weights):
        raise ValueError("Relative plus/minus requires finite OVR weights with a positive maximum")
    bonus = max(-1, min(7, round(ctx.relative_plus_minus)))
    _add_shares(ratings, bonus, {
        attr: max(0, weight) / maximum
        for attr, weight in zip(model["attributes"], weights)
    })


# ---------------------------------------------------------------------------
# Step 3 – Stat modifiers (per-stat targeted deltas)
# ---------------------------------------------------------------------------
# Each rule maps a scraper stat threshold to the attributes it most directly
# reflects.  Rules are intentionally split by threshold level so the magnitude
# of the bonus is proportional to the stat, not binary.
#
# Note on fg3_pct: we guard with games >= 5 to ignore single-game outliers
# (e.g. a player who hit one three in game 1 and never played again → 100%).

_MIN_GAMES_FOR_PCT_STATS = 5

def apply_stat_modifiers(ratings: Ratings, ctx: PlayerContext) -> None:
    """
    Step 3: Apply targeted attribute adjustments based on individual season stats.
    Each block is self-contained; add new stat → attribute mappings here.
    """
    g = ctx.games

    # ---- Three-point shooting ----
    if g >= _MIN_GAMES_FOR_PCT_STATS:
        if ctx.fg3_pct > 40:
            _add(ratings, "3pt Shot", 12)
            _floor(ratings, "3pt Shot", 80)
        elif ctx.fg3_pct > 35:
            _add(ratings, "3pt Shot", 7)
            _floor(ratings, "3pt Shot", 70)
        elif ctx.fg3_pct > 28:
            _floor(ratings, "3pt Shot", 60)
            _ceil(ratings, "3pt Shot", 67)
        elif ctx.fg3_pct < 22 and ctx.fg3_pct > 0:
            _add(ratings, "3pt Shot", -5)
            _ceil(ratings, "3pt Shot", 60)

    # ---- Playmaking / assists (passing + half of the ball handling) ----
    _PLAYMAKING = {"Passing": 1, "Ball Handling": 1 / 2}
    if ctx.assists_avg > 7:
        _add_shares(ratings, 12, _PLAYMAKING)
        _floor(ratings, "Passing", 70)
    elif ctx.assists_avg > 5:
        _add_shares(ratings, 7, _PLAYMAKING)
    elif ctx.assists_avg > 3:
        _add_shares(ratings, 3, _PLAYMAKING)

    # ---- Offensive rebounding (and hustle) ----
    _OREB = ["Offensive Rebound", "Durability"]
    if ctx.rebounds_off_avg > 3:
        _add_many(ratings, _OREB, 10)
        _floor(ratings, "Offensive Rebound", 70)
    elif ctx.rebounds_off_avg > 2:
        _add_many(ratings, _OREB, 6)
    elif ctx.rebounds_off_avg > 1:
        _add_many(ratings, _OREB, 3)

    # ---- Defensive rebounding (and help defence) ----
    _DREB = {"Defensive Rebound": 1, "Defensive Awareness": 1 / 3}
    if ctx.rebounds_def_avg > 7:
        _add_shares(ratings, 10, _DREB)
        _floor(ratings, "Defensive Rebound", 75)
    elif ctx.rebounds_def_avg > 4:
        _add_shares(ratings, 5, _DREB)
        _floor(ratings, "Defensive Rebound", 70)
    elif ctx.rebounds_def_avg > 2:
        _add_shares(ratings, 2, _DREB)
        _ceil(ratings, "Defensive Rebound", 69)

    # ---- Steals (and perimeter defence) ----
    _STEALS = {"Steal": 1, "Defensive Awareness": 1 / 3}
    if ctx.steals_avg > 2:
        _add_shares(ratings, 12, _STEALS)
        _floor(ratings, "Steal", 80)
    elif ctx.steals_avg > 1.5:
        _add_shares(ratings, 7, _STEALS)
        _floor(ratings, "Steal", 76)
    elif ctx.steals_avg > 1:
        _add_shares(ratings, 3, _STEALS)
        _floor(ratings, "Steal", 71)

    # ---- Blocks (and interior defence) ----
    _BLOCKS = ["Block", "Post Defense"]
    if ctx.blocks_avg > 2:
        _add_many(ratings, _BLOCKS, 12)
        _floor(ratings, "Block", 80)
    elif ctx.blocks_avg > 1.5:
        _add_many(ratings, _BLOCKS, 7)
        _floor(ratings, "Block", 76)
    elif ctx.blocks_avg > 1:
        _add_many(ratings, _BLOCKS, 4)
        _floor(ratings, "Block", 71)

    # ---- Field goal percentage (general interior/finishing ability) ----
    if g >= _MIN_GAMES_FOR_PCT_STATS:
        _FINISHING = {"Close Shot": 1, "Layup": 1, "Post Offense": 1 / 3}
        if ctx.fg_pct > 60:
            _add_shares(ratings, 10, _FINISHING)
        elif ctx.fg_pct > 55:
            _add_shares(ratings, 6, _FINISHING)
        elif ctx.fg_pct > 50:
            _add_shares(ratings, 3, _FINISHING)

    # ---- Free throw percentage ----
    if g >= _MIN_GAMES_FOR_PCT_STATS:
        if ctx.ft_pct > 85:
            _add(ratings, "Free Throws", 8)
            _floor(ratings, "Free Throws", 85)
        elif ctx.ft_pct > 75:
            _add(ratings, "Free Throws", 5)
            _floor(ratings, "Free Throws", 75)
        elif ctx.ft_pct > 65:
            _add(ratings, "Free Throws", 2)
            _floor(ratings, "Free Throws", 65)
            _ceil(ratings, "Free Throws", 69)
        if ctx.ft_pct < 65:
            _ceil(ratings, "Free Throws", 60)

    # ---- Assist-to-turnover ratio (ball security + decision-making) ----
    _DECISIONS = {"Ball Handling": 1, "Passing": 1 / 3}
    if ctx.ast_to_ratio > 3.0:
        _add_shares(ratings, 8, _DECISIONS)
    elif ctx.ast_to_ratio > 2.0:
        _add_shares(ratings, 4, _DECISIONS)

    # ---- High turnover rate (penalises inconsistent ball handlers) ----
    _TURNOVERS = {"Ball Handling": 1 / 2, "Offensive Awareness": 1 / 3}
    if ctx.turnovers_avg > 3.0:
        _add_shares(ratings, -5, _TURNOVERS)
    elif ctx.turnovers_avg > 2.0:
        _add_shares(ratings, -2, _TURNOVERS)


# ---------------------------------------------------------------------------
# Step 4 – Physical modifiers (height + weight)
# ---------------------------------------------------------------------------
# These encode the physical archetypes the game already uses internally.
# Tall heavy players become post anchors; small light guards become quick
# perimeter threats.  Adjustments are relative deltas, not overrides.
# 2K5 has no strength / vertical attribute: size shows up in post defence, rebounding, blocks and dunks.

def apply_physical_modifiers(ratings: Ratings, ctx: PlayerContext) -> None:
    """
    Step 4: Adjust athleticism and physical attributes based on height and weight.
    Works in two independent sub-passes (height then weight) so both contribute.
    """
    h = ctx.height_cm
    w = ctx.weight_kg

    # ---- Height ----
    if h >= 215:
        _add_many(ratings, ["Block", "Offensive Rebound", "Defensive Rebound"], 8)
        _add(ratings, "Post Defense", 6)
        _add(ratings, "Dunk", 3)
        _add(ratings, "Speed", -6)
        _add(ratings, "Ball Handling", -3)
        _floor(ratings, "Block", 85)
        _floor(ratings, "Offensive Rebound", 75)
        _floor(ratings, "Defensive Rebound", 80)
        _floor(ratings, "Dunk", 76)
        _ceil(ratings, "Speed", 67)
    elif h >= 210:
        _add_many(ratings, ["Block", "Offensive Rebound", "Defensive Rebound"], 5)
        _add(ratings, "Post Defense", 4)
        _add(ratings, "Dunk", 2)
        _add(ratings, "Speed", -4)
        _floor(ratings, "Block", 80)
        _floor(ratings, "Offensive Rebound", 70)
        _floor(ratings, "Defensive Rebound", 75)
        _floor(ratings, "Dunk", 75)
        _ceil(ratings, "Speed", 72)
    elif h >= 205:
        _add_many(ratings, ["Block", "Defensive Rebound"], 3)
        _add(ratings, "Post Defense", 2)
        _floor(ratings, "Block", 77)
        _floor(ratings, "Offensive Rebound", 68)
        _floor(ratings, "Defensive Rebound", 73)
        _floor(ratings, "Dunk", 73)
        _ceil(ratings, "Speed", 77)
    elif h >= 200:
        _floor(ratings, "Dunk", 66)
    elif h >= 193:
        _add(ratings, "Speed", 2)
        _add(ratings, "Ball Handling", 2)
    elif h >= 185:
        _add(ratings, "Speed", 4)
        _add(ratings, "Ball Handling", 4)
        _add(ratings, "Layup", 3)
        _add(ratings, "Dunk", -2)
        _add_many(ratings, ["Block", "Post Defense"], -4)
        _ceil(ratings, "Offensive Rebound", 73)
        _ceil(ratings, "Defensive Rebound", 78)
        _ceil(ratings, "Dunk", 72)
    else:  # < 185 – true small
        _add(ratings, "Speed", 6)
        _add(ratings, "Ball Handling", 5)
        _add_many(ratings, ["Layup", "Steal"], 4)
        _add(ratings, "Dunk", -3)
        _add_many(ratings, ["Block", "Post Defense"], -6)
        _ceil(ratings, "Offensive Rebound", 70)
        _ceil(ratings, "Defensive Rebound", 75)
        _ceil(ratings, "Dunk", 69)

    # ---- Weight ----
    if w >= 115:
        _add(ratings, "Post Defense", 8)
        _floor(ratings, "Offensive Rebound", 70)
        _floor(ratings, "Defensive Rebound", 80)
        _floor(ratings, "Post Defense", 80)
        _add(ratings, "Speed", -6)
        _ceil(ratings, "Speed", 80)
    elif w >= 105:
        _add(ratings, "Post Defense", 5)
        _add(ratings, "Speed", -3)
        _floor(ratings, "Offensive Rebound", 65)
        _floor(ratings, "Defensive Rebound", 70)
    elif w >= 95:
        _add(ratings, "Post Defense", 2)
    elif w >= 85:
        pass  # neutral range
    elif w >= 75:
        _add(ratings, "Speed", 2)
    else:  # < 75 – very light
        _add(ratings, "Speed", 4)


# ---------------------------------------------------------------------------
# Step 5 – Age modifiers (career arc)
# ---------------------------------------------------------------------------
# Young players: more raw athleticism, more inconsistency.
# Prime-age players: no adjustment (the baseline is calibrated for this range).
# Veterans: less athleticism, but better feel for the game and mental attributes.

_MENTAL = {"Offensive Awareness": 1, "Defensive Awareness": 2 / 3, "Passing": 1 / 3}

def apply_age_modifiers(ratings: Ratings, ctx: PlayerContext) -> None:
    """
    Step 5: Encode the basketball career arc.
      < 22  – raw athlete, poor decision-making
      22–29 – prime range (no adjustment)
      30–34 – slight decline in burst, gains in IQ and consistency
      35+   – clear athletic decline, hard-earned wisdom attributes
    """
    age = ctx.age

    if age < 22:
        _add(ratings, "Speed", 4)
        _add(ratings, "Dunk", 2)
        _add_shares(ratings, -6, _MENTAL)

    elif age <= 29:
        pass  # prime – no adjustment

    elif age <= 34:
        _add_many(ratings, ["Speed", "Stamina"], -3)
        _add_shares(ratings, 5, _MENTAL)

    else:  # 35+
        _add(ratings, "Speed", -7)
        _add(ratings, "Stamina", -11)
        _add_shares(ratings, 8, _MENTAL)
        _ceil(ratings, "Speed", 75)


# ---------------------------------------------------------------------------
# Step 6 – Positional floors (guarantee playability)
# ---------------------------------------------------------------------------
# Applied last so earlier steps cannot accidentally push an essential attribute
# below a usable level.  _floor() only raises, never lowers.

_UNIVERSAL_FLOOR = 50      # absolute minimum for any attribute
_UNIVERSAL_SPECIAL: dict[str, int] = {
    "Free Throws": 50,
    "Durability":  55,
    "Stamina":     65,
}

_POSITIONAL_FLOORS: dict[str, dict[str, int]] = {
    "PG": {
        "Ball Handling": 66,
        "Passing":       60,
        "Speed":         67,
    },
    "SG": {
        "3pt Shot":      60,
        "Midrange Shot": 60,
        "Ball Handling": 55,
        "Speed":         63,
    },
    "SF": {
        "Defensive Awareness": 57,
        "Speed":               60,
        "Midrange Shot":       65,
    },
    "PF": {
        "Post Defense":      64,
        "Offensive Rebound": 65,
        "Defensive Rebound": 63,
        "Dunk":              62,
    },
    "C": {
        "Post Defense":      65,
        "Offensive Rebound": 65,
        "Defensive Rebound": 68,
        "Dunk":              60,
        "Block":             66,
    },
}

def apply_positional_floors(ratings: Ratings, ctx: PlayerContext) -> None:
    """
    Step 6: Guarantee no player is "unplayable" at their position.
    Raises attributes that fell below positional minimums; never lowers anything.
    """
    # Universal absolute floor for every attribute
    for attr in ALL_ATTRS:
        _floor(ratings, attr, _UNIVERSAL_FLOOR)

    # Universal special floors
    for attr, minimum in _UNIVERSAL_SPECIAL.items():
        _floor(ratings, attr, minimum)

    # Position-specific floors
    for attr, minimum in _POSITIONAL_FLOORS.get(ctx.position, {}).items():
        _floor(ratings, attr, minimum)


# ---------------------------------------------------------------------------
# Pipeline declaration
# ---------------------------------------------------------------------------
# Ordered list of (label, function) pairs.  The label is used for debug
# logging only — it is never parsed or evaluated by build_ratings().
# To disable a step: comment out its tuple.
# To add a new step: append a new (label, fn) tuple and write the function.

PIPELINE: list[tuple[str, ModifierFn]] = [
    ("1_position_baseline",   apply_position_baseline),
    ("2_impact_scaling",      apply_impact_scaling),
    ("2b_relative_impact_scaling", apply_relative_impact_scaling),
    ("3_stat_modifiers",      apply_stat_modifiers),
    ("4_physical_modifiers",  apply_physical_modifiers),
    ("5_age_modifiers",       apply_age_modifiers),
    ("6_positional_floors",   apply_positional_floors),
]


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def league_defense_averages(players: list[dict]) -> tuple[float, float]:
    eligible = {p["proa_id"]: p for p in players
                if p.get("games", 0) > 0 and p.get("minutes_total_sec", 0) > 0}
    if not eligible:
        return 0.0, 0.0
    return (sum(p.get("steals_avg", 0.0) for p in eligible.values()) / len(eligible),
            sum(p.get("blocks_avg", 0.0) for p in eligible.values()) / len(eligible))


def player_context(player: dict, *, year: int | None = None,
                   defense_averages: tuple[float, float] = (0.0, 0.0),
                   relative_plus_minus: float | None = None) -> PlayerContext:
    fields = ("games", "minutes_total_sec", "points_avg", "assists_avg", "rebounds_avg",
              "rebounds_off_avg", "rebounds_def_avg", "steals_avg", "blocks_avg",
              "turnovers_avg", "fg_pct", "fg3_pct", "ft_pct", "fga_avg")
    return PlayerContext(
        position=player.get("position") or "PG", birth_year=player.get("birth_year") or 1995,
        height_m=player.get("height_m") or 1.90, weight_kg=player.get("weight_kg") or 85.0,
        **{key: player.get(key) or 0 for key in fields},
        fouls_per_min=player.get("fouls_per_min"), rating_year=year,
        plus_minus_avg=player.get("plus_minus_avg"), plus_minus_mpg=player.get("plus_minus_mpg"),
        relative_plus_minus=relative_plus_minus,
        league_steals_avg=defense_averages[0], league_blocks_avg=defense_averages[1])


def hidden_ratings(ctx: PlayerContext, speed: int) -> Ratings:
    played = ctx.games > 0 and ctx.mpg > 0
    if played and ctx.fouls_per_min is None:
        warnings.warn("Recorded minutes but no foul totals: Fouls per Min defaults to 60",
                      RuntimeWarning, stacklevel=2)
    offense, defense = 50, 50
    if played:
        if ctx.fga_avg > 0:
            offense = (99 if ctx.fg_pct >= 55 and ctx.turnovers_avg <= 1 else
                       75 if ctx.fg_pct >= 50 or ctx.turnovers_avg <= 1.5 else 50)
        steals = ctx.steals_avg > ctx.league_steals_avg
        blocks = ctx.blocks_avg > ctx.league_blocks_avg
        defense = 99 if steals and blocks else 75 if steals or blocks else 50
    return {
        "Dunk Range": 10,
        "Standing Dunk": (99 if ctx.position == "C" and ctx.height_cm > 210 else
                          50 if ctx.position in ("PF", "C") else 0),
        "Offense Clutch": offense,
        "Shoot or Pass": (round(99 - 49 * min(ctx.assists_avg / (0.75 * ctx.fga_avg), 1))
                          if played and ctx.fga_avg > 0 else 75),
        "Defense Clutch": defense,
        "Emotion": random.randint(0, 5),
        "Fouls per Min": (round(20 + 79 * min(max(ctx.fouls_per_min, 0) / 0.20, 1))
                          if played and ctx.fouls_per_min is not None else 60),
        "Consistency": 75 if played and ctx.age >= 25 and ctx.mpg >= 20 else 50,
        "Fastbreak": max(50, min(99, speed)),
    }


def apply_quality_balance(ratings: Ratings, ctx: PlayerContext) -> None:
    """Shift real visible attributes, not the OVR predictor or displayed formula."""
    if __package__:
        from .overall_data import player_extras
        from .overall_model import predict_overall
    else:
        from overall_data import player_extras
        from overall_model import predict_overall
    position = ctx.position if ctx.position in _POSITION_BASELINES else "SG"

    def overall(values: Ratings) -> float:
        value = predict_overall(position, values, ctx.height_m, ctx.weight_kg,
                                player_extras(values, values))
        if value is None or not math.isfinite(value):
            raise ValueError("Rating balance requires a finite fitted Overall prediction")
        return value

    original = overall(ratings)
    # Fixed league calibration: widen the lower/middle tiers, soften the elite
    # tail, and leave high OVR earned by statistics rather than a player quota.
    target = 80.25 + 1.8 * (original - 86)
    if target > 88:
        target = 88 + .1 * (target - 88)
    if ctx.age < 22:
        target = max(74, min(target, 75 + max(0, ctx.mpg - 5)))
    best, best_error = None, (float("inf"), float("inf"))
    # Integer attribute offsets preserve specialists and avoid rounding/clamp
    # errors from assuming OVR changes one-for-one with attribute points.
    for offset in range(-25, 26):
        candidate = ratings.copy()
        _add_many(candidate, list(ALL_ATTRS), offset)
        apply_positional_floors(candidate, ctx)
        candidate["Fastbreak"] = max(50, min(99, candidate["Speed"]))
        predicted = overall(candidate)
        if ctx.age < 22 and ctx.mpg <= 5 and not 69.5 <= predicted < 75.5:
            continue
        error = (abs(predicted - target), abs(offset))
        if error < best_error:
            best, best_error = candidate, error
    if best is None:
        raise ValueError("Cannot balance developmental ratings within the positional floors")
    ratings.update(best)


def build_ratings(ctx: PlayerContext, *, debug: bool = False) -> Ratings:
    """
    Run the full attribute pipeline for one player and return a Ratings dict.

    Args:
        ctx:   Scraped player data wrapped in a PlayerContext.
        debug: If True, prints the ratings after each pipeline step.

    Returns:
        Visible ALL_ATTRS ratings in [25, 99], plus HIDDEN_ATTRS in their field-specific ranges.
    """
    ratings = _blank_ratings()

    for label, fn in PIPELINE:
        fn(ratings, ctx)
        if debug:
            _print_debug_snapshot(label, ratings)

    ratings.update(hidden_ratings(ctx, ratings["Speed"]))
    apply_quality_balance(ratings, ctx)
    if debug:
        _print_debug_snapshot("7_quality_balance", {name: ratings[name] for name in ALL_ATTRS})
        _print_debug_snapshot("hidden attributes", {name: ratings[name] for name in HIDDEN_ATTRS})
    return ratings


def _print_debug_snapshot(label: str, ratings: Ratings) -> None:
    print(f"\n--- After {label} ---")
    for attr, value in ratings.items():
        print(f"  {attr:<28} {value:>3}")


# ---------------------------------------------------------------------------
# Quick self-test / demo (python scripts/proa_attr_model.py)
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    demo_players = [
        ("Elite PG starter",
         PlayerContext(position="PG", birth_year=1998, height_m=1.88, weight_kg=80,
                       games=30, minutes_total_sec=30*28*60,
                       points_avg=18.0, assists_avg=8.0, rebounds_avg=3.5,
                       steals_avg=1.8, fg3_pct=38.0, ft_pct=82.0, turnovers_avg=1.8)),
        ("Bench C (young)",
         PlayerContext(position="C", birth_year=2003, height_m=2.12, weight_kg=108,
                       games=20, minutes_total_sec=20*12*60,
                       points_avg=5.0, blocks_avg=1.6, rebounds_off_avg=2.2,
                       rebounds_def_avg=4.0, fg_pct=55.0)),
        ("Veteran SF",
         PlayerContext(position="SF", birth_year=1988, height_m=1.98, weight_kg=97,
                       games=25, minutes_total_sec=25*22*60,
                       points_avg=11.0, assists_avg=2.5, fg3_pct=36.0,
                       steals_avg=1.1, ft_pct=78.0)),
    ]

    for name, ctx in demo_players:
        r = build_ratings(ctx)
        ovr = round(sum(r[attr] for attr in ALL_ATTRS) / len(ALL_ATTRS))
        low = min(r.values())
        high = max(r.values())
        print(f"\n{'='*60}")
        print(f"  {name}  (pos={ctx.position}, age={ctx.age}, mpg={ctx.mpg:.1f})")
        print(f"  avg OVR={ovr}  min={low}  max={high}")
        for attr in (*ALL_ATTRS, *HIDDEN_ATTRS):
            print(f"    {attr:<28} {r[attr]:>3}")
