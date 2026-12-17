from dataclasses import dataclass
from typing import List, Optional

MIN_ODDS = 1.25
MIN_EV = 0.02
MAX_DAILY_PICKS = 3
MIN_GAMES_PLAYED = 5

FOOTBALL_FAV_GF_MIN = 1.8
FOOTBALL_DOG_GA_MAX_INVERSE = 2.5
FOOTBALL_FAV_GA_MAX = 1.5
FOOTBALL_DOG_GF_MAX = 1.5

TWO_WAY_SPORTS = {"tennis", "basketball"}


@dataclass
class FixtureRecord:
    side_a: str
    side_b: str
    sport: str = "football"
    fav_side: Optional[str] = None
    odds: Optional[List[float]] = None
    gp_a: Optional[int] = None
    gp_b: Optional[int] = None
    basis_a: Optional[str] = None
    basis_b: Optional[str] = None
    fav_gf: Optional[float] = None
    fav_ga: Optional[float] = None
    dog_gf: Optional[float] = None
    dog_ga: Optional[float] = None
    fav_pos: Optional[int] = None
    dog_pos: Optional[int] = None
    top5: Optional[bool] = None
    above: Optional[bool] = None
    player_verified: Optional[bool] = None
    player_veto: Optional[bool] = None
    player_note: str = ""
    player_strength: Optional[float] = None
    fav_strength: Optional[float] = None
    dog_strength: Optional[float] = None
    min_player_strength: Optional[float] = None
    player_available: Optional[bool] = None
    fav_available: Optional[bool] = None
    dog_available: Optional[bool] = None
    availability_verified: Optional[bool] = None
    est_prob: Optional[float] = None


def is_two_way_sport(sport: Optional[str]) -> bool:
    return (sport or "").strip().lower() in TWO_WAY_SPORTS


def validate_v21(fixture: FixtureRecord) -> List[str]:
    reasons: List[str] = []
    sport = (fixture.sport or "").strip().lower()
    fav = (fixture.fav_side or "").strip().lower()
    two_way = is_two_way_sport(sport)

    valid_favs = {"a", "b", "home", "away"} if two_way else {"home", "away"}
    if fav not in valid_favs:
        reasons.append("UNVERIFIED_FAVORITE")

    if fixture.gp_a is None or fixture.gp_b is None or fixture.gp_a < MIN_GAMES_PLAYED or fixture.gp_b < MIN_GAMES_PLAYED:
        reasons.append("RULE_1_INSUFFICIENT_SAMPLE")

    valid_bases = {"overall", "venue", "surface", "fallback"}
    if (fixture.basis_a or "").lower() not in valid_bases or (fixture.basis_b or "").lower() not in valid_bases:
        reasons.append("UNVERIFIED_BASIS")

    if sport == "football":
        required_nums = [
            fixture.fav_gf,
            fixture.fav_ga,
            fixture.dog_gf,
            fixture.dog_ga,
            fixture.fav_pos,
            fixture.dog_pos,
        ]
        if any(v is None for v in required_nums):
            reasons.append("ZERO_PLACEHOLDERS_VIOLATION")
        if fixture.top5 is not True or fixture.above is not True:
            reasons.append("UNVERIFIED_TABLE_GATE")
        if fixture.fav_gf is not None and fixture.fav_gf < FOOTBALL_FAV_GF_MIN:
            reasons.append(f"FAV_GF_BELOW_{FOOTBALL_FAV_GF_MIN}")
        if fixture.dog_ga is not None and fixture.dog_ga < FOOTBALL_DOG_GA_MAX_INVERSE:
            reasons.append(f"DOG_GA_BELOW_{FOOTBALL_DOG_GA_MAX_INVERSE}")
        if fixture.fav_ga is not None and fixture.fav_ga > FOOTBALL_FAV_GA_MAX:
            reasons.append(f"FAV_GA_ABOVE_{FOOTBALL_FAV_GA_MAX}")
        if fixture.dog_gf is not None and fixture.dog_gf > FOOTBALL_DOG_GF_MAX:
            reasons.append(f"DOG_GF_ABOVE_{FOOTBALL_DOG_GF_MAX}")
        if fixture.fav_pos is not None and not (1 <= fixture.fav_pos <= 5):
            reasons.append("FAV_POS_NOT_TOP5")
        if fixture.fav_pos is not None and fixture.dog_pos is not None and not (fixture.fav_pos < fixture.dog_pos):
            reasons.append("FAV_NOT_ABOVE_OPP")

    if fixture.player_verified is not True:
        reasons.append("PLAYER_STRENGTH_UNVERIFIED")
    if fixture.player_veto is True:
        reasons.append("PLAYER_VETO_TRIGGERED")
    if fixture.player_verified is True and fixture.player_veto is None:
        reasons.append("PLAYER_VETO_STATUS_MISSING")

    # Individual player strength rule (hard minimum floor + head-to-head edge)
    eff_strength = fixture.fav_strength if fixture.fav_strength is not None else fixture.player_strength
    if fixture.min_player_strength is not None:
        if eff_strength is None:
            reasons.append("PLAYER_STRENGTH_MISSING")
        elif eff_strength < fixture.min_player_strength:
            reasons.append(f"PLAYER_STRENGTH_BELOW_{fixture.min_player_strength}")
    elif eff_strength is not None and eff_strength < 0.0:
        reasons.append("INVALID_PLAYER_STRENGTH")

    if (
        fixture.fav_strength is not None
        and fixture.dog_strength is not None
        and fixture.fav_strength < fixture.dog_strength
    ):
        reasons.append(f"PLAYER_STRENGTH_FAV_BELOW_DOG ({fixture.fav_strength} < {fixture.dog_strength})")

    # Individual player availability rule
    if fixture.availability_verified is False:
        reasons.append("PLAYER_AVAILABILITY_UNVERIFIED")
    if fixture.player_available is False:
        reasons.append("PLAYER_UNAVAILABLE")
    if fixture.fav_available is False:
        reasons.append("FAV_PLAYER_UNAVAILABLE")

    return reasons


