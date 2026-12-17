import json
import os
import re
import time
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

EXTRA_SPORTSDB_LEAGUES = []

SUPPLEMENTAL_STANDINGS = [
    # 2026-27 ASEAN Club Championship - Group B
    {"team": "Johor DT", "gd": 13, "gp": 3, "pts": 9, "pos": 1},
    {"team": "Persib Bandung", "gd": 5, "gp": 3, "pts": 6, "pos": 2},
    {"team": "Cong An Ha Noi", "gd": -1, "gp": 3, "pts": 4, "pos": 3},
    {"team": "Svay Rieng", "gd": -3, "gp": 3, "pts": 4, "pos": 4},
    {"team": "Lion City", "gd": 2, "gp": 2, "pts": 3, "pos": 5},
    {"team": "Port FC", "gd": -5, "gp": 2, "pts": 0, "pos": 6},
    {"team": "Shan Utd", "gd": -11, "gp": 2, "pts": 0, "pos": 7},
    # 2026-27 ASEAN Club Championship - Group A
    {"team": "Tampines Rovers", "gd": 1, "gp": 3, "pts": 5, "pos": 1},
    {"team": "Ho Chi Minh", "gd": 1, "gp": 3, "pts": 5, "pos": 2},
    {"team": "Kuching City FC", "gd": 4, "gp": 2, "pts": 4, "pos": 3},
    {"team": "Ratchaburi", "gd": 1, "gp": 3, "pts": 4, "pos": 4},
    {"team": "Borneo", "gd": -3, "gp": 3, "pts": 4, "pos": 5},
    {"team": "Buriram", "gd": -1, "gp": 2, "pts": 1, "pos": 6},
    {"team": "Manila Digger", "gd": -3, "gp": 2, "pts": 0, "pos": 7},
    # 2026-27 Azerbaijan Premier League
    {"team": "Neftchi Baku", "gd": 21, "gp": 15, "pts": 36, "pos": 1},
    {"team": "Turan Tovuz", "gd": 8, "gp": 15, "pts": 31, "pos": 2},
    {"team": "Sabah FC", "gd": 23, "gp": 14, "pts": 31, "pos": 3},
    {"team": "Qarabag", "gd": 11, "gp": 14, "pts": 29, "pos": 4},
    {"team": "Shamakhi", "gd": -1, "gp": 15, "pts": 20, "pos": 5},
    {"team": "Zira", "gd": -3, "gp": 15, "pts": 20, "pos": 6},
    {"team": "Kapaz", "gd": -3, "gp": 14, "pts": 18, "pos": 7},
    {"team": "Gabala", "gd": -10, "gp": 15, "pts": 17, "pos": 8},
    {"team": "Sumqayit", "gd": -5, "gp": 14, "pts": 13, "pos": 9},
    {"team": "Imisli FK", "gd": -10, "gp": 15, "pts": 12, "pos": 10},
    {"team": "Safa Baku", "gd": -14, "gp": 15, "pts": 9, "pos": 11},
    {"team": "Araz", "gd": -17, "gp": 15, "pts": 5, "pos": 12},
    # 2026-27 Saudi Pro League
    {"team": "Al Hilal", "gd": 28, "gp": 14, "pts": 37, "pos": 1},
    {"team": "Al Qadsiah", "gd": 27, "gp": 16, "pts": 37, "pos": 2},
    {"team": "Al Nassr", "gd": 18, "gp": 15, "pts": 37, "pos": 3},
    {"team": "Al Ahli", "gd": 16, "gp": 16, "pts": 34, "pos": 4},
    {"team": "Al Ittihad", "gd": 11, "gp": 14, "pts": 29, "pos": 5},
    {"team": "NEOM SC", "gd": 5, "gp": 15, "pts": 23, "pos": 6},
    {"team": "Al Ettifaq", "gd": -3, "gp": 16, "pts": 22, "pos": 7},
    {"team": "Al Shabab", "gd": 6, "gp": 14, "pts": 20, "pos": 8},
    {"team": "Al Kholood", "gd": -6, "gp": 15, "pts": 20, "pos": 9},
    {"team": "Al Draih", "gd": -6, "gp": 15, "pts": 17, "pos": 10},
    {"team": "Al Khaleej", "gd": -8, "gp": 15, "pts": 16, "pos": 11},
    {"team": "Al Fayha", "gd": -4, "gp": 15, "pts": 15, "pos": 12},
    {"team": "Al Faisaly", "gd": -10, "gp": 15, "pts": 14, "pos": 13},
    {"team": "Al Hazm", "gd": -9, "gp": 16, "pts": 13, "pos": 14},
    {"team": "Al Riyadh", "gd": -19, "gp": 14, "pts": 13, "pos": 15},
    {"team": "Al Taawoun", "gd": -15, "gp": 15, "pts": 9, "pos": 16},
    {"team": "Al Fateh", "gd": -17, "gp": 15, "pts": 9, "pos": 17},
    {"team": "Abha", "gd": -14, "gp": 15, "pts": 5, "pos": 18},
    # 2026-27 Uganda Premier League
    {"team": "BUL FC", "gd": 16, "gp": 15, "pts": 37, "pos": 1},
    {"team": "NEC FC", "gd": 16, "gp": 15, "pts": 33, "pos": 2},
    {"team": "SC Villa", "gd": 16, "gp": 15, "pts": 31, "pos": 3},
    {"team": "Entebbe UPPC", "gd": 9, "gp": 15, "pts": 26, "pos": 4},
    {"team": "KCCA FC", "gd": 9, "gp": 14, "pts": 25, "pos": 5},
    {"team": "Vipers FC", "gd": 16, "gp": 15, "pts": 25, "pos": 6},
    {"team": "Kitara FC", "gd": 4, "gp": 13, "pts": 23, "pos": 7},
    {"team": "URA FC", "gd": 5, "gp": 14, "pts": 21, "pos": 8},
    {"team": "Express FC", "gd": -2, "gp": 15, "pts": 18, "pos": 9},
    {"team": "Blacks Power", "gd": -7, "gp": 14, "pts": 18, "pos": 10},
    {"team": "UPDF FC", "gd": -1, "gp": 14, "pts": 17, "pos": 11},
    {"team": "Uganda Police", "gd": -6, "gp": 15, "pts": 17, "pos": 12},
    {"team": "Maroons FC", "gd": -4, "gp": 15, "pts": 16, "pos": 13},
    {"team": "Mbarara City", "gd": -8, "gp": 15, "pts": 13, "pos": 14},
    {"team": "Lugazi", "gd": -10, "gp": 15, "pts": 13, "pos": 15},
    {"team": "Ntugasaze", "gd": -22, "gp": 15, "pts": 11, "pos": 16},
    {"team": "Kigezi HomeBoyz", "gd": -16, "gp": 15, "pts": 9, "pos": 17},
    {"team": "Kataka", "gd": -15, "gp": 15, "pts": 8, "pos": 18},
    # 2026-27 Kenyan Premier League (verified rows)
    {"team": "KCB", "gd": 10, "gp": 6, "pts": 18, "pos": 1},
    {"team": "Gor Mahia", "gd": 6, "gp": 6, "pts": 13, "pos": 2},
    {"team": "Kenya Police", "gd": 2, "gp": 6, "pts": 10, "pos": 3},
    {"team": "Tusker", "gd": 5, "gp": 3, "pts": 9, "pos": 4},
    {"team": "APS Bomet", "gd": 3, "gp": 6, "pts": 9, "pos": 5},
]

