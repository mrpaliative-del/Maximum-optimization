from __future__ import annotations

import re
from typing import Any

from standings_cache import StandingsFolderCache


def parse_flashscore_fixtures(raw_text: str, date_label: str) -> dict[str, Any]:
    """Parse pasted Flashscore-style fixture text into competition/kickoff buckets."""
    competitions: dict[str, dict[str, Any]] = {}
    current_comp = "GENERAL"
    fixture_count = 0

    lines = [ln.strip() for ln in (raw_text or "").splitlines() if ln.strip()]
    kickoff_re = re.compile(r"^(\d{1,2}:\d{2})\s+(.+?)\s+-\s+(.+?)$")

    for line in lines:
        if ":" in line and " - " not in line and not re.match(r"^\d{1,2}:\d{2}", line):
            current_comp = line
            competitions.setdefault(
                current_comp,
                {"competition": current_comp, "fixture_count": 0, "by_kickoff": {}},
            )
            continue

        match = kickoff_re.match(line)
        if match:
            kickoff, home, away = match.groups()
            bucket = competitions.setdefault(
                current_comp,
                {"competition": current_comp, "fixture_count": 0, "by_kickoff": {}},
            )
            bucket["by_kickoff"].setdefault(kickoff, []).append(
                {
                    "kickoff": kickoff,
                    "home": home.strip(),
                    "away": away.strip(),
                    "status": "scheduled",
                }
            )
            bucket["fixture_count"] += 1
            fixture_count += 1

    return {
        "date": date_label,
        "competition_count": len(competitions),
        "fixture_count": fixture_count,
        "competitions": competitions,
    }


def save_fixtures_to_cache(
    cache: StandingsFolderCache,
    raw_text: str,
    date_label: str,
    key_prefix: str = "fixtures",
) -> tuple[str, dict[str, Any]]:
    normalized_date = re.sub(r"[^0-9A-Za-z]+", "_", date_label.strip()).strip("_")
    cache_key = f"{key_prefix}_{normalized_date}"
    parsed = parse_flashscore_fixtures(raw_text=raw_text, date_label=date_label)
    cache.put_entry(cache_key, {"fixtures": parsed, "raw": None})
    return cache_key, parsed
