from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from cache_fixtures_helper import save_fixtures_to_cache
from fixture_coverage_report import build_coverage_report
from fixture_scanner import format_telegram_digest, scan_cached_fixtures
from standings_cache import StandingsFolderCache
from standings_gate import prune_registry_without_tables
from unified_standings_sync import UnifiedStandingsManager

CACHE_DIR = os.getenv("CACHE_DIR", "sports_standings_store")
CACHE_TTL = int(os.getenv("CACHE_TTL_SECONDS", "3600"))
API_KEY = os.getenv("SCANNER_API_KEY", "").strip()

app = FastAPI(title="Sports Scanner Service", version="1.0.0")


def _check_auth(x_api_key: str | None) -> None:
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid API key")


def _store() -> StandingsFolderCache:
    return StandingsFolderCache(cache_dir=CACHE_DIR, ttl_seconds=CACHE_TTL)


class FixtureIngestRequest(BaseModel):
    date_label: str
    raw_text: str
    key_prefix: str = "fixtures"


class ScanRequest(BaseModel):
    fixture_key: str = "fixtures_2026_12_20"
    leagues: list[str] | None = None
    min_elo_diff: float = 0.0
    min_market_edge: float | None = None
    include_unseeded: bool = False
    require_standings: bool = True
    odds_map: dict[str, float] | None = None


@app.get("/")
def root() -> dict[str, Any]:
    return {
        "service": "Sports Scanner Service",
        "status": "ok",
        "routes": ["/health", "/coverage", "/sync", "/fixtures/ingest", "/scan", "/docs"],
    }


@app.get("/health")
def health() -> dict[str, Any]:
    store = _store()
    return {
        "status": "ok",
        "cache_dir": CACHE_DIR,
        "entries": len(store.list_entries()),
        "total_size_bytes": store.total_size_bytes(),
    }


@app.get("/coverage")
def coverage(fixture_key: str = "fixtures_2026_12_20") -> dict[str, Any]:
    store = _store()
    try:
        return build_coverage_report(store, fixture_key=fixture_key)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/sync")
def sync_standings(
    sport: str | None = None,
    force: bool = False,
    prune_empty: bool = False,
    x_api_key: str | None = Header(default=None),
) -> dict[str, Any]:
    _check_auth(x_api_key)
    store = _store()
    mgr = UnifiedStandingsManager(cache=store)
    results = mgr.sync_all(sport=sport, force=force)
    pruned = prune_registry_without_tables(mgr, delete_specs=False) if prune_empty else None
    return {
        "synced": len(results),
        "results": results,
        "pruned": pruned,
    }


@app.post("/fixtures/ingest")
def ingest_fixtures(
    req: FixtureIngestRequest,
    x_api_key: str | None = Header(default=None),
) -> dict[str, Any]:
    _check_auth(x_api_key)
    store = _store()
    key, parsed = save_fixtures_to_cache(
        store,
        raw_text=req.raw_text,
        date_label=req.date_label,
        key_prefix=req.key_prefix,
    )
    return {
        "cache_key": key,
        "competition_count": parsed["competition_count"],
        "fixture_count": parsed["fixture_count"],
    }


@app.post("/scan")
def run_scan(
    req: ScanRequest,
    x_api_key: str | None = Header(default=None),
) -> dict[str, Any]:
    _check_auth(x_api_key)
    try:
        report = scan_cached_fixtures(
            cache_dir=CACHE_DIR,
            fixture_key=req.fixture_key,
            competitions_filter=set(req.leagues) if req.leagues else None,
            min_abs_elo_diff=req.min_elo_diff,
            min_market_edge=req.min_market_edge,
            include_unseeded=req.include_unseeded,
            require_standings=req.require_standings,
            odds_map=req.odds_map,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {
        **report,
        "telegram_digest": format_telegram_digest(report),
    }