BLOCKED_LEAGUE_RE = re.compile(
    r"\b(women|wfc|ladies|u17|u18|u19|u20|u21|u23|youth|reserve|friendly|friendlies|cup|trophy|super\s*cup|play-?offs?)\b",
    re.IGNORECASE,
)


def _to_int(val, default=0):
  if val is None or val == "":
    return default
  try:
    return int(float(val))
  except (TypeError, ValueError):
    return default


def _fetch_json(url, timeout=15):
  req = urllib.request.Request(
      url,
      headers={
          "User-Agent": (
              "Mozilla/5.0 (compatible; MultiSportScanner/6.5)"
          )
      },
  )
  with urllib.request.urlopen(req, timeout=timeout) as resp:
    return json.loads(resp.read().decode("utf-8"))


def discover_soccer_leagues(max_leagues=60):
  url = "https://www.thesportsdb.com/api/v1/json/3/all_leagues.php"
  try:
    payload = _fetch_json(url, timeout=15)
  except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
    print("[WARN] Could not fetch all_leagues.php; using configured leagues only")
    return []

  discovered = []
  seen = set()
  for item in payload.get("leagues") or []:
    if str(item.get("strSport") or "").strip().lower() != "soccer":
      continue
    lid = str(item.get("idLeague") or "").strip()
    name = str(item.get("strLeague") or "").strip()
    alt_name = str(item.get("strLeagueAlternate") or "").strip()
    if not lid or not name or lid in seen:
      continue
    label = f"{name} ({alt_name})" if alt_name else name
    if BLOCKED_LEAGUE_RE.search(label):
      continue
    seen.add(lid)
    discovered.append({"id": lid, "name": name})
    if len(discovered) >= max_leagues:
      break

  return discovered