def evaluate_price_and_ev(fixture: FixtureRecord) -> dict:
    odds = fixture.odds or []
    sport = (fixture.sport or "football").strip().lower()
    two_way = is_two_way_sport(sport)
    is_fav_a = (fixture.fav_side or "").strip().lower() in {"home", "a"}

    if two_way:
        selected_odd = (
            odds[0] if (is_fav_a and len(odds) > 0)
            else (odds[1] if len(odds) > 1 else (odds[2] if len(odds) > 2 else None))
        )
    else:
        selected_odd = odds[0] if (is_fav_a and len(odds) > 0) else (odds[2] if len(odds) > 2 else None)

    if selected_odd is None or selected_odd <= 1.0:
        return {"qualified": False, "reason": "INVALID_SELECTED_ODDS", "selected_odd": selected_odd}

    p = fixture.est_prob
    if p is None or not (0.0 < p < 1.0):
        return {"qualified": False, "reason": "MISSING_VERIFIED_EST_PROB", "selected_odd": selected_odd}

    implied_prob = 1.0 / selected_odd
    ev = (p * selected_odd) - 1.0

    if selected_odd < MIN_ODDS:
        return {
            "qualified": False,
            "reason": f"BELOW_MIN_ODDS ({selected_odd:.2f} < {MIN_ODDS:.2f})",
            "selected_odd": selected_odd,
            "implied_prob": implied_prob,
            "ev": ev,
        }

    if ev < MIN_EV:
        return {
            "qualified": False,
            "reason": f"INSUFFICIENT_EV ({ev:+.2%} < {MIN_EV:+.2%})",
            "selected_odd": selected_odd,
            "implied_prob": implied_prob,
            "ev": ev,
        }

    return {
        "qualified": True,
        "reason": "PASS_PRICE_AND_EV",
        "selected_odd": selected_odd,
        "implied_prob": implied_prob,
        "ev": ev,
    }
