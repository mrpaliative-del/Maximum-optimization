import json
from pathlib import Path
import re
from typing import List, Optional, Tuple
from rules_v2_1 import FixtureRecord, MAX_DAILY_PICKS, evaluate_price_and_ev, validate_v21


_NOISE_PREFIX_RES = [
    re.compile(r"^m\.flashscore\.", re.IGNORECASE),
    re.compile(r"^football\s*\|\s*basketball", re.IGNORECASE),
    re.compile(r"^today\s*\|\s*yesterday", re.IGNORECASE),
    re.compile(r"^all games\s*\|\s*live", re.IGNORECASE),
    re.compile(r"^refresh now$", re.IGNORECASE),
    re.compile(r"^football\s*»", re.IGNORECASE),
    re.compile(r"^advertisement$", re.IGNORECASE),
    re.compile(r"^bet on football", re.IGNORECASE),
    re.compile(r"^odds provided by", re.IGNORECASE),
    re.compile(r"^top$", re.IGNORECASE),
    re.compile(r"^gamble responsibly", re.IGNORECASE),
    re.compile(r"^copyright\s*©", re.IGNORECASE),
]

_BLOCKED_STATUS_RE = re.compile(
    r"\b(postponed|postp\.?|canc\.?|cancelled|abandoned|awarded|ft|ht|pen\.?|aet)\b",
    re.IGNORECASE,
)
_LIVE_MINUTE_RE = re.compile(r"(?:^|\s)\d{1,3}(?:\+\d{1,2})?'(?=\s|[A-Z]|$)")
_SCORE_BEFORE_ODDS_RE = re.compile(r"\s+\d+\s*-\s*\d+\s*\[")
_KICKOFF_RE = re.compile(r"^\d{1,2}:\d{2}")
_KICKOFF_PREFIX_RE = re.compile(r"^\d{1,2}:\d{2}\s*")
_ODDS_BLOCK_RE = re.compile(r"\[([^\]]+)\]")


