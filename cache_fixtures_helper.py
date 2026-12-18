from __future__ import annotations

import re

_HEADER_RE = re.compile(r"^[A-Z0-9&.'()\-/ ]{2,}:\s+.+$")
_TIME_GLUE_RE = re.compile(r"^(\d{1,2}:\d{2})([A-Za-z])")
_STATUS_PREFIX_RE = re.compile(r"^(Postponed|Cancelled|Canceled|Abandoned|Awarded|Walkover)\s*(.+)$", re.I)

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
    lines = [re.sub(r"\s+", " ", ln.replace("\u00a0", " ")).strip() for ln in (raw_text or "").splitlines()]
    lines = [ln for ln in lines if ln]

    # Trim leading chrome until the first competition header.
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

        # Normalize competition headers.
        if _HEADER_RE.match(ln) and " - " not in ln:
            ln = re.sub(r"\s+Standings$", "", ln, flags=re.I).strip()
            cleaned.append(ln)
            continue

        # Normalize fixture lines: "17:00Colombe - Orlando  -  "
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
