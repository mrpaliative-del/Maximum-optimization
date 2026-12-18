from __future__ import annotations

from typing import Any

from standings_cache import StandingsFolderCache, extract_rows
from unified_standings_sync import UnifiedStandingsManager


def entry_has_table(cache: StandingsFolderCache, key: str | None) -> bool:
    """Return True if the cached entry exists and has at least one standings row."""
    if not key:
        return False
    entry = cache.inspect_entry(key)
    return len(extract_rows(entry)) > 0


def _resolve_competition_key(
    comp_name: str,
    mgr: UnifiedStandingsManager,
    aliases: dict[str, list[str]] | None = None,
) -> str | None:
    if aliases:
        for candidate in aliases.get(comp_name, []):
            if candidate in mgr.specs:
                return candidate

    target = comp_name.strip().lower()
    for key, spec in mgr.specs.items():
        if str(spec.competition).strip().lower() == target:
            return key
    return None


def filter_fixture_competitions_with_tables(
    cache: StandingsFolderCache,
    mgr: UnifiedStandingsManager,
    competitions: dict[str, Any],
    aliases: dict[str, list[str]] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Keep only competitions whose registry key resolves to a non-empty cached table."""
    kept: dict[str, Any] = {}
    dropped: list[dict[str, Any]] = []

    for comp_name, comp_obj in (competitions or {}).items():
        reg_key = _resolve_competition_key(comp_name, mgr, aliases=aliases)
        has_table = entry_has_table(cache, reg_key)
        fixture_count = int((comp_obj or {}).get("fixture_count") or 0)

        if has_table:
            kept[comp_name] = comp_obj
        else:
            dropped.append(
                {
                    "competition": comp_name,
                    "registry_key": reg_key,
                    "fixture_count": fixture_count,
                    "reason": "no_cached_table",
                }
            )

    return kept, dropped


def prune_registry_without_tables(
    mgr: UnifiedStandingsManager,
    delete_specs: bool = False,
) -> dict[str, Any]:
    """Disable (or optionally remove) registry specs that currently have no cached rows."""
    affected: list[str] = []
    kept_specs = []

    for key, spec in list(mgr.specs.items()):
        has_table = entry_has_table(mgr.cache, key)
        if has_table:
            kept_specs.append(spec)
            continue

        affected.append(key)
        if delete_specs:
            mgr.specs.pop(key, None)
        else:
            spec.enabled = False
            kept_specs.append(spec)

    mgr.save_registry(kept_specs)
    return {
        "mode": "deleted" if delete_specs else "disabled",
        "affected_count": len(affected),
        "affected_keys": affected,
        "kept_count": len(kept_specs),
    }
