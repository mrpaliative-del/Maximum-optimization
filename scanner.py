import json
from pathlib import Path
from typing import List
from rules_v2_1 import FixtureRecord, MAX_DAILY_PICKS, evaluate_price_and_ev, validate_v21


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
    summary = scan_fixtures([], alerted)
    print(json.dumps(summary, indent=2))
