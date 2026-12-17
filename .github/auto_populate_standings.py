from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import json
import os
import re
import time
from typing import Iterable, Optional
import urllib.error
import urllib.request

import psycopg

from post_game_standings import (
    apply_completed_matches,
    ensure_post_game_schema,
)
from team_aliases import normalize_key

SPORTSDB_API_KEY = os.getenv("SPORTSDB_API_KEY", "123")
SPORTSDB_BASE = f"https://www.thesportsdb.com/api/v1/json/{SPORTSDB_API_KEY}"

FOOTBALL_SEASONS = [
    s.strip()
    for s in os.getenv("STANDINGS_SEASONS", "2026-2027,2026,2025-2026").split(",")
    if s.strip()
]
BASKETBALL_SEASON = os.getenv("BASKETBALL_SEASON", "2026-27")
SYNC_TTL_MINUTES = int(os.getenv("SYNC_TTL_MINUTES", "180"))
MAX_GLOBAL_LEAGUES = int(os.getenv("MAX_GLOBAL_LEAGUES", "80"))
API_DELAY_SEC = float(os.getenv("API_DELAY_SEC", "2.1"))
MAX_WORKERS = int(os.getenv("SYNC_WORKERS", "3"))

CORE_FOOTBALL_LEAGUES = [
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

SEED_BASKETBALL_RATINGS = [
    {"team": "Oklahoma City Thunder", "net": 11.4, "league_id": "nba", "league_name": "USA: NBA"},
    {"team": "Boston Celtics", "net": 9.8, "league_id": "nba", "league_name": "USA: NBA"},
    {"team": "Cleveland Cavaliers", "net": 8.6, "league_id": "nba", "league_name": "USA: NBA"},
    {"team": "Minnesota Timberwolves", "net": 8.3, "league_id": "nba", "league_name": "USA: NBA"},
    {"team": "Denver Nuggets", "net": 5.2, "league_id": "nba", "league_name": "USA: NBA"},
    {"team": "Los Angeles Lakers", "net": 4.7, "league_id": "nba", "league_name": "USA: NBA"},
    {"team": "Los Angeles Clippers", "net": 1.8, "league_id": "nba", "league_name": "USA: NBA"},
    {"team": "Phoenix Suns", "net": 1.2, "league_id": "nba", "league_name": "USA: NBA"},
    {"team": "Detroit Pistons", "net": -1.5, "league_id": "nba", "league_name": "USA: NBA"},
    {"team": "Fenerbahce", "net": 6.1, "league_id": "euroleague", "league_name": "EUROPE: Euroleague"},
    {"team": "Real Madrid", "net": 6.0, "league_id": "euroleague", "league_name": "EUROPE: Euroleague"},
    {"team": "Valencia", "net": 5.6, "league_id": "euroleague", "league_name": "EUROPE: Euroleague"},
    {"team": "Dubai", "net": 3.0, "league_id": "euroleague", "league_name": "EUROPE: Euroleague"},
    {"team": "Hapoel Tel Aviv", "net": 2.0, "league_id": "euroleague", "league_name": "EUROPE: Euroleague"},
    {"team": "Zalgiris Kaunas", "net": -1.7, "league_id": "euroleague", "league_name": "EUROPE: Euroleague"},
    {"team": "Maccabi Tel Aviv", "net": -7.6, "league_id": "euroleague", "league_name": "EUROPE: Euroleague"},
    {"team": "Lyon-Villeurbanne", "net": -10.0, "league_id": "euroleague", "league_name": "EUROPE: Euroleague"},
    {"team": "Adelaide 36ers", "net": 6.1, "league_id": "nbl", "league_name": "AUSTRALIA: NBL"},
    {"team": "Brisbane Bullets", "net": -4.2, "league_id": "nbl", "league_name": "AUSTRALIA: NBL"},
]

EXCLUDED_COMPETITION_RE = re.compile(
    r"\b(women|wfc|ladies|u17|u18|u19|u20|u21|u23|youth|reserve|friendly|friendlies|cup|trophy|super\s*cup|play-?offs?)\b",
    re.IGNORECASE,
)


def _to_int(val, default: int = 0) -> int:
    if val is None or val == "":
        return default
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return default


def _to_float(val, default: Optional[float] = None) -> Optional[float]:
    if val is None or val == "":
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _fetch_json(url: str, timeout: int = 12) -> dict:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (compatible; AutoStandingsPopulator/1.1)"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _needs_sync(conn, sport: str, season: str, league_id: str, ttl_minutes: int, force: bool) -> bool:
    if force or ttl_minutes <= 0:
        return True
    with conn.cursor() as cur:
        cur.execute("""
            SELECT is_final, last_synced_at
            FROM league_seasons
            WHERE sport = %s AND season = %s AND league_id = %s
        """, (sport, season, league_id))
        row = cur.fetchone()
    if not row:
        return True
    is_final, last_synced_at = row
    if is_final:
        return False
    if last_synced_at is None:
        return True
    age_sec = (datetime.now(timezone.utc) - last_synced_at).total_seconds()
    return age_sec >= (ttl_minutes * 60)


def discover_football_leagues(max_leagues: int = MAX_GLOBAL_LEAGUES) -> list[dict]:
    leagues = list(CORE_FOOTBALL_LEAGUES)
    seen = {lg["id"] for lg in leagues}
    try:
        payload = _fetch_json(f"{SPORTSDB_BASE}/all_leagues.php", timeout=12)
    except Exception as exc:
        print(f"[WARN] all_leagues.php failed ({exc}); using core leagues")
        return leagues[:max_leagues]

    for item in payload.get("leagues") or []:
        if str(item.get("strSport") or "").strip().lower() != "soccer":
            continue
        lid = str(item.get("idLeague") or "").strip()
        name = str(item.get("strLeague") or "").strip()
        alt = str(item.get("strLeagueAlternate") or "").strip()
        if not lid or not name or lid in seen:
            continue
        if EXCLUDED_COMPETITION_RE.search(f"{name} {alt}"):
            continue
        seen.add(lid)
        leagues.append({"id": lid, "name": name})
        if len(leagues) >= max_leagues:
            break

    return leagues


def fetch_football_table(league: dict, seasons: list[str]) -> tuple[list[dict], str]:
    lid = league["id"]
    lname = league["name"]
    for s in seasons:
        time.sleep(API_DELAY_SEC)
        url = f"{SPORTSDB_BASE}/lookuptable.php?l={lid}&s={s}"
        try:
            payload = _fetch_json(url, timeout=12)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            continue
        table = payload.get("table") or []
        if table:
            rows = []
            for r in table:
                team = str(r.get("strTeam") or "").strip()
                if not team:
                    continue
                gf = _to_int(r.get("intGoalsFor"), 0)
                ga = _to_int(r.get("intGoalsAgainst"), 0)
                raw_gd = r.get("intGoalDifference")
                gd = _to_int(raw_gd, gf - ga) if raw_gd not in (None, "") else (gf - ga)
                rows.append({
                    "team": team,
                    "league_id": lid,
                    "league_name": lname,
                    "pos": _to_int(r.get("intRank"), 0),
                    "gp": _to_int(r.get("intPlayed"), 0),
                    "w": _to_int(r.get("intWin"), 0),
                    "d": _to_int(r.get("intDraw"), 0),
                    "l": _to_int(r.get("intLoss"), 0),
                    "gf": gf,
                    "ga": ga,
                    "gd": gd,
                    "pts": _to_int(r.get("intPoints"), 0),
                })
            return rows, s
    return [], seasons[0] if seasons else "2026-2027"


def fetch_basketball_ratings(season: str = BASKETBALL_SEASON) -> list[dict]:
    pool: dict[str, dict] = {}
    for row in SEED_BASKETBALL_RATINGS:
        k = normalize_key(row["team"])
        if k:
            pool[k] = {**row}

    if os.getenv("USE_NBA_API", "0") == "1":
        try:
            from nba_api.stats.endpoints import leaguedashteamstats
            stats = leaguedashteamstats.LeagueDashTeamStats(
                season=season,
                measure_type_detailed_defense="Advanced",
                per_mode_detailed="PerGame",
                timeout=15,
            )
            for item in stats.get_normalized_dict().get("LeagueDashTeamStats", []):
                team = str(item.get("TEAM_NAME") or "").strip()
                k = normalize_key(team)
                if not team or not k:
                    continue
                net = _to_float(item.get("NET_RATING"))
                if net is None:
                    net = _to_float(item.get("PTS"), 0.0) - _to_float(item.get("OPP_PTS"), 0.0)
                pool[k] = {
                    "team": team,
                    "league_id": "nba",
                    "league_name": "USA: NBA",
                    "net": round(float(net), 2),
                }
        except Exception as exc:
            print(f"[WARN] nba_api skipped: {exc}")

    custom_url = os.getenv("BASKETBALL_FEED_URL", "").strip()
    if custom_url:
        try:
            data = _fetch_json(custom_url, timeout=12)
            items = data if isinstance(data, list) else data.get("teams", [])
            for r in items:
                team = str(r.get("team") or r.get("name") or "").strip()
                k = normalize_key(team)
                if team and k:
                    pool[k] = {
                        "team": team,
                        "league_id": str(r.get("league_id") or "custom"),
                        "league_name": str(r.get("league_name") or "CUSTOM"),
                        "net": _to_float(r.get("net", r.get("netRating", r.get("nrtg"))), 0.0),
                    }
        except Exception as exc:
            print(f"[WARN] custom basketball feed failed: {exc}")

    return list(pool.values())


def upsert_standings(
    conn,
    rows: Iterable[dict],
    sport: str,
    season: str,
    finalize: bool = False,
) -> int:
    now_ts = datetime.now(timezone.utc)
    meta_map: dict[tuple[str, str], dict] = {}
    records = []

    for r in rows:
        team = str(r.get("team") or r.get("name") or "").strip()
        key = normalize_key(team)
        if not team or not key:
            continue
        lid = str(r.get("league_id") or "global").strip()
        lname = str(r.get("league_name") or "GLOBAL").strip()
        meta_map[(lid, lname)] = {
            "sport": sport,
            "season": season,
            "league_id": lid,
            "league_name": lname,
            "status": "completed" if finalize else "active",
            "is_final": bool(finalize),
            "last_synced_at": now_ts,
        }
        records.append({
            "sport": sport,
            "season": season,
            "league_id": lid,
            "league_name": lname,
            "team_name": team,
            "normalized_key": key,
            "pos": _to_int(r.get("pos"), 0),
            "gp": _to_int(r.get("gp"), 0),
            "w": _to_int(r.get("w"), 0),
            "d": _to_int(r.get("d"), 0),
            "l": _to_int(r.get("l"), 0),
            "gf": _to_int(r.get("gf"), 0),
            "ga": _to_int(r.get("ga"), 0),
            "gd": _to_int(r.get("gd"), 0),
            "pts": _to_int(r.get("pts"), 0),
            "net_rating": _to_float(r.get("net", r.get("net_rating"))),
            "elo": _to_float(r.get("elo")),
            "is_final": bool(finalize),
            "updated_at": now_ts,
        })

    with conn.cursor() as cur:
        for m in meta_map.values():
            cur.execute("""
                INSERT INTO league_seasons (sport, season, league_id, league_name, status, is_final, last_synced_at)
                VALUES (%(sport)s, %(season)s, %(league_id)s, %(league_name)s, %(status)s, %(is_final)s, %(last_synced_at)s)
                ON CONFLICT (sport, season, league_id)
                DO UPDATE SET
                    league_name = EXCLUDED.league_name,
                    status = CASE WHEN league_seasons.is_final THEN 'completed' ELSE EXCLUDED.status END,
                    is_final = league_seasons.is_final OR EXCLUDED.is_final,
                    last_synced_at = EXCLUDED.last_synced_at;
            """, m)

        if records:
            cur.executemany("""
                INSERT INTO team_standings (
                    sport, season, league_id, league_name, team_name, normalized_key,
                    pos, gp, w, d, l, gf, ga, gd, pts, net_rating, elo, is_final, updated_at
                )
                VALUES (
                    %(sport)s, %(season)s, %(league_id)s, %(league_name)s, %(team_name)s, %(normalized_key)s,
                    %(pos)s, %(gp)s, %(w)s, %(d)s, %(l)s, %(gf)s, %(ga)s, %(gd)s, %(pts)s,
                    %(net_rating)s, %(elo)s, %(is_final)s, %(updated_at)s
                )
                ON CONFLICT (sport, season, league_id, normalized_key)
                DO UPDATE SET
                    league_name = EXCLUDED.league_name,
                    team_name = EXCLUDED.team_name,
                    pos = EXCLUDED.pos,
                    gp = EXCLUDED.gp,
                    w = EXCLUDED.w,
                    d = EXCLUDED.d,
                    l = EXCLUDED.l,
                    gf = EXCLUDED.gf,
                    ga = EXCLUDED.ga,
                    gd = EXCLUDED.gd,
                    pts = EXCLUDED.pts,
                    net_rating = COALESCE(EXCLUDED.net_rating, team_standings.net_rating),
                    elo = COALESCE(EXCLUDED.elo, team_standings.elo),
                    is_final = team_standings.is_final OR EXCLUDED.is_final,
                    updated_at = EXCLUDED.updated_at
                WHERE team_standings.is_final = FALSE;
            """, records)

    return len(records)


def run_sync(
    database_url: Optional[str] = None,
    ttl_minutes: int = SYNC_TTL_MINUTES,
    force: bool = False,
    finalize_fb: bool = False,
    finalize_bb: bool = False,
) -> dict:
    t0 = time.monotonic()
    url = database_url or os.environ["DATABASE_URL"]
    active_fb_season = FOOTBALL_SEASONS[0]
    leagues = discover_football_leagues(MAX_GLOBAL_LEAGUES)
    fb_rows: list[dict] = []
    skipped = 0

    with psycopg.connect(url) as conn:
        ensure_post_game_schema(conn)
        pending = []
        for lg in leagues:
            if _needs_sync(conn, "football", active_fb_season, lg["id"], ttl_minutes, force):
                pending.append(lg)
            else:
                skipped += 1

        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
            futs = {pool.submit(fetch_football_table, lg, FOOTBALL_SEASONS): lg for lg in pending}
            for fut in as_completed(futs):
                rows, _ = fut.result()
                fb_rows.extend(rows)

        fb_upserted = upsert_standings(conn, fb_rows, "football", active_fb_season, finalize=finalize_fb)
        bb_rows = fetch_basketball_ratings(BASKETBALL_SEASON)
        bb_upserted = upsert_standings(conn, bb_rows, "basketball", BASKETBALL_SEASON, finalize=finalize_bb)
        conn.commit()

    matches_json = os.getenv("COMPLETED_MATCHES_JSON", "").strip()
    post_game_res = None
    if matches_json:
        post_game_res = apply_completed_matches(json.loads(matches_json), database_url=url)

    return {
        "discovered_leagues": len(leagues),
        "skipped_ttl": skipped,
        "football_upserted": fb_upserted,
        "basketball_upserted": bb_upserted,
        "post_game": post_game_res,
        "elapsed_seconds": round(time.monotonic() - t0, 2),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def notify_telegram(summary: dict) -> None:
    token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (os.getenv("TELEGRAM_CHAT_ID") or "").strip()
    if not token or not chat_id:
        return
    msg = (
        "<b>Auto Standings Sync</b>\n"
        f"Leagues: <b>{summary['discovered_leagues']}</b> (Skipped TTL: {summary['skipped_ttl']})\n"
        f"Football Upserted: <b>{summary['football_upserted']}</b>\n"
        f"Basketball Upserted: <b>{summary['basketball_upserted']}</b>\n"
        f"Elapsed: <code>{summary['elapsed_seconds']}s</code>"
    )
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=json.dumps({"chat_id": chat_id, "text": msg, "parse_mode": "HTML"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        urllib.request.urlopen(req, timeout=10).read()
    except Exception as exc:
        print(f"[WARN] Telegram notify failed: {exc}")


if __name__ == "__main__":
    interval_min = int(os.getenv("AUTO_UPDATE_INTERVAL_MINUTES", "0"))
    force_flag = os.getenv("FORCE_SYNC", "0") == "1"
    fin_fb = os.getenv("FINALIZE_FB_SEASON", "0") == "1"
    fin_bb = os.getenv("FINALIZE_BB_SEASON", "0") == "1"

    while True:
        result = run_sync(force=force_flag, finalize_fb=fin_fb, finalize_bb=fin_bb)
        print(json.dumps(result, indent=2))
        notify_telegram(result)
        if interval_min <= 0:
            break
        time.sleep(interval_min * 60)
