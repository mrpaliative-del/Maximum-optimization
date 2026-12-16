import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List, Optional, Tuple
import urllib.error
import urllib.request

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
LEDGER_PATH = os.getenv("LEDGER_PATH", "daily_ledger.json")
LEDGER_URL = os.getenv("LEDGER_URL", "").strip()
FIXTURES_JSON = os.getenv("FIXTURES_JSON", "verified_fixtures.json").strip()

EXCLUDED_COMP_TOKENS = (
    "cup",
    "pokalen",
    "trophy",
    "play off",
    "play-off",
    "playoff",
    "friendly",
    "friendlies",
    "u19",
    "u21",
    "u22",
    "u23",
    "women",
    " w ",
)


@dataclass
class MatchLogEntry:
  score: str
  is_home: bool
  competition: str
  season: str
  completed: bool = True


@dataclass
class TeamAuditInput:
  name: str
  league: str
  season: str
  rank: int
  total_league_games: int
  venue_league_games: int
  reported_gf_avg: Optional[float]
  reported_ga_avg: Optional[float]
  match_logs: List[MatchLogEntry] = field(default_factory=list)
  source_url: str = ""
  fetched_at_utc: str = ""


@dataclass
class FixtureInput:
  kickoff_utc: str
  league: str
  season: str
  home: TeamAuditInput
  away: TeamAuditInput
  odds_1: Optional[float] = None
  odds_x: Optional[float] = None
  odds_2: Optional[float] = None
  stage2_approved: bool = True
  stage2_note: str = ""


def parse_scoreline(score: str) -> Optional[Tuple[int, int]]:
  m = re.match(r"^\s*(\d+)\s*[-:]\s*(\d+)\s*$", str(score or ""))
  if not m:
    return None
  return int(m.group(1)), int(m.group(2))


def reconcile_team_logs(
    team: TeamAuditInput, expect_home: bool, current_season: str
) -> Tuple[bool, str, str, float, float, int]:
  if not team.source_url.strip() or not team.fetched_at_utc.strip():
    return (
        False,
        "REJECT — UNVERIFIED DATA (missing source URL or UTC timestamp)",
        "",
        0.0,
        0.0,
        0,
    )

  if team.rank < 1 or team.total_league_games < 5:
    return (
        False,
        "REJECT — INSUFFICIENT SAMPLE SIZE (Rule 1: <5 league games)",
        "",
        0.0,
        0.0,
        0,
    )

  for g in team.match_logs:
    if g.season != current_season:
      return (
          False,
          "REJECT — ZERO BLENDING VIOLATION (previous season detected)",
          "",
          0.0,
          0.0,
          0,
      )
    if g.competition.lower() != team.league.lower():
      return (
          False,
          "REJECT — ZERO BLENDING VIOLATION (non-league/different competition)",
          "",
          0.0,
          0.0,
          0,
      )

  if team.total_league_games >= 10:
    if team.venue_league_games >= 5:
      basis_label = (
          "VENUE-SPECIFIC — home games only (Tier 3)"
          if expect_home
          else "VENUE-SPECIFIC — away games only (Tier 3)"
      )
      eligible = [
          g
          for g in team.match_logs
          if g.completed
          and g.season == current_season
          and g.competition.lower() == team.league.lower()
          and g.is_home == expect_home
      ]
    else:
      basis_label = "FALLBACK TO OVERALL (<5 venue matches)"
      eligible = [
          g
          for g in team.match_logs
          if g.completed
          and g.season == current_season
          and g.competition.lower() == team.league.lower()
      ][:10]
  else:
    basis_label = "OVERALL (Tier 2)"
    eligible = [
        g
        for g in team.match_logs
        if g.completed
        and g.season == current_season
        and g.competition.lower() == team.league.lower()
    ][:10]

  if len(eligible) < 5:
    return (
        False,
        f"REJECT — INSUFFICIENT VERIFIED LOGS ({len(eligible)}/5 valid scorelines)",
        basis_label,
        0.0,
        0.0,
        len(eligible),
    )

  gf_total, ga_total = 0, 0
  for g in eligible:
    parsed = parse_scoreline(g.score)
    if not parsed:
      return (
          False,
          f"REJECT — UNVERIFIED DATA (malformed scoreline '{g.score}')",
          basis_label,
          0.0,
          0.0,
          len(eligible),
      )
    gf_total += parsed[0]
    ga_total += parsed[1]

  calc_gf = round(gf_total / len(eligible), 2)
  calc_ga = round(ga_total / len(eligible), 2)

  if (
      team.reported_gf_avg is not None
      and abs(calc_gf - team.reported_gf_avg) > 0.02
  ):
    return (
        False,
        (
            f"REJECT — LOG MISMATCH (reported GF {team.reported_gf_avg:.2f} !="
            f" log GF {calc_gf:.2f})"
        ),
        basis_label,
        calc_gf,
        calc_ga,
        len(eligible),
    )
  if (
      team.reported_ga_avg is not None
      and abs(calc_ga - team.reported_ga_avg) > 0.02
  ):
    return (
        False,
        (
            f"REJECT — LOG MISMATCH (reported GA {team.reported_ga_avg:.2f} !="
            f" log GA {calc_ga:.2f})"
        ),
        basis_label,
        calc_gf,
        calc_ga,
        len(eligible),
    )

  return True, "OK", basis_label, calc_gf, calc_ga, len(eligible)


