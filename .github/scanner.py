import json
import os
from pathlib import Path
from typing import List
from rules_v2_1 import FixtureRecord, MAX_DAILY_PICKS, evaluate_price_and_ev, validate_v21


def load_standings_from_db(sport: str, seasons: List[str] = None) -> dict:
    db_url = (os.getenv("DATABASE_URL") or "").strip()
    if not db_url:
        return {}
    try:
        from post_game_standings import load_reusable_standings
        preferred = seasons or [
            s.strip()
            for s in os.getenv("STANDINGS_SEASONS", "2026-2027,2026,2025-2026").split(",")
            if s.strip()
        ]
        return load_reusable_standings(sport=sport, preferred_seasons=preferred, database_url=db_url)
    except Exception as exc:
        print(f"[WARN] Standings DB lookup skipped for {sport}: {exc}")
        return {}


def scan_fixtures(fixtures: List[FixtureRecord], alerted_ids: set) -> dict:
    qualified = []
    rejected = []

    for item in fixtures:
        fixture_id = f"{item.sport}:{item.side_a}:{item.side_b}".lower()
        if fixture_id in alerted_ids:
            rejected.append({"fixture": f"{item.side_a} vs {item.side_b}", "reason": "ALREADY_ALERTED"})
            continue

        reasons = validate_v21(item)
        if reasons:
            rejected.append({"fixture": f"{item.side_a} vs {item.side_b}", "reason": "; ".join(reasons)})
            continue

        price_res = evaluate_price_and_ev(item)
        if not price_res["qualified"]:
            rejected.append({"fixture": f"{item.side_a} vs {item.side_b}", "reason": price_res["reason"]})
            continue

        if len(qualified) >= MAX_DAILY_PICKS:
            rejected.append({"fixture": f"{item.side_a} vs {item.side_b}", "reason": "DAILY_CAP_REACHED"})
            continue

        qualified.append({
            "fixture": f"{item.side_a} vs {item.side_b}",
            "sport": item.sport,
            "odds": price_res["selected_odd"],
            "ev": round(price_res["ev"], 4),
            "player_note": item.player_note,
        })

    return {
        "status": "NO_BET_DAY" if not qualified else "QUALIFIED",
        "count": len(qualified),
        "max_daily_picks": MAX_DAILY_PICKS,
        "qualified": qualified,
        "rejected": rejected,
    }


def load_ledger(path: str = "daily_ledger.json") -> set:
    ledger_path = Path(path)
    if not ledger_path.exists():
        return set()
    data = json.loads(ledger_path.read_text(encoding="utf-8"))
    return set(data.get("alerted_ids", []))


if __name__ == "__main__":
    alerted = load_ledger()
    fb_standings = load_standings_from_db("football")
    bb_standings = load_standings_from_db("basketball")
    tn_standings = load_standings_from_db("tennis")
    summary = scan_fixtures([], alerted)
    summary["cached_standings"] = {
        "football": len(fb_standings),
        "basketball": len(bb_standings),
        "tennis": len(tn_standings),
    }
    print(json.dumps(summary, indent=2))
