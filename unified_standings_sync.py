from __future__ import annotations

import json
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from standings_cache import StandingsFolderCache, extract_rows


@dataclass
class LeagueSpec:
    key: str
    sport: str
    competition: str
    region: str = ""
    season: str = "2026-27"
    provider: str = "espn_standings"
    slug: str = ""
    enabled: bool = True
    ttl_seconds: int = 3600


DEFAULT_SPECS: list[LeagueSpec] = [
    LeagueSpec("epl_2026_27", "football", "ENGLAND: Premier League", "ENG", "2026-27", "espn_standings", "eng.1"),
    LeagueSpec("bundesliga_2026_27", "football", "GERMANY: Bundesliga", "GER", "2026-27", "espn_standings", "ger.1"),
    LeagueSpec("serie_a_2026_27", "football", "ITALY: Serie A", "ITA", "2026-27", "espn_standings", "ita.1"),
    LeagueSpec("laliga_2026_27", "football", "SPAIN: LaLiga", "ESP", "2026-27", "espn_standings", "esp.1"),
    LeagueSpec("eredivisie_2026_27", "football", "NETHERLANDS: Eredivisie", "NED", "2026-27", "espn_standings", "ned.1"),
    LeagueSpec("tur_1_2026_27", "football", "TURKEY: Super Lig", "TUR", "2026-27", "espn_standings", "tur.1"),
    LeagueSpec("nba_standings_2026_27", "basketball", "USA: NBA", "USA", "2026-27", "espn_standings", "nba"),
]


class UnifiedStandingsManager:
    def __init__(self, cache: StandingsFolderCache, registry_filename: str = "registry.json") -> None:
        self.cache = cache
        self.registry_path = cache.cache_dir / registry_filename
        self.specs: dict[str, LeagueSpec] = self._load_or_init_registry()

    def _load_or_init_registry(self) -> dict[str, LeagueSpec]:
        if self.registry_path.exists():
            try:
                raw = json.loads(self.registry_path.read_text(encoding="utf-8"))
                if isinstance(raw, list) and raw:
                    specs = {item["key"]: LeagueSpec(**item) for item in raw if isinstance(item, dict) and "key" in item}
                    if specs:
                        return specs
            except (OSError, json.JSONDecodeError, TypeError):
                pass
        specs_list = list(DEFAULT_SPECS)
        self.save_registry(specs_list)
        return {s.key: s for s in specs_list}

    def save_registry(self, specs_list: list[LeagueSpec]) -> None:
        payload = [s.__dict__ for s in specs_list]
        self.registry_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    def _fetch_espn_standings(self, spec: LeagueSpec) -> list[dict[str, Any]]:
        if not spec.slug:
            return []
        sport_path = "basketball" if spec.sport == "basketball" else "soccer"
        url = f"https://site.api.espn.com/apis/v2/sports/{sport_path}/{spec.slug}/standings"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))

        rows: list[dict[str, Any]] = []
        children = data.get("children") or []
        groups = children if children else [data]
        for grp in groups:
            entries = ((grp.get("standings") or {}).get("entries")) or []
            for idx, item in enumerate(entries, start=1):
                team = item.get("team") or {}
                name = team.get("displayName") or team.get("shortDisplayName") or ""
                if not name:
                    continue
                stats = {s.get("name"): s.get("value") for s in (item.get("stats") or []) if isinstance(s, dict)}
                pts = float(stats.get("points") or stats.get("winPercent") or 0.0)
                rows.append(
                    {
                        "rank": idx,
                        "team": name,
                        "points": pts,
                        "strength_index": round(min(100.0, max(1.0, 50.0 + (pts * 0.5))), 2),
                        "intensity_index": round(float(stats.get("gamesPlayed") or 0.0), 2),
                    }
                )
        return rows

    def sync_spec(self, spec: LeagueSpec, force: bool = False) -> dict[str, Any]:
        existing = self.cache.inspect_entry(spec.key)
        if not force and existing and extract_rows(existing):
            fetched_at = float(existing.get("fetched_at") or 0.0)
            if (time.time() - fetched_at) < spec.ttl_seconds:
                return {"key": spec.key, "status": "cached", "rows": len(extract_rows(existing))}

        try:
            rows = self._fetch_espn_standings(spec) if spec.provider == "espn_standings" else extract_rows(existing)
            unified_table = {"entries": rows, "updated_at": time.time()}
            metrics = {"row_count": len(rows)}
            enrichment = existing.get("enrichment") if isinstance(existing, dict) else {}

            self.cache.put_entry(
                spec.key,
                {
                    "sport": spec.sport,
                    "competition": spec.competition,
                    "region": spec.region,
                    "season": spec.season,
                    "provider": spec.provider,
                    "rows": rows,
                    "unified_table": unified_table,
                    "metrics": metrics,
                    "enrichment": enrichment if isinstance(enrichment, dict) else {},
                    "raw": None,
                },
            )
            return {"key": spec.key, "status": "synced", "rows": len(rows)}
        except Exception as exc:
            fallback_rows = extract_rows(existing)
            return {
                "key": spec.key,
                "status": "error",
                "error": str(exc),
                "fallback_rows": len(fallback_rows),
            }

    def sync_all(self, sport: str | None = None, force: bool = False) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for spec in self.specs.values():
            if not spec.enabled:
                continue
            if sport and spec.sport != sport:
                continue
            results.append(self.sync_spec(spec, force=force))
        return results
