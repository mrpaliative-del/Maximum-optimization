from __future__ import annotations

from typing import Any

from standings_cache import StandingsFolderCache, extract_rows
from standings_gate import entry_has_table
from unified_standings_sync import UnifiedStandingsManager


def build_coverage_report(
    cache: StandingsFolderCache,
    fixture_key: str = "fixtures_2026_12_20",
) -> dict[str, Any]:
    entry = cache.inspect_entry(fixture_key)
    if not entry:
        raise FileNotFoundError(f"Fixture key '{fixture_key}' not found in {cache.cache_dir}")

    payload = entry.get("fixtures") or entry.get("raw") or {}
    comps = payload.get("competitions") if isinstance(payload, dict) else {}
    if not isinstance(comps, dict):
        comps = {}

    mgr = UnifiedStandingsManager(cache=cache)
    by_comp_norm = {
        str(spec.competition).strip().lower(): key
        for key, spec in mgr.specs.items()
        if spec.competition
    }

    report_comps: dict[str, dict[str, Any]] = {}
    backed_competitions = 0
    total_fixtures = 0
    backed_fixtures = 0

    for comp_name, comp_obj in comps.items():
        fixture_count = int((comp_obj or {}).get("fixture_count") or 0)
        matched_key = by_comp_norm.get(comp_name.strip().lower())
        has_table = bool(matched_key and entry_has_table(cache, matched_key))
        table_rows = len(extract_rows(cache.inspect_entry(matched_key))) if matched_key else 0

        total_fixtures += fixture_count
        if has_table:
            backed_competitions += 1
            backed_fixtures += fixture_count

        report_comps[comp_name] = {
            "fixtures": fixture_count,
            "registry_key": matched_key,
            "has_table": has_table,
            "table_rows": table_rows,
        }

    total_comps = len(comps)
    return {
        "fixture_key": fixture_key,
        "competitions_total": total_comps,
        "competitions_with_table": backed_competitions,
        "competition_coverage_pct": round((backed_competitions / total_comps) * 100.0, 1) if total_comps else 0.0,
        "fixtures_total": total_fixtures,
        "fixtures_with_table": backed_fixtures,
        "fixture_coverage_pct": round((backed_fixtures / total_fixtures) * 100.0, 1) if total_fixtures else 0.0,
        "competitions": report_comps,
    }
