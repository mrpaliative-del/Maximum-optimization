from __future__ import annotations

import json
import os
import re
import time
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

_STOP_WORDS = {
    "standings",
    "table",
    "group",
    "play",
    "offs",
    "playoffs",
    "first",
    "second",
    "stage",
    "promotion",
    "relegation",
    "apertura",
    "clausura",
    "cup",
    "football",
    "soccer",
    "league",
    "division",
}


def _http_get_json(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: float = 8.0,
) -> dict[str, Any] | None:
    req_headers = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    req = Request(url, headers=req_headers)
    try:
        with urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, ValueError):
        return None


def _norm_text(text: str) -> str:
    s = re.sub(r"\s+Standings$", "", (text or "").strip(), flags=re.I)
    s = re.sub(r"[^a-zA-Z0-9\s]+", " ", s).lower()
    return re.sub(r"\s+", " ", s).strip()


def _tokens(text: str) -> set[str]:
    return {t for t in _norm_text(text).split() if len(t) > 1 and t not in _STOP_WORDS}


def _similarity(query_comp: str, candidate_name: str) -> float:
    q_norm = _norm_text(query_comp)
    c_norm = _norm_text(candidate_name)
    if not q_norm or not c_norm:
        return 0.0
    if q_norm == c_norm:
        return 1.0
    q_toks = _tokens(query_comp)
    c_toks = _tokens(candidate_name)
    if not q_toks or not c_toks:
        return 0.0
    overlap = len(q_toks & c_toks) / max(len(q_toks), 1)
    seq = SequenceMatcher(None, q_norm, c_norm).ratio()
    return round(0.65 * overlap + 0.35 * seq, 4)