def evaluate_fixture_v21(fx: FixtureInput) -> dict:
  league_low = f" {fx.league.lower()} "
  if any(tok in league_low for tok in EXCLUDED_COMP_TOKENS):
    return {
        "status": "REJECT",
        "reason": "Excluded non-standard/cup/youth/playoff competition",
    }

  if (
      fx.home.league.lower() != fx.league.lower()
      or fx.away.league.lower() != fx.league.lower()
  ):
    return {
        "status": "REJECT",
        "reason": "REJECT — UNVERIFIED DATA (division mismatch)",
    }

  h_ok, h_msg, h_basis, h_gf, h_ga, h_n = reconcile_team_logs(
      fx.home, True, fx.season
  )
  if not h_ok:
    return {"status": "REJECT", "reason": f"Home team: {h_msg}"}

  a_ok, a_msg, a_basis, a_gf, a_ga, a_n = reconcile_team_logs(
      fx.away, False, fx.season
  )
  if not a_ok:
    return {"status": "REJECT", "reason": f"Away team: {a_msg}"}

  home_checks = {
      "fav_gf": h_gf >= 1.80,
      "und_ga": a_ga >= 2.50,
      "fav_ga": h_ga <= 1.50,
      "und_gf": a_gf <= 1.50,
      "fav_top5": 1 <= fx.home.rank <= 5,
      "fav_above": fx.home.rank < fx.away.rank,
  }

  away_checks = {
      "fav_gf": a_gf >= 1.80,
      "und_ga": h_ga >= 2.50,
      "fav_ga": a_ga <= 1.50,
      "und_gf": h_gf <= 1.50,
      "fav_top5": 1 <= fx.away.rank <= 5,
      "fav_above": fx.away.rank < fx.home.rank,
  }

  if all(home_checks.values()):
    side = "Home"
    fav_name = fx.home.name
    fav_gf, fav_ga, fav_rank = h_gf, h_ga, fx.home.rank
    und_gf, und_ga, und_rank = a_gf, a_ga, fx.away.rank
    odds = fx.odds_1
  elif all(away_checks.values()):
    side = "Away"
    fav_name = fx.away.name
    fav_gf, fav_ga, fav_rank = a_gf, a_ga, fx.away.rank
    und_gf, und_ga, und_rank = h_gf, h_ga, fx.home.rank
    odds = fx.odds_2
  else:
    return {
        "status": "REJECT",
        "reason": "Failed Stage 1 Hard Thresholds (Home & Away Favorite)",
    }

  if not fx.stage2_approved:
    return {
        "status": "REJECT",
        "reason": f"Failed Stage 2 Validation: {fx.stage2_note}",
    }

  over25 = (fav_gf + und_ga) / 2.0 >= 2.65 and fav_gf >= 2.10 and und_ga >= 2.70
  market = f"{side} Win + Over 2.5" if over25 else f"{side} Win"
  margin_score = (
      (fav_gf - 1.80) + (und_ga - 2.50) + (1.50 - fav_ga) + (1.50 - und_gf)
  )
  confidence = min(94, max(76, round(76 + margin_score * 6)))
  bet_type = (
      "BANKER" if (confidence >= 84 and h_n >= 8 and a_n >= 8) else "SECONDARY"
  )

  return {
      "status": "PASS",
      "match": f"{fx.home.name} vs {fx.away.name}",
      "league": fx.league,
      "side": side,
      "fav_name": fav_name,
      "market": market,
      "confidence": confidence,
      "odds": f"{odds:.2f}" if isinstance(odds, (int, float)) else "Unverified",
      "bet_type": bet_type,
      "h_games": fx.home.total_league_games,
      "a_games": fx.away.total_league_games,
      "h_basis": h_basis,
      "a_basis": a_basis,
      "fav_gf": fav_gf,
      "und_ga": und_ga,
      "fav_ga": fav_ga,
      "und_gf": und_gf,
      "fav_rank": fav_rank,
      "und_rank": und_rank,
      "rank_score": margin_score,
  }


