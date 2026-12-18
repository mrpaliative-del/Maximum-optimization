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
}


def _http_get_json(url: str, timeout: float = 8.0) -> dict[str, Any] | None:
    req = Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0",
            "Accept": "application/json",
        },
    )
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw)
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


def _discover_espn_leagues_from_api(limit: int = 250) -> list[dict[str, str]]:
    """
    Pulls active soccer league refs directly from ESPN Core API without
    relying on a hardcoded league slug dictionary.
    """
    url = f"https://sports.core.api.espn.com/v2/sports/soccer/leagues?limit={limit}"
    index = _http_get_json(url, timeout=10.0)
    if not index:
        return []

    discovered: list[dict[str, str]] = []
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
            discovered.append({"slug": slug, "name": name})
    return discovered


def _search_espn_league_slug(query_comp: str) -> str | None:
    """
    Uses ESPN's public search endpoint as a lightweight live lookup for a
    single competition name before falling back to full catalog discovery.
    """
    q = re.sub(r"\s+Standings$", "", query_comp, flags=re.I).replace(":", " ").strip()
    url = f"https://site.web.api.espn.com/apis/search/v2?limit=5&type=league&query={quote(q)}"
    data = _http_get_json(url, timeout=6.0)
    if not data:
        return None

    best_slug: str | None = None
    best_score = 0.0
    for block in data.get("results") or []:
        for item in block.get("contents") or []:
            if not isinstance(item, dict):
                continue
            sport = str(item.get("sport") or "").lower()
            if sport and sport != "soccer":
                continue
            slug = str(item.get("uid") or item.get("slug") or "").strip()
            name = str(item.get("displayName") or item.get("name") or "").strip()
            if not slug or not name:
                continue
            # Extract league slug if uid is shaped like s:600~l:700
            if "~" in slug and item.get("link", {}).get("web"):
                web_url = str(item["link"]["web"])
                m = re.search(r"/league/([^/?#]+)", web_url)
                if m:
                    slug = m.group(1)
            score = _similarity(q, name)
            if score > best_score:
                best_score = score
                best_slug = slug
    return best_slug if best_score >= 0.55 else None


def _fetch_espn_standings(slug: str) -> list[dict[str, Any]]:
    for url in (
        f"https://site.api.espn.com/apis/v2/sports/soccer/{slug}/standings",
        f"https://site.web.api.espn.com/apis/v2/sports/soccer/{slug}/standings",
    ):
        payload = _http_get_json(url, timeout=8.0)
        if payload:
            rows = _extract_espn_rows(payload)
            if rows:
                return rows
    return []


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


def train_cache_from_fixtures(
    cache_dir: str | Path,
    parsed_fixtures: dict[str, Any],
    ttl_seconds: int = 21600,
    max_per_ingest: int = 12,
    min_match_score: float = 0.58,
) -> dict[str, Any]:
    """
    Dynamically discovers live standings endpoints for competitions detected
    in ingested fixtures and caches real standings tables on disk.
    Zero hardcoded league mappings.
    """
    base_dir = Path(cache_dir)
    standings_dir = base_dir / "standings_tables"
    registry_path = base_dir / "trained_league_map.json"
    registry = _load_json(registry_path, {"learned_slugs": {}, "competitions": {}})
    learned_slugs: dict[str, str] = registry.setdefault("learned_slugs", {})
    comp_meta: dict[str, Any] = registry.setdefault("competitions", {})

    competitions = parsed_fixtures.get("competitions") or {}
    now = int(time.time())
    catalog: list[dict[str, str]] | None = None

    trained: list[dict[str, Any]] = []
    cached_fresh: list[str] = []
    unresolved: list[str] = []
    failed: list[str] = []

    for raw_comp in competitions.keys():
        norm = _norm_text(raw_comp)
        if not norm or norm == "uncategorized":
            continue

        slug_key = re.sub(r"[^a-z0-9]+", "_", norm).strip("_")
        existing = comp_meta.get(norm)
        if (
            existing
            and (now - int(existing.get("updated_at", 0))) < ttl_seconds
            and int(existing.get("rows", 0)) > 0
        ):
            cached_fresh.append(norm)
            continue

        if len(trained) >= max_per_ingest:
            continue

        slug = learned_slugs.get(norm)
        if not slug:
            slug = _search_espn_league_slug(raw_comp)

        if not slug:
            if catalog is None:
                catalog = _discover_espn_leagues_from_api()
            best_score = 0.0
            best_slug: str | None = None
            for entry in catalog:
                score = _similarity(raw_comp, entry["name"])
                if score > best_score:
                    best_score = score
                    best_slug = entry["slug"]
            if best_slug and best_score >= min_match_score:
                slug = best_slug

        if not slug:
            unresolved.append(raw_comp)
            continue

        rows = _fetch_espn_standings(slug)
        if not rows:
            unresolved.append(raw_comp)
            continue

        table_file = standings_dir / f"standings_{slug_key}.json"
        payload = {
            "competition": raw_comp,
            "normalized_competition": norm,
            "source": f"espn:{slug}",
            "updated_at": now,
            "rows": rows,
        }
        try:
            _atomic_write_json(table_file, payload)
            learned_slugs[norm] = slug
            comp_meta[norm] = {
                "slug": slug,
                "source": f"espn:{slug}",
                "updated_at": now,
                "rows": len(rows),
                "file": table_file.name,
            }
            trained.append(
                {
                    "competition": raw_comp,
                    "slug": slug,
                    "rows": len(rows),
                }
            )
        except OSError:
            failed.append(raw_comp)

    _atomic_write_json(registry_path, registry)
    return {
        "trained_count": len(trained),
        "trained": trained,
        "cached_fresh_count": len(cached_fresh),
        "unresolved_count": len(unresolved),
        "unresolved_sample": unresolved[:15],
        "failed_count": len(failed),
    }