def _load_json(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return default


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


# --- Provider 1: ESPN (keyless) ---
def _extract_espn_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    def _walk(node: Any) -> None:
        if isinstance(node, dict):
            entries = node.get("entries")
            if (
                isinstance(entries, list)
                and entries
                and isinstance(entries[0], dict)
                and "team" in entries[0]
            ):
                for idx, item in enumerate(entries, start=1):
                    team = item.get("team") or {}
                    name = (
                        team.get("displayName")
                        or team.get("shortDisplayName")
                        or team.get("name")
                        or ""
                    ).strip()
                    if not name:
                        continue
                    stats: dict[str, float] = {}
                    for s in item.get("stats") or []:
                        if not isinstance(s, dict):
                            continue
                        k = (s.get("name") or s.get("abbreviation") or "").lower()
                        v = s.get("value")
                        if k and isinstance(v, (int, float)):
                            stats[k] = float(v)
                    played = int(stats.get("gamesplayed", stats.get("gp", 0)))
                    won = int(stats.get("wins", stats.get("w", 0)))
                    drawn = int(stats.get("ties", stats.get("d", 0)))
                    lost = int(stats.get("losses", stats.get("l", 0)))
                    gf = int(stats.get("pointsfor", stats.get("gf", stats.get("f", 0))))
                    ga = int(stats.get("pointsagainst", stats.get("ga", stats.get("a", 0))))
                    gd = int(stats.get("pointdifferential", stats.get("gd", gf - ga)))
                    pts = int(stats.get("points", stats.get("pts", 0)))
                    rows.append(
                        {
                            "rank": int(stats.get("rank", idx)),
                            "team": name,
                            "played": played,
                            "won": won,
                            "drawn": drawn,
                            "lost": lost,
                            "gf": gf,
                            "ga": ga,
                            "gd": gd,
                            "points": pts,
                        }
                    )
                return
            for val in node.values():
                _walk(val)
        elif isinstance(node, list):
            for val in node:
                _walk(val)

    _walk(payload)
    return rows


def _discover_espn_catalog(limit: int = 250) -> list[dict[str, str]]:
    index = _http_get_json(
        f"https://sports.core.api.espn.com/v2/sports/soccer/leagues?limit={limit}",
        timeout=10.0,
    )
    if not index:
        return []
    catalog: list[dict[str, str]] = []
    for item in index.get("items") or []:
        ref = item.get("$ref") if isinstance(item, dict) else None
        if not ref:
            continue
        detail = _http_get_json(ref, timeout=6.0)
        if not detail:
            continue
        slug = (detail.get("slug") or "").strip()
        name = (detail.get("name") or detail.get("shortName") or "").strip()
        if slug and name:
            catalog.append({"slug": slug, "name": name})
    return catalog


def _fetch_espn(raw_comp: str, learned_ref: str | None, catalog: list[dict[str, str]] | None) -> tuple[str, list[dict[str, Any]]]:
    candidates: list[str] = []
    if learned_ref:
        candidates.append(learned_ref)

    q = re.sub(r"\s+Standings$", "", raw_comp, flags=re.I).replace(":", " ").strip()
    search_data = _http_get_json(
        f"https://site.web.api.espn.com/apis/search/v2?limit=5&type=league&query={quote(q)}",
        timeout=6.0,
    )
    if search_data:
        best_slug, best_score = None, 0.0
        for block in search_data.get("results") or []:
            for item in block.get("contents") or []:
                if not isinstance(item, dict):
                    continue
                if str(item.get("sport") or "").lower() not in ("", "soccer"):
                    continue
                slug = str(item.get("uid") or item.get("slug") or "").strip()
                name = str(item.get("displayName") or item.get("name") or "").strip()
                if "~" in slug and isinstance(item.get("link"), dict):
                    m = re.search(r"/league/([^/?#]+)", str(item["link"].get("web") or ""))
                    if m:
                        slug = m.group(1)
                score = _similarity(q, name)
                if slug and score > best_score:
                    best_score, best_slug = score, slug
        if best_slug and best_score >= 0.55 and best_slug not in candidates:
            candidates.append(best_slug)

    if catalog:
        best_slug, best_score = None, 0.0
        for entry in catalog:
            score = _similarity(raw_comp, entry["name"])
            if score > best_score:
                best_score, best_slug = score, entry["slug"]
        if best_slug and best_score >= 0.58 and best_slug not in candidates:
            candidates.append(best_slug)

    for slug in candidates:
        for base in (
            f"https://site.api.espn.com/apis/v2/sports/soccer/{slug}/standings",
            f"https://site.web.api.espn.com/apis/v2/sports/soccer/{slug}/standings",
        ):
            payload = _http_get_json(base, timeout=8.0)
            if payload:
                rows = _extract_espn_rows(payload)
                if rows:
                    return f"espn:{slug}", rows
    return "", []


# --- Provider 2: TheSportsDB (free key 123 by default) ---
def _discover_tsdb_leagues(api_key: str) -> list[dict[str, str]]:
    data = _http_get_json(
        f"https://www.thesportsdb.com/api/v1/json/{api_key}/all_league.php",
        timeout=10.0,
    )
    if not data:
        return []
    leagues: list[dict[str, str]] = []
    for item in data.get("leagues") or []:
        if not isinstance(item, dict):
            continue
        if str(item.get("strSport") or "").lower() != "soccer":
            continue
        lid = str(item.get("idLeague") or "").strip()
        name = str(item.get("strLeague") or "").strip()
        if lid and name:
            leagues.append({"id": lid, "name": name})
    return leagues


def _fetch_thesportsdb(
    raw_comp: str,
    learned_ref: str | None,
    catalog: list[dict[str, str]] | None,
) -> tuple[str, list[dict[str, Any]]]:
    api_key = os.getenv("THESPORTSDB_API_KEY", "123").strip() or "123"
    league_ids: list[str] = []
    if learned_ref:
        league_ids.append(learned_ref)
    if catalog:
        best_id, best_score = None, 0.0
        for entry in catalog:
            score = _similarity(raw_comp, entry["name"])
            if score > best_score:
                best_score, best_id = score, entry["id"]
        if best_id and best_score >= 0.58 and best_id not in league_ids:
            league_ids.append(best_id)

    for lid in league_ids[:2]:
        data = _http_get_json(
            f"https://www.thesportsdb.com/api/v1/json/{api_key}/lookuptable.php?l={quote(lid)}",
            timeout=8.0,
        )
        table = (data or {}).get("table")
        if not isinstance(table, list) or not table:
            continue
        rows: list[dict[str, Any]] = []
        for idx, item in enumerate(table, start=1):
            if not isinstance(item, dict):
                continue
            name = str(item.get("strTeam") or "").strip()
            if not name:
                continue
            gf = int(item.get("intGoalsFor") or 0)
            ga = int(item.get("intGoalsAgainst") or 0)
            rows.append(
                {
                    "rank": int(item.get("intRank") or idx),
                    "team": name,
                    "played": int(item.get("intPlayed") or 0),
                    "won": int(item.get("intWin") or 0),
                    "drawn": int(item.get("intDraw") or 0),
                    "lost": int(item.get("intLoss") or 0),
                    "gf": gf,
                    "ga": ga,
                    "gd": int(item.get("intGoalDifference") or (gf - ga)),
                    "points": int(item.get("intPoints") or 0),
                }
            )
        if rows:
            return f"thesportsdb:{lid}", rows
    return "", []


# --- Provider 3: football-data.org v4 (optional token) ---
def _discover_fdo_competitions(token: str) -> list[dict[str, str]]:
    data = _http_get_json(
        "https://api.football-data.org/v4/competitions",
        headers={"X-Auth-Token": token},
        timeout=8.0,
    )
    comps: list[dict[str, str]] = []
    for item in (data or {}).get("competitions") or []:
        if not isinstance(item, dict):
            continue
        code = str(item.get("code") or "").strip()
        name = str(item.get("name") or "").strip()
        area = str(((item.get("area") or {}).get("name")) or "").strip()
        if code and name:
            comps.append({"code": code, "name": f"{area} {name}".strip()})
    return comps


def _fetch_football_data(
    raw_comp: str,
    learned_ref: str | None,
    catalog: list[dict[str, str]] | None,
) -> tuple[str, list[dict[str, Any]]]:
    token = os.getenv("FOOTBALL_DATA_TOKEN", "").strip()
    if not token:
        return "", []
    codes: list[str] = []
    if learned_ref:
        codes.append(learned_ref)
    if catalog:
        best_code, best_score = None, 0.0
        for entry in catalog:
            score = _similarity(raw_comp, entry["name"])
            if score > best_score:
                best_score, best_code = score, entry["code"]
        if best_code and best_score >= 0.58 and best_code not in codes:
            codes.append(best_code)

    for code in codes[:2]:
        data = _http_get_json(
            f"https://api.football-data.org/v4/competitions/{quote(code)}/standings",
            headers={"X-Auth-Token": token},
            timeout=8.0,
        )
        for block in (data or {}).get("standings") or []:
            if not isinstance(block, dict) or block.get("type") != "TOTAL":
                continue
            rows: list[dict[str, Any]] = []
            for entry in block.get("table") or []:
                team = entry.get("team") or {}
                name = str(team.get("name") or team.get("shortName") or "").strip()
                if not name:
                    continue
                rows.append(
                    {
                        "rank": int(entry.get("position") or 0),
                        "team": name,
                        "played": int(entry.get("playedGames") or 0),
                        "won": int(entry.get("won") or 0),
                        "drawn": int(entry.get("draw") or 0),
                        "lost": int(entry.get("lost") or 0),
                        "gf": int(entry.get("goalsFor") or 0),
                        "ga": int(entry.get("goalsAgainst") or 0),
                        "gd": int(entry.get("goalDifference") or 0),
                        "points": int(entry.get("points") or 0),
                    }
                )
            if rows:
                return f"football_data:{code}", rows
    return "", []


# --- Provider 4: API-Football v3 (optional key + daily quota guard) ---
def _discover_apifootball_leagues(api_key: str, quota_state: dict[str, Any]) -> list[dict[str, str]]:
    if quota_state["used"] >= quota_state["limit"]:
        return []
    quota_state["used"] += 1
    data = _http_get_json(
        "https://v3.football.api-sports.io/leagues?current=true",
        headers={"x-apisports-key": api_key},
        timeout=10.0,
    )
    leagues: list[dict[str, str]] = []
    for item in (data or {}).get("response") or []:
        league = (item or {}).get("league") or {}
        country = (item or {}).get("country") or {}
        lid = str(league.get("id") or "").strip()
        name = str(league.get("name") or "").strip()
        cname = str(country.get("name") or "").strip()
        if lid and name:
            leagues.append({"id": lid, "name": f"{cname} {name}".strip()})
    return leagues


def _fetch_api_football(
    raw_comp: str,
    learned_ref: str | None,
    catalog: list[dict[str, str]] | None,
    quota_state: dict[str, Any],
) -> tuple[str, list[dict[str, Any]]]:
    api_key = os.getenv("API_FOOTBALL_KEY", "").strip()
    if not api_key or quota_state["used"] >= quota_state["limit"]:
        return "", []
    league_ids: list[str] = []
    if learned_ref:
        league_ids.append(learned_ref)
    if catalog:
        best_id, best_score = None, 0.0
        for entry in catalog:
            score = _similarity(raw_comp, entry["name"])
            if score > best_score:
                best_score, best_id = score, entry["id"]
        if best_id and best_score >= 0.58 and best_id not in league_ids:
            league_ids.append(best_id)

    season = time.gmtime().tm_year
    for lid in league_ids[:1]:
        if quota_state["used"] >= quota_state["limit"]:
            break
        quota_state["used"] += 1
        data = _http_get_json(
            f"https://v3.football.api-sports.io/standings?league={quote(lid)}&season={season}",
            headers={"x-apisports-key": api_key},
            timeout=8.0,
        )
        resp = (data or {}).get("response") or []
        if not resp:
            continue
        league_block = (resp[0] or {}).get("league") or {}
        groups = league_block.get("standings") or []
        if not groups or not isinstance(groups[0], list):
            continue
        rows: list[dict[str, Any]] = []
        for entry in groups[0]:
            team = entry.get("team") or {}
            name = str(team.get("name") or "").strip()
            all_stats = entry.get("all") or {}
            if not name:
                continue
            rows.append(
                {
                    "rank": int(entry.get("rank") or 0),
                    "team": name,
                    "played": int(all_stats.get("played") or 0),
                    "won": int(all_stats.get("win") or 0),
                    "drawn": int(all_stats.get("draw") or 0),
                    "lost": int(all_stats.get("lose") or 0),
                    "gf": int(all_stats.get("goals", {}).get("for") or 0),
                    "ga": int(all_stats.get("goals", {}).get("against") or 0),
                    "gd": int(entry.get("goalsDiff") or 0),
                    "points": int(entry.get("points") or 0),
                }
            )
        if rows:
            return f"api_football:{lid}", rows
    return "", []


def train_cache_from_fixtures(
    cache_dir: str | Path,
    parsed_fixtures: dict[str, Any],
    ttl_seconds: int = 21600,
    max_per_ingest: int = 12,
    failure_cooldown_seconds: int = 43200,
) -> dict[str, Any]:
    """
    Dynamically discovers and caches standings tables for ingested competitions,
    walking ESPN -> TheSportsDB -> football-data.org -> API-Football on misses.
    """
    base_dir = Path(cache_dir)
    standings_dir = base_dir / "standings_tables"
    registry_path = base_dir / "trained_league_map.json"
    registry = _load_json(
        registry_path,
        {"learned_refs": {}, "competitions": {}, "api_football_quota": {}},
    )
    learned_refs: dict[str, str] = registry.setdefault("learned_refs", {})
    comp_meta: dict[str, Any] = registry.setdefault("competitions", {})

    day_key = time.strftime("%Y-%m-%d", time.gmtime())
    daily_limit = int(os.getenv("API_FOOTBALL_DAILY_LIMIT", "80"))
    q_store = registry.setdefault("api_football_quota", {})
    quota_state = {"used": int(q_store.get(day_key, 0)), "limit": daily_limit}

    espn_catalog: list[dict[str, str]] | None = None
    tsdb_catalog: list[dict[str, str]] | None = None
    fdo_catalog: list[dict[str, str]] | None = None
    apifb_catalog: list[dict[str, str]] | None = None

    now = int(time.time())
    trained: list[dict[str, Any]] = []
    cached_fresh: list[str] = []
    cooling_down: list[str] = []
    unresolved: list[str] = []

    for raw_comp in (parsed_fixtures.get("competitions") or {}).keys():
        norm = _norm_text(raw_comp)
        if not norm or norm == "uncategorized":
            continue

        meta = comp_meta.get(norm) or {}
        if (now - int(meta.get("updated_at", 0))) < ttl_seconds and int(meta.get("rows", 0)) > 0:
            cached_fresh.append(norm)
            continue
        if int(meta.get("retry_after", 0)) > now:
            cooling_down.append(norm)
            continue
        if len(trained) >= max_per_ingest:
            continue

        prev_source, prev_ref = "", learned_refs.get(norm, "")
        if ":" in prev_ref:
            prev_source, prev_ref = prev_ref.split(":", 1)

        source, rows = "", []

        if prev_source in ("", "espn"):
            if espn_catalog is None:
                espn_catalog = _discover_espn_catalog()
            source, rows = _fetch_espn(raw_comp, prev_ref if prev_source == "espn" else None, espn_catalog)

        if not rows and prev_source in ("", "thesportsdb"):
            if tsdb_catalog is None:
                tsdb_catalog = _discover_tsdb_leagues(os.getenv("THESPORTSDB_API_KEY", "123").strip() or "123")
            source, rows = _fetch_thesportsdb(raw_comp, prev_ref if prev_source == "thesportsdb" else None, tsdb_catalog)

        if not rows and os.getenv("FOOTBALL_DATA_TOKEN", "").strip() and prev_source in ("", "football_data"):
            if fdo_catalog is None:
                fdo_catalog = _discover_fdo_competitions(os.getenv("FOOTBALL_DATA_TOKEN", "").strip())
            source, rows = _fetch_football_data(raw_comp, prev_ref if prev_source == "football_data" else None, fdo_catalog)

        if not rows and os.getenv("API_FOOTBALL_KEY", "").strip() and prev_source in ("", "api_football"):
            if apifb_catalog is None:
                apifb_catalog = _discover_apifootball_leagues(os.getenv("API_FOOTBALL_KEY", "").strip(), quota_state)
            source, rows = _fetch_api_football(raw_comp, prev_ref if prev_source == "api_football" else None, apifb_catalog, quota_state)

        if not rows:
            unresolved.append(raw_comp)
            comp_meta[norm] = {**meta, "retry_after": now + failure_cooldown_seconds}
            continue

        slug_key = re.sub(r"[^a-z0-9]+", "_", norm).strip("_")
        table_file = standings_dir / f"standings_{slug_key}.json"
        _atomic_write_json(
            table_file,
            {
                "competition": raw_comp,
                "normalized_competition": norm,
                "source": source,
                "updated_at": now,
                "rows": rows,
            },
        )
        learned_refs[norm] = source
        comp_meta[norm] = {
            "source": source,
            "updated_at": now,
            "retry_after": 0,
            "rows": len(rows),
            "file": table_file.name,
        }
        trained.append({"competition": raw_comp, "source": source, "rows": len(rows)})

    q_store[day_key] = quota_state["used"]
    _atomic_write_json(registry_path, registry)

    return {
        "trained_count": len(trained),
        "trained": trained,
        "cached_fresh_count": len(cached_fresh),
        "cooling_down_count": len(cooling_down),
        "unresolved_count": len(unresolved),
        "unresolved_sample": unresolved[:15],
        "api_football_used_today": quota_state["used"],
    }