def format_telegram_report(
    date_str: str, qualified: List[dict], rejected_count: int
) -> str:
  if not qualified:
    return (
        f"📊 STRICT v2.1 SCANNER ({date_str})\n"
        f"Audited: {rejected_count} fixtures | Qualified: 0\n"
        f"❌ NO BET DAY"
    )

  blocks = [
      f"🏆 STRICT v2.1 DAILY SELECTIONS ({date_str}) — {len(qualified)}/3 MAX"
      f" (Filtered out: {rejected_count})"
  ]
  for q in qualified:
    blocks.append(
        f"\nMatch: {q['match']}\n"
        f"League / Division: {q['league']}\n"
        f"Favorite: {q['side']} ({q['fav_name']})\n"
        f"Market Selection: {q['market']}\n"
        f"Confidence: {q['confidence']}%\n"
        f"Odds: {q['odds']}\n"
        f"Bet Type: {q['bet_type']}\n"
        f"Games played: Home {q['h_games']} | Away {q['a_games']}\n"
        f"Basis: Home [{q['h_basis']}] | Away [{q['a_basis']}]\n"
        f"Fav GF: {q['fav_gf']:.2f} >= 1.8 ✅ | Und GA: {q['und_ga']:.2f} >="
        f" 2.5 ✅\n"
        f"Fav GA: {q['fav_ga']:.2f} <= 1.5 ✅ | Und GF: {q['und_gf']:.2f} <="
        f" 1.5 ✅\n"
        f"Fav Pos: #{q['fav_rank']} (Top 5 ✅) | Above Opp: YES ✅"
        f" (#{q['fav_rank']} vs #{q['und_rank']})\n"
        f"RESULT: PASS"
    )
  return "\n".join(blocks)


def send_telegram(text: str) -> None:
  if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
    print(text)
    return
  url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
  payload = json.dumps({"chat_id": TELEGRAM_CHAT_ID, "text": text}).encode(
      "utf-8"
  )
  req = urllib.request.Request(
      url, data=payload, headers={"Content-Type": "application/json"}
  )
  with urllib.request.urlopen(req, timeout=15) as resp:
    resp.read()


