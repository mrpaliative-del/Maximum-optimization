import json
import os
import urllib.error
import urllib.request

from build_feeds import build_basketball_feeds

ESPN_NBA_STANDINGS_URL = (
    "https://site.api.espn.com/apis/v2/sports/basketball/nba/standings"
)


def _to_float(val, default=0.0):
  if val is None or val == "":
    return default
  try:
    num = float(val)
    if num != num or num in (float("inf"), float("-inf")):
      return default
    return round(num, 2)
  except (TypeError, ValueError):
    return default


def fetch_espn_nba_net_ratings():
  """Fetches 2026-27 NBA standings from ESPN and derives per-game point differential (net)

  when explicit net rating is unavailable. Returns a list of {'team': ...,
  'net': ...} dicts.
  """
  deduped = {}
  try:
    req = urllib.request.Request(
        ESPN_NBA_STANDINGS_URL, headers={"User-Agent": "Mozilla/5.0"}
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
      payload = json.loads(resp.read().decode("utf-8"))
  except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
    return []

  children = payload.get("children") or []
  for conf in children:
    standings = conf.get("standings") or {}
    entries = standings.get("entries") or []
    for entry in entries:
      team_info = entry.get("team") or {}
      team_name = str(
          team_info.get("displayName") or team_info.get("name") or ""
      ).strip()
      if not team_name:
        continue

      stats = {
          s.get("name"): s.get("value")
          for s in (entry.get("stats") or [])
          if s.get("name")
      }
      gp = _to_float(stats.get("gamesPlayed"), 0.0)
      avg_pts_for = stats.get("avgPointsFor")
      avg_pts_against = stats.get("avgPointsAgainst")

      if avg_pts_for is not None and avg_pts_against is not None:
        net = _to_float(float(avg_pts_for) - float(avg_pts_against), 0.0)
      else:
        pts_for = _to_float(stats.get("pointsFor"), 0.0)
        pts_against = _to_float(stats.get("pointsAgainst"), 0.0)
        net = _to_float((pts_for - pts_against) / gp, 0.0) if gp > 0 else 0.0

      norm_key = " ".join(team_name.lower().split())
      deduped[norm_key] = {"team": team_name, "net": net}

  return sorted(deduped.values(), key=lambda x: x["team"].lower())


if __name__ == "__main__":
  out_dir = os.getenv("FEED_OUT_DIR", "feeds")
  rows = fetch_espn_nba_net_ratings()
  json_path, txt_path = build_basketball_feeds(rows, out_dir=out_dir)
  print(f"Exported {len(rows)} basketball teams -> {json_path} and {txt_path}")