def get_all_sportsdb_leagues(
    extra_leagues=None, discover=False, max_discovered=60
):
  combined = list(SPORTSDB_LEAGUES)
  seen_ids = {item["id"] for item in combined}

  for item in (
      extra_leagues if extra_leagues is not None else EXTRA_SPORTSDB_LEAGUES
  ):
    lid = str(item.get("id", "")).strip()
    if lid and lid not in seen_ids:
      seen_ids.add(lid)
      combined.append({"id": lid, "name": item.get("name", f"LEAGUE {lid}")})

  if discover:
    for item in discover_soccer_leagues(max_leagues=max_discovered):
      if item["id"] not in seen_ids:
        seen_ids.add(item["id"])
        combined.append(item)

  return combined


def _merge_row(deduped, row, overwrite=True):
  team_name = str(row.get("team") or row.get("name") or "").strip()
  if not team_name:
    return
  norm_key = " ".join(team_name.lower().split())
  if not overwrite and norm_key in deduped:
    return
  entry = {
      "team": team_name,
      "gd": _to_int(row.get("gd"), 0),
      "gp": _to_int(row.get("gp"), 0),
      "pts": _to_int(row.get("pts"), 0),
      "pos": _to_int(row.get("pos"), 0),
  }
  if isinstance(row.get("elo"), (int, float)):
    entry["elo"] = row["elo"]
  deduped[norm_key] = entry


def _fetch_table_for_seasons(league_id, league_name, seasons):
  for season in seasons:
    url = f"https://www.thesportsdb.com/api/v1/json/3/lookuptable.php?l={league_id}&s={season}"
    try:
      payload = _fetch_json(url, timeout=15)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
      continue
    rows = payload.get("table") or []
    if rows:
      return rows, season
  return [], seasons[0] if seasons else "2026-2027"


def fetch_sportsdb_standings(
    season="2026-2027",
    fallback_season="2026",
    leagues=None,
    supplemental_rows=None,
    discover=None,
):
  if discover is None:
    discover = os.getenv("DISCOVER_ALL_SOCCER_LEAGUES", "0") == "1"

  target_leagues = (
      leagues
      if leagues is not None
      else get_all_sportsdb_leagues(discover=discover)
  )
  seasons = [s for s in [season, fallback_season] if s]
  deduped = {}

  for idx, league in enumerate(target_leagues):
    league_id = league["id"]
    table_rows, matched_season = _fetch_table_for_seasons(
        league_id, league["name"], seasons
    )
    print(
        f"[INFO] {league['name']} ({league_id}) [{matched_season}]:"
        f" {len(table_rows)} table rows"
    )
    for row in table_rows:
      team_name = str(row.get("strTeam") or "").strip()
      if not team_name:
        continue
      gf = _to_int(row.get("intGoalsFor"), 0)
      ga = _to_int(row.get("intGoalsAgainst"), 0)
      raw_gd = row.get("intGoalDifference")
      gd = _to_int(raw_gd, gf - ga) if raw_gd not in (None, "") else (gf - ga)
      _merge_row(
          deduped,
          {
              "team": team_name,
              "gd": gd,
              "gp": _to_int(row.get("intPlayed"), 0),
              "pts": _to_int(row.get("intPoints"), 0),
              "pos": _to_int(row.get("intRank"), 0),
          },
          overwrite=True,
      )
    if discover and idx < len(target_leagues) - 1:
      time.sleep(0.12)

  extras = (
      supplemental_rows
      if supplemental_rows is not None
      else SUPPLEMENTAL_STANDINGS
  )
  added_extras = 0
  for row in extras:
    team_name = str(row.get("team") or row.get("name") or "").strip()
    if not team_name:
      continue
    norm_key = " ".join(team_name.lower().split())
    if norm_key not in deduped:
      added_extras += 1
    _merge_row(deduped, row, overwrite=True)

  print(
      f"[INFO] Merged {added_extras} supplemental rows ({len(deduped)} total"
      " teams)"
  )
  return sorted(deduped.values(), key=lambda x: x["team"].lower())


if __name__ == "__main__":
  out_dir = os.getenv("FEED_OUT_DIR", "feeds")
  season = os.getenv("STANDINGS_SEASON", "2026-2027")
  fallback_season = os.getenv("FALLBACK_STANDINGS_SEASON", "2026")
  rows = fetch_sportsdb_standings(
      season=season, fallback_season=fallback_season
  )
  json_path, txt_path = build_football_feeds(rows, out_dir=out_dir)
  print(f"Exported {len(rows)} football teams -> {json_path} and {txt_path}")