def _load_json_from_source(source: str, default):
  if not source:
    return default
  if source.startswith(("http://", "https://")):
    try:
      with urllib.request.urlopen(source, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
      return default
  if os.path.exists(source):
    try:
      with open(source, "r", encoding="utf-8") as f:
        return json.load(f)
    except json.JSONDecodeError:
      return default
  return default


def _save_ledger_atomic(ledger_path: str, ledger: dict) -> None:
  parent = os.path.dirname(os.path.abspath(ledger_path))
  os.makedirs(parent, exist_ok=True)
  tmp_path = f"{ledger_path}.tmp"
  with open(tmp_path, "w", encoding="utf-8") as f:
    json.dump(ledger, f, indent=2)
  os.replace(tmp_path, ledger_path)


def run_daily_pipeline(fixtures: List[FixtureInput]) -> None:
  today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
  ledger = _load_json_from_source(LEDGER_PATH, {})
  if not isinstance(ledger, dict):
    ledger = {}

  if not ledger and LEDGER_URL:
    remote_ledger = _load_json_from_source(LEDGER_URL, {})
    if isinstance(remote_ledger, dict):
      ledger = remote_ledger

  seen_keys = set(ledger.get(today, {}).get("seen", []))
  passed = []
  rejected = 0

  for fx in fixtures:
    key = hashlib.sha256(
        f"{today}|{fx.league}|{fx.home.name}|{fx.away.name}".encode()
    ).hexdigest()[:16]
    if key in seen_keys:
      continue
    seen_keys.add(key)
    res = evaluate_fixture_v21(fx)
    if res["status"] == "PASS":
      passed.append(res)
    else:
      rejected += 1

  passed.sort(key=lambda x: x["rank_score"], reverse=True)
  final_picks = passed[:3]

  ledger[today] = {
      "seen": sorted(seen_keys),
      "qualified_count": len(final_picks),
      "updated_at_utc": datetime.now(timezone.utc).isoformat(),
  }
  _save_ledger_atomic(LEDGER_PATH, ledger)

  report = format_telegram_report(today, final_picks, rejected)
  send_telegram(report)


def _build_fixtures_from_items(raw_items: list) -> List[FixtureInput]:
  loaded_fixtures = []
  for item in raw_items:
    home_raw = item["home"]
    away_raw = item["away"]
    home = TeamAuditInput(
        name=home_raw["name"],
        league=item["league"],
        season=item["season"],
        rank=home_raw["rank"],
        total_league_games=home_raw["total_league_games"],
        venue_league_games=home_raw["venue_league_games"],
        reported_gf_avg=home_raw.get("reported_gf_avg"),
        reported_ga_avg=home_raw.get("reported_ga_avg"),
        match_logs=[MatchLogEntry(**m) for m in home_raw.get("match_logs", [])],
        source_url=home_raw.get("source_url", ""),
        fetched_at_utc=home_raw.get("fetched_at_utc", ""),
    )
    away = TeamAuditInput(
        name=away_raw["name"],
        league=item["league"],
        season=item["season"],
        rank=away_raw["rank"],
        total_league_games=away_raw["total_league_games"],
        venue_league_games=away_raw["venue_league_games"],
        reported_gf_avg=away_raw.get("reported_gf_avg"),
        reported_ga_avg=away_raw.get("reported_ga_avg"),
        match_logs=[MatchLogEntry(**m) for m in away_raw.get("match_logs", [])],
        source_url=away_raw.get("source_url", ""),
        fetched_at_utc=away_raw.get("fetched_at_utc", ""),
    )
    loaded_fixtures.append(
        FixtureInput(
            kickoff_utc=item["kickoff_utc"],
            league=item["league"],
            season=item["season"],
            home=home,
            away=away,
            odds_1=item.get("odds_1"),
            odds_x=item.get("odds_x"),
            odds_2=item.get("odds_2"),
            stage2_approved=item.get("stage2_approved", True),
            stage2_note=item.get("stage2_note", ""),
        )
    )
  return loaded_fixtures


if __name__ == "__main__":
  raw_items = _load_json_from_source(FIXTURES_JSON, None)
  if isinstance(raw_items, list):
    run_daily_pipeline(_build_fixtures_from_items(raw_items))
  else:
    send_telegram(
        "📊 STRICT v2.1 SCANNER: No verified_fixtures.json feed supplied.\n❌ NO"
        " BET DAY"
    )
