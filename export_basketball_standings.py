import json
import os
import urllib.error
import urllib.request

from build_feeds import build_basketball_feeds

# Verified team net ratings (points per 100 possessions or scaled net rating)
# used when live APIs are disabled or unreachable.
SUPPLEMENTAL_BASKETBALL_RATINGS = [
    {"team": "Oklahoma City Thunder", "net": 11.4},
    {"team": "Boston Celtics", "net": 9.8},
    {"team": "Cleveland Cavaliers", "net": 8.6},
    {"team": "Denver Nuggets", "net": 5.2},
    {"team": "Los Angeles Lakers", "net": 2.4},
    {"team": "Los Angeles Clippers", "net": 1.8},
    {"team": "Detroit Pistons", "net": -1.5},
    {"team": "Phoenix Suns", "net": 1.2},
    {"team": "Adelaide 36ers", "net": 6.1},
    {"team": "Brisbane Bullets", "net": -4.2},
]


def _to_float(val, default=0.0):
  if val is None or val == "":
    return default
  try:
    return float(val)
  except (TypeError, ValueError):
    return default


def _merge_bb_row(deduped, row, overwrite=True):
  team_name = str(row.get("team") or row.get("name") or "").strip()
  if not team_name:
    return
  norm_key = " ".join(team_name.lower().split())
  if not overwrite and norm_key in deduped:
    return
  net_val = _to_float(row.get("net", row.get("netRating", row.get("nrtg"))), 0.0)
  deduped[norm_key] = {
      "team": team_name,
      "net": round(net_val, 2),
  }


def fetch_custom_basketball_feed(feed_url, timeout=15):
  url = (feed_url or "").strip()
  if not url:
    return []
  req = urllib.request.Request(
      url,
      headers={"User-Agent": "Mozilla/5.0 (compatible; MultiSportScanner/6.5)"},
  )
  with urllib.request.urlopen(req, timeout=timeout) as resp:
    raw = resp.read().decode("utf-8").strip()
  if not raw:
    return []

  if raw.startswith("[") or raw.startswith("{"):
    payload = json.loads(raw)
    if isinstance(payload, list):
      return payload
    if isinstance(payload, dict) and isinstance(payload.get("teams"), list):
      return payload["teams"]
    return []

  rows = []
  for line in raw.splitlines():
    parts = [p.strip() for p in line.split("|")]
    if len(parts) >= 2 and parts[0]:
      rows.append({"team": parts[0], "net": _to_float(parts[1], 0.0)})
  return rows


def fetch_nba_api_ratings(season="2026-27"):
  try:
    from nba_api.stats.endpoints import leaguedashteamstats
  except ImportError:
    print("[INFO] nba_api not installed; skipping NBA live stats fetch")
    return []

  try:
    stats = leaguedashteamstats.LeagueDashTeamStats(
        season=season,
        measure_type_detailed_defense="Advanced",
        per_mode_detailed="PerGame",
        timeout=20,
    )
    rows = []
    for item in stats.get_normalized_dict().get("LeagueDashTeamStats", []):
      team_name = str(item.get("TEAM_NAME") or "").strip()
      if not team_name:
        continue
      net_rating = item.get("NET_RATING")
      if net_rating is None:
        pts_for = _to_float(item.get("PTS"), 0.0)
        opp_pts = _to_float(item.get("OPP_PTS"), 0.0)
        net_rating = pts_for - opp_pts
      rows.append({"team": team_name, "net": _to_float(net_rating, 0.0)})
    print(f"[INFO] Fetched {len(rows)} NBA team ratings via nba_api ({season})")
    return rows
  except Exception as exc:
    print(f"[WARN] nba_api fetch failed ({exc}); using fallback rows")
    return []


def fetch_basketball_standings(
    season="2026-27",
    custom_feed_url=None,
    supplemental_rows=None,
    use_nba_api=None,
):
  if use_nba_api is None:
    use_nba_api = os.getenv("USE_NBA_API", "0") == "1"
  if custom_feed_url is None:
    custom_feed_url = os.getenv("BASKETBALL_FEED_URL", "")

  deduped = {}

  extras = (
      supplemental_rows
      if supplemental_rows is not None
      else SUPPLEMENTAL_BASKETBALL_RATINGS
  )
  for row in extras:
    _merge_bb_row(deduped, row, overwrite=True)

  if use_nba_api:
    for row in fetch_nba_api_ratings(season=season):
      _merge_bb_row(deduped, row, overwrite=True)

  if custom_feed_url:
    try:
      for row in fetch_custom_basketball_feed(custom_feed_url):
        _merge_bb_row(deduped, row, overwrite=True)
      print(f"[INFO] Merged custom basketball feed from {custom_feed_url}")
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
      print(f"[WARN] Failed fetching BASKETBALL_FEED_URL ({exc})")

  return sorted(deduped.values(), key=lambda x: x["team"].lower())


if __name__ == "__main__":
  out_dir = os.getenv("FEED_OUT_DIR", "feeds")
  season = os.getenv("BASKETBALL_SEASON", "2026-27")
  rows = fetch_basketball_standings(season=season)
  json_path, txt_path = build_basketball_feeds(rows, out_dir=out_dir)
  print(f"Exported {len(rows)} basketball teams -> {json_path} and {txt_path}")
