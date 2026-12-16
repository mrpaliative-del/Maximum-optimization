import json
import os
import urllib.error
import urllib.request

from build_feeds import build_football_feeds

SPORTSDB_LEAGUES = [
    {"id": "4328", "name": "ENGLAND: Premier League"},
    {"id": "4329", "name": "ENGLAND: Championship"},
    {"id": "4331", "name": "GERMANY: Bundesliga"},
    {"id": "4332", "name": "ITALY: Serie A"},
    {"id": "4334", "name": "FRANCE: Ligue 1"},
    {"id": "4335", "name": "SPAIN: LaLiga"},
    {"id": "4337", "name": "NETHERLANDS: Eredivisie"},
    {"id": "4344", "name": "PORTUGAL: Liga Portugal"},
    {"id": "4346", "name": "SCOTLAND: Premiership"},
    {"id": "4396", "name": "ENGLAND: League One"},
    {"id": "4397", "name": "ENGLAND: League Two"},
    {"id": "4480", "name": "ENGLAND: National League"},
    {"id": "4714", "name": "GERMANY: 2. Bundesliga"},
    {"id": "4715", "name": "GERMANY: 3. Liga"},
    {"id": "4401", "name": "ITALY: Serie B"},
    {"id": "4698", "name": "SPAIN: LaLiga2"},
    {"id": "4685", "name": "JAPAN: J1 League"},
    {"id": "4671", "name": "CROATIA: HNL"},
]


def _to_int(val, default=0):
  if val is None or val == "":
    return default
  try:
    return int(float(val))
  except (TypeError, ValueError):
    return default


def fetch_sportsdb_standings(season="2026-2027", leagues=None):
  target_leagues = leagues or SPORTSDB_LEAGUES
  deduped = {}

  for league in target_leagues:
    league_id = league["id"]
    url = f"https://www.thesportsdb.com/api/v1/json/3/lookuptable.php?l={league_id}&s={season}"
    try:
      req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
      with urllib.request.urlopen(req, timeout=15) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
      continue

    table_rows = payload.get("table") or []
    for row in table_rows:
      team_name = str(row.get("strTeam") or "").strip()
      if not team_name:
        continue

      gf = _to_int(row.get("intGoalsFor"), 0)
      ga = _to_int(row.get("intGoalsAgainst"), 0)
      raw_gd = row.get("intGoalDifference")
      gd = _to_int(raw_gd, gf - ga) if raw_gd not in (None, "") else (gf - ga)
      gp = _to_int(row.get("intPlayed"), 0)
      pts = _to_int(row.get("intPoints"), 0)
      pos = _to_int(row.get("intRank"), 0)

      norm_key = " ".join(team_name.lower().split())
      deduped[norm_key] = {
          "team": team_name,
          "gd": gd,
          "gp": gp,
          "pts": pts,
          "pos": pos,
      }

  return sorted(deduped.values(), key=lambda x: x["team"].lower())


if __name__ == "__main__":
  out_dir = os.getenv("FEED_OUT_DIR", "feeds")
  season = os.getenv("STANDINGS_SEASON", "2026-2027")
  rows = fetch_sportsdb_standings(season=season)
  json_path, txt_path = build_football_feeds(rows, out_dir=out_dir)
  print(f"Exported {len(rows)} football teams -> {json_path} and {txt_path}")