def clean_flashscore_lines(raw_text: str) -> List[str]:
    """
    Filter raw m.Flashscore.com.ng text down to upcoming kickoff lines with
    complete numeric odds > 1.0, dropping headers, chrome, live/finished/
    postponed matches, and missing/blank odds.
    """
    cleaned_lines: List[str] = []

    for raw_line in str(raw_text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if any(rx.search(line) for rx in _NOISE_PREFIX_RES):
            continue
        if not _KICKOFF_RE.match(line):
            continue

        odds_match = _ODDS_BLOCK_RE.search(line)
        if not odds_match:
            continue

        if _BLOCKED_STATUS_RE.search(line):
            continue
        if _LIVE_MINUTE_RE.search(line):
            continue
        if _SCORE_BEFORE_ODDS_RE.search(line):
            continue

        parts = [p.strip() for p in odds_match.group(1).split("|")]
        if len(parts) < 2:
            continue

        valid_odds = True
        for part in parts:
            if not part or part in {"-", "—"}:
                valid_odds = False
                break
            try:
                val = float(part)
            except ValueError:
                valid_odds = False
                break
            if not (val > 1.0):
                valid_odds = False
                break

        if valid_odds:
            cleaned_lines.append(line)

    return cleaned_lines


def _parse_int(val: Optional[str]) -> Optional[int]:
    if val is None:
        return None
    s = val.strip()
    if not s:
        return None
    try:
        return int(s)
    except ValueError:
        try:
            f = float(s)
            return int(f) if f.is_integer() else None
        except ValueError:
            return None


def _parse_float(val: Optional[str]) -> Optional[float]:
    if val is None:
        return None
    s = val.strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _parse_bool(val: Optional[str]) -> Optional[bool]:
    if val is None:
        return None
    s = val.strip().lower()
    if s in {"1", "true", "yes", "y"}:
        return True
    if s in {"0", "false", "no", "n"}:
        return False
    return None


def _parse_int_pair(val: Optional[str]) -> Tuple[Optional[int], Optional[int]]:
    if not val:
        return None, None
    parts = [p.strip() for p in val.split(",")]
    a = _parse_int(parts[0]) if len(parts) > 0 else None
    b = _parse_int(parts[1]) if len(parts) > 1 else None
    return a, b


def _parse_str_pair(val: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    if not val:
        return None, None
    parts = [p.strip().lower() for p in val.split(",")]
    a = parts[0] if len(parts) > 0 and parts[0] else None
    b = parts[1] if len(parts) > 1 and parts[1] else None
    return a, b


def parse_fixture_metadata(line: str) -> dict:
    """
    Extract fixture matchup, odds, and pipe-delimited key=value metadata tags
    appearing after the [...] odds block on a cleaned fixture line.
    Missing or invalid values remain None (no placeholders).
    """
    text = (line or "").strip()
    odds_match = _ODDS_BLOCK_RE.search(text)
    if not odds_match:
        return {"error": "MISSING_ODDS_BLOCK", "raw": text}

    odds = []
    for raw_odd in odds_match.group(1).split("|"):
        parsed_odd = _parse_float(raw_odd)
        if parsed_odd is not None:
            odds.append(parsed_odd)

    before_odds = _KICKOFF_PREFIX_RE.sub("", text[: odds_match.start()]).strip()
    before_odds = re.sub(r"-\s*$", "", before_odds).strip()
    team_parts = re.split(r"\s+-\s+", before_odds)
    if len(team_parts) < 2:
        return {"error": "MALFORMED_TEAMS", "raw": text}

    side_a = team_parts[0].strip()
    side_b = " - ".join(team_parts[1:]).strip()

    after_odds = text[odds_match.end() :]
    meta: dict[str, str] = {}
    for seg in after_odds.split("|"):
        clean_seg = seg.strip()
        if not clean_seg or "=" not in clean_seg:
            continue
        key, val = clean_seg.split("=", 1)
        clean_key = key.strip().lower()
        if clean_key:
            meta[clean_key] = val.strip()

    gp_a, gp_b = _parse_int_pair(meta.get("gp"))
    basis_a, basis_b = _parse_str_pair(meta.get("basis"))
    pos_a, pos_b = _parse_int_pair(meta.get("pos"))

    fav_raw = (meta.get("fav") or "").lower()
    fav_side = fav_raw if fav_raw in {"home", "away", "a", "b"} else None

    return {
        "raw": text,
        "side_a": side_a,
        "side_b": side_b,
        "odds": odds,
        "sport": (meta.get("sport") or "football").lower(),
        "fav_side": fav_side,
        "gp_a": gp_a,
        "gp_b": gp_b,
        "basis_a": basis_a,
        "basis_b": basis_b,
        "pos_a": pos_a,
        "pos_b": pos_b,
        "fav_gf": _parse_float(meta.get("fav_gf")),
        "fav_ga": _parse_float(meta.get("fav_ga")),
        "dog_gf": _parse_float(meta.get("dog_gf")),
        "dog_ga": _parse_float(meta.get("dog_ga")),
        "top5": _parse_bool(meta.get("top5")),
        "above": _parse_bool(meta.get("above")),
        "player_verified": _parse_bool(meta.get("player_verified")),
        "player_veto": _parse_bool(meta.get("player_veto")),
        "player_note": meta.get("player_note") or "",
        "est_prob": _parse_float(meta.get("est_prob")),
    }


def _build_record_from_parsed(parsed: dict) -> FixtureRecord:
    return FixtureRecord(
        side_a=parsed["side_a"],
        side_b=parsed["side_b"],
        sport=parsed["sport"],
        fav_side=parsed["fav_side"],
        odds=parsed["odds"],
        gp_a=parsed["gp_a"],
        gp_b=parsed["gp_b"],
        basis_a=parsed["basis_a"],
        basis_b=parsed["basis_b"],
        fav_gf=parsed["fav_gf"],
        fav_ga=parsed["fav_ga"],
        dog_gf=parsed["dog_gf"],
        dog_ga=parsed["dog_ga"],
        fav_pos=parsed["pos_a"],
        dog_pos=parsed["pos_b"],
        top5=parsed["top5"],
        above=parsed["above"],
        player_verified=parsed["player_verified"],
        player_veto=parsed["player_veto"],
        player_note=parsed["player_note"],
        est_prob=parsed["est_prob"],
    )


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
            "fixture_id": fixture_id,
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


def run_v21_text_scan(raw_text: str, alerted_ids: set) -> dict:
    clean_lines = clean_flashscore_lines(raw_text)
    records: List[FixtureRecord] = []
    parse_errors: List[dict] = []

    for line in clean_lines:
        parsed = parse_fixture_metadata(line)
        if "error" in parsed:
            parse_errors.append({"fixture": line, "reason": parsed["error"]})
            continue
        records.append(_build_record_from_parsed(parsed))

    summary = scan_fixtures(records, alerted_ids)
    summary["cleaned_line_count"] = len(clean_lines)
    summary["rejected"] = parse_errors + summary["rejected"]
    return summary


def load_ledger(path: str = "daily_ledger.json") -> set:
    ledger_path = Path(path)
    if not ledger_path.exists():
        return set()
    data = json.loads(ledger_path.read_text(encoding="utf-8"))
    return set(data.get("alerted_ids", []))


def save_ledger(alerted_ids: set, path: str = "daily_ledger.json") -> None:
    ledger_path = Path(path)
    payload = {
        "alerted_ids": sorted(alerted_ids),
        "daily_cap": MAX_DAILY_PICKS,
    }
    ledger_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    alerted = load_ledger()
    summary = scan_fixtures([], alerted)
    print(json.dumps(summary, indent=2))
