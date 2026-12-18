from __future__ import annotations

import re
from typing import Any

_HEADER_RE = re.compile(r"^[A-Z0-9&.'()\-/ ]{2,}:\s+.+$")
_TIME_GLUE_RE = re.compile(r"^(\d{1,2}:\d{2})([A-Za-z])")
_STATUS_PREFIX_RE = re.compile(
    r"^(Postponed|Cancelled|Canceled|Abandoned|Awarded|Walkover)\s*(.+)$",
    re.I,
)

_STOP_MARKERS = (
    "bet on football from your mobile",
    "m.flashscore.",
    "copyright ©",
    "discover more",
    "gamble responsibly",
)

_NOISE_EXACT = {
    "refresh now",
    "advertisement",
    "top",
    "live football scores",
    "sports live scores",
    "sports betting offers",
    "football league standings",
    "serie a news",
    "bundesliga match results",
    "liga alef updates",
    "track live scores",
    "join leagues",
    "german football leagues",
}


def trim_flashscore_text(raw_text: str) -> str:
    lines = [
        re.sub(r"\s+", " ", ln.replace("\u00a0", " ")).strip()
        for ln in (raw_text or "").splitlines()
    ]
    lines = [ln for ln in lines if ln]

    start_idx = 0
    for i, ln in enumerate(lines):
        if _HEADER_RE.match(ln) and " | " not in ln and "»" not in ln:
            start_idx = i
            break
    lines = lines[start_idx:]

    cleaned: list[str] = []
    for ln in lines:
        low = ln.lower()
        if any(marker in low for marker in _STOP_MARKERS):
            break
        if low in _NOISE_EXACT or " | " in ln or "»" in ln or low.startswith("football »"):
            continue

        if _HEADER_RE.match(ln) and " - " not in ln:
            ln = re.sub(r"\s+Standings$", "", ln, flags=re.I).strip()
            cleaned.append(ln)
            continue

        ln = _TIME_GLUE_RE.sub(r"\1 \2", ln)
        ln = re.sub(r"(?:\s*-\s*)+$", "", ln).strip()

        m = re.match(r"^(\d{1,2}:\d{2})\s+(.*)$", ln)
        if m:
            kickoff, rest = m.group(1), m.group(2).strip()
            status_m = _STATUS_PREFIX_RE.match(rest)
            if status_m:
                status_tag = status_m.group(1).upper()
                rest = status_m.group(2).strip()
                ln = f"{kickoff} [{status_tag}] {rest}"
            else:
                ln = f"{kickoff} {rest}"

        cleaned.append(ln)

    return "\n".join(cleaned)


def parse_trimmed_fixtures(trimmed_text: str) -> dict[str, Any]:
    competitions: dict[str, list[dict[str, Any]]] = {}
    current_comp = "UNCATEGORIZED"
    fixture_count = 0

    for ln in trimmed_text.splitlines():
        if _HEADER_RE.match(ln) and " - " not in ln:
            current_comp = ln
            competitions.setdefault(current_comp, [])
            continue

        m = re.match(r"^(\d{1,2}:\d{2})\s+(?:\[([A-Z]+)\]\s+)?(.+?)\s+-\s+(.+)$", ln)
        if m:
            kickoff, status_tag, home, away = m.groups()
            competitions.setdefault(current_comp, []).append(
                {
                    "kickoff": kickoff,
                    "status": (status_tag or "scheduled").lower(),
                    "home": home.strip(),
                    "away": away.strip(),
                }
            )
            fixture_count += 1

    return {
        "competition_count": len(competitions),
        "fixture_count": fixture_count,
        "competitions": competitions,
    }


def save_fixtures_to_cache(
    store: Any,
    raw_text: str,
    date_label: str,
    key_prefix: str = "fixtures",
) -> tuple[str, dict[str, Any]]:
    trimmed = trim_flashscore_text(raw_text)
    parsed = parse_trimmed_fixtures(trimmed)
    safe_date = re.sub(r"[^0-9A-Za-z]+", "_", (date_label or "").strip()).strip("_")
    cache_key = f"{key_prefix}_{safe_date}" if safe_date else key_prefix

    payload = {
        "date_label": date_label,
        "trimmed_text": trimmed,
        **parsed,
    }

    if hasattr(store, "put"):
        store.put(cache_key, payload)
    elif hasattr(store, "set"):
        store.set(cache_key, payload)
    elif hasattr(store, "save_json"):
        store.save_json(cache_key, payload)
    else:
        raise AttributeError("StandingsFolderCache is missing a put/set/save_json method")

    return cache_key, parsed
