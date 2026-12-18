from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse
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
PUBLIC_BASE_URL = (
    os.getenv("PUBLIC_BASE_URL")
    or os.getenv("RENDER_EXTERNAL_URL")
    or ""
).strip().rstrip("/")

app = FastAPI(title="Sports Scanner Service", version="1.0.0")


def _normalize_base_url(raw_url: str | None) -> str:
    val = (raw_url or "").strip().rstrip("/")
    if not val:
        return ""
    if not val.startswith(("http://", "https://")):
        return f"https://{val}"
    return val


def _resolve_base_url(request: Request | None = None) -> str:
    configured = _normalize_base_url(PUBLIC_BASE_URL)
    if configured:
        return configured
    if request is not None:
        return _normalize_base_url(str(request.base_url))
    return ""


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
def root(request: Request) -> dict[str, Any]:
    base = _resolve_base_url(request)
    routes = ["/health", "/coverage", "/sync", "/fixtures/ingest", "/scan", "/scanner", "/docs"]
    return {
        "service": "Sports Scanner Service",
        "status": "ok",
        "base_url": base or None,
        "routes": routes,
        "urls": {r: f"{base}{r}" for r in routes} if base else None,
    }


@app.get("/scanner", response_class=HTMLResponse)
def scanner_page(request: Request) -> str:
    default_base = _resolve_base_url(request)
    return f"""<!doctype html>
<html>
<head><meta charset="utf-8"><title>Scanner</title></head>
<body style="font-family:sans-serif;max-width:760px;margin:24px auto;padding:0 16px;">
  <h2>Sports Scanner</h2>
  <label>Render Base URL<br><input id="base" style="width:100%" value="{default_base}"></label><br><br>
  <label>API Key (optional)<br><input id="key" style="width:100%" type="password"></label><br><br>
  <label>Date Label<br><input id="date_label" style="width:100%" value="2026-12-18"></label><br><br>
  <button onclick="syncNow()">Sync Standings</button>
  <button onclick="scanNow()">Run Scan</button>
  <h3>Fixtures Text</h3>
  <textarea id="fixtures" rows="6" style="width:100%">ENGLAND: Premier League
15:00 Arsenal - Everton</textarea><br>
  <button onclick="ingestNow()">Ingest Fixtures</button>
  <pre id="out" style="background:#111;color:#0f0;padding:12px;overflow:auto;"></pre>
  <script>
    const baseEl = document.getElementById("base");
    if (!baseEl.value.trim()) baseEl.value = window.location.origin;
    const out = document.getElementById("out");
    function normBase() {{
      let v = baseEl.value.trim().replace(/\\/+$/, "");
      if (v && !/^https?:\\/\\//i.test(v)) v = "https://" + v;
      baseEl.value = v;
      return v || window.location.origin;
    }}
    const hdrs = () => {{
      const h = {{"Content-Type": "application/json"}};
      const k = document.getElementById("key").value.trim();
      if (k) h["X-API-Key"] = k;
      return h;
    }};
    async function syncNow() {{
      const r = await fetch(`${{normBase()}}/sync?prune_empty=true`, {{method:"POST", headers:hdrs()}});
      out.textContent = JSON.stringify(await r.json(), null, 2);
    }}
    async function ingestNow() {{
      const dateLabel = document.getElementById("date_label").value.trim() || "2026-12-18";
      const r = await fetch(`${{normBase()}}/fixtures/ingest`, {{
        method:"POST", headers:hdrs(),
        body: JSON.stringify({{date_label: dateLabel, raw_text: document.getElementById("fixtures").value}})
      }});
      out.textContent = JSON.stringify(await r.json(), null, 2);
    }}
    async function scanNow() {{
      const dateLabel = document.getElementById("date_label").value.trim() || "2026-12-18";
      const key = "fixtures_" + dateLabel.replace(/[^0-9A-Za-z]+/g, "_").replace(/^_+|_+$/g, "");
      const r = await fetch(`${{normBase()}}/scan`, {{
        method:"POST", headers:hdrs(),
        body: JSON.stringify({{fixture_key: key, include_unseeded: false}})
      }});
      const data = await r.json();
      out.textContent = data.telegram_digest || JSON.stringify(data, null, 2);
    }}
  </script>
</body>
</html>"""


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
