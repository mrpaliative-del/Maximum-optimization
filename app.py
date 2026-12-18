from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from auto_standings_trainer import train_cache_from_fixtures
from cache_fixtures_helper import save_fixtures_to_cache
from fixture_coverage_report import build_coverage_report
from fixture_scanner import format_telegram_digest, scan_cached_fixtures
from standings_cache import StandingsFolderCache
from standings_gate import prune_registry_without_tables
from unified_standings_sync import UnifiedStandingsManager

CACHE_DIR = os.getenv("CACHE_DIR", "sports_standings_store")
CACHE_TTL = int(os.getenv("CACHE_TTL_SECONDS", "3600"))
TRAIN_TTL = int(os.getenv("STANDINGS_TRAIN_TTL_SECONDS", "21600"))
TRAIN_MAX_PER_INGEST = int(os.getenv("STANDINGS_TRAIN_MAX_PER_INGEST", "12"))
API_KEY = os.getenv("SCANNER_API_KEY", "").strip()
TIMEZONE_NAME = os.getenv("SCANNER_TIMEZONE", "Africa/Lagos").strip() or "Africa/Lagos"
PUBLIC_BASE_URL = (
    os.getenv("PUBLIC_BASE_URL")
    or os.getenv("RENDER_EXTERNAL_URL")
    or ""
).strip().rstrip("/")

app = FastAPI(title="Sports Scanner Service", version="1.0.0")


def _zone() -> ZoneInfo:
    try:
        return ZoneInfo(TIMEZONE_NAME)
    except Exception:
        return ZoneInfo("UTC")


def _now_local() -> datetime:
    return datetime.now(_zone())


def _today_label() -> str:
    return _now_local().strftime("%Y-%m-%d")


def _date_to_fixture_key(date_label: str | None = None, key_prefix: str = "fixtures") -> str:
    raw = (date_label or "").strip() or _today_label()
    safe = "".join(ch if ch.isalnum() else "_" for ch in raw).strip("_")
    while "__" in safe:
        safe = safe.replace("__", "_")
    return f"{key_prefix}_{safe}" if safe else key_prefix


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
    date_label: str | None = None
    raw_text: str
    key_prefix: str = "fixtures"


class ScanRequest(BaseModel):
    fixture_key: str | None = None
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
    now_local = _now_local()
    return {
        "service": "Sports Scanner Service",
        "status": "ok",
        "timezone": TIMEZONE_NAME,
        "local_date": now_local.strftime("%Y-%m-%d"),
        "local_time": now_local.isoformat(),
        "utc_time": datetime.now(timezone.utc).isoformat(),
        "default_fixture_key": _date_to_fixture_key(),
        "base_url": base or None,
        "routes": routes,
        "urls": {r: f"{base}{r}" for r in routes} if base else None,
    }


@app.get("/scanner", response_class=HTMLResponse)
def scanner_page(request: Request) -> str:
    default_base = _resolve_base_url(request)
    today_label = _today_label()
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Sports Scanner</title>
  <style>
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      padding: 16px;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: #0b111b;
      color: #f1f5f9;
    }}
    .wrap {{ max-width: 540px; margin: 0 auto; }}
    .panel {{
      background: #131b29;
      border: 1px solid #243044;
      border-radius: 14px;
      padding: 16px;
      margin-bottom: 16px;
    }}
    label {{ display: block; font-size: 12px; color: #94a3b8; margin-bottom: 4px; }}
    input, textarea {{
      width: 100%;
      background: #0d1420;
      color: #e2e8f0;
      border: 1px solid #2c3a52;
      border-radius: 10px;
      padding: 10px 12px;
      font-size: 14px;
      margin-bottom: 12px;
    }}
    textarea {{ font-family: ui-monospace, monospace; font-size: 13px; resize: vertical; }}
    .btn-row {{ display: flex; flex-wrap: wrap; gap: 8px; margin-top: 4px; }}
    button {{
      border: none;
      border-radius: 10px;
      padding: 10px 16px;
      font-size: 14px;
      font-weight: 600;
      cursor: pointer;
      transition: opacity 0.15s ease;
    }}
    button:disabled {{ opacity: 0.55; cursor: wait; }}
    .btn-primary {{ background: #10b981; color: #052e16; }}
    .btn-secondary {{ background: #263349; color: #f1f5f9; }}
    .btn-clear {{ background: #1e293b; color: #cbd5e1; }}
    .status-line {{ font-size: 13px; color: #94a3b8; margin-bottom: 6px; }}
    .count-line {{ font-size: 14px; font-weight: 600; color: #e2e8f0; margin-bottom: 12px; }}
    .card {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      background: #102a2e;
      border: 1px solid #1e4d4f;
      border-radius: 12px;
      padding: 14px;
      margin-bottom: 10px;
    }}
    .match-title {{ font-size: 16px; font-weight: 700; color: #f8fafc; margin-bottom: 4px; }}
    .match-meta {{ font-size: 13px; color: #94a3b8; line-height: 1.4; }}
    .badges {{ display: flex; align-items: center; gap: 8px; flex-shrink: 0; }}
    .pick-badge {{
      background: #1e3a5f;
      color: #93c5fd;
      border-radius: 8px;
      padding: 5px 10px;
      font-size: 13px;
      font-weight: 700;
    }}
    .prob-pill {{
      background: #115e59;
      color: #6ee7b7;
      border-radius: 999px;
      padding: 5px 11px;
      font-size: 13px;
      font-weight: 700;
    }}
    .error-box {{
      background: #3f1d1d;
      border: 1px solid #7f1d1d;
      color: #fecaca;
      border-radius: 10px;
      padding: 12px;
      font-size: 13px;
      white-space: pre-wrap;
    }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="panel">
      <h2 style="margin:0 0 12px;font-size:18px;">Sports Scanner</h2>
      <label>Render Base URL</label>
      <input id="base" value="{default_base}">
      <label>API Key (optional)</label>
      <input id="key" type="password" placeholder="SCANNER_API_KEY">
      <label>Fixtures Text (auto-keyed to today in {TIMEZONE_NAME})</label>
      <textarea id="fixtures" rows="6" placeholder="Paste Flashscore mobile fixture text here..."></textarea>
      <div class="btn-row">
        <button id="btnSyncScan" class="btn-primary" onclick="syncAndScan()">Sync &amp; Scan Qualified</button>
        <button id="btnScanCached" class="btn-secondary" onclick="scanCached()">Scan Cached</button>
        <button class="btn-clear" onclick="clearAll()">Clear</button>
      </div>
    </div>

    <div class="panel" id="resultsPanel">
      <div id="statusLine" class="status-line">Ready to scan ({today_label} • {TIMEZONE_NAME}).</div>
      <div id="countLine" class="count-line"></div>
      <div id="cards"></div>
    </div>
  </div>

  <script>
    const SERVER_TODAY = "{today_label}";
    const SERVER_TZ = "{TIMEZONE_NAME}";
    const baseEl = document.getElementById("base");
    if (!baseEl.value.trim()) baseEl.value = window.location.origin;

    const statusLine = document.getElementById("statusLine");
    const countLine = document.getElementById("countLine");
    const cardsEl = document.getElementById("cards");
    const btnSyncScan = document.getElementById("btnSyncScan");
    const btnScanCached = document.getElementById("btnScanCached");

    function normBase() {{
      let v = baseEl.value.trim().replace(/\\/+$/, "");
      if (v && !/^https?:\\/\\//i.test(v)) v = "https://" + v;
      baseEl.value = v;
      return v || window.location.origin;
    }}

    function hdrs() {{
      const h = {{"Content-Type": "application/json"}};
      const k = document.getElementById("key").value.trim();
      if (k) h["X-API-Key"] = k;
      return h;
    }}

    function getTodayLabel() {{
      try {{
        const parts = new Intl.DateTimeFormat("en-CA", {{
          timeZone: SERVER_TZ,
          year: "numeric",
          month: "2-digit",
          day: "2-digit"
        }}).formatToParts(new Date());
        const y = parts.find(p => p.type === "year")?.value;
        const m = parts.find(p => p.type === "month")?.value;
        const d = parts.find(p => p.type === "day")?.value;
        if (y && m && d) return `${{y}}-${{m}}-${{d}}`;
      }} catch (_) {{}}
      return SERVER_TODAY;
    }}

    function getFixtureKey() {{
      const safe = getTodayLabel().replace(/[^0-9A-Za-z]+/g, "_").replace(/^_+|_+$/g, "");
      return "fixtures_" + safe;
    }}

    function setBusy(busy, msg) {{
      btnSyncScan.disabled = busy;
      btnScanCached.disabled = busy;
      if (msg) statusLine.textContent = msg;
    }}

    function showError(msg) {{
      countLine.textContent = "";
      cardsEl.innerHTML = `<div class="error-box">${{msg}}</div>`;
    }}

    function extractItems(data) {{
      const candidates = [
        data.qualified,
        data.filtered,
        data.matches,
        data.results,
        data.signals,
        data.picks,
        data.candidates,
        data.qualifiers,
        data.report && data.report.qualified,
        data.report && data.report.matches,
        data.data && data.data.qualified,
        data.data && data.data.matches,
      ];
      for (const arr of candidates) {{
        if (Array.isArray(arr)) return arr;
      }}
      return [];
    }}

    function renderCards(data) {{
      const items = extractItems(data);
      const meta = data.meta || {{}};
      const keyUsed = data.fixture_key || getFixtureKey();
      if (meta.teams && meta.leagues) {{
        statusLine.textContent = `Synced (${{meta.teams}} teams across ${{meta.leagues}} leagues cached) — ${{keyUsed}}.`;
      }} else {{
        statusLine.textContent = `Scanned ${{keyUsed}} (${{SERVER_TZ}}) — showing qualified matches only.`;
      }}
      countLine.textContent = `${{items.length}} Qualified`;

      if (!items.length) {{
        const total = data.total_scheduled_fixtures ?? "?";
        const dropped = data.dropped_no_table_count ?? "?";
        const keys = Object.keys(data || {{}}).join(", ");
        cardsEl.innerHTML = `<div class="status-line">No qualified matches found (scheduled: ${{total}}, dropped_no_table: ${{dropped}}). keys: ${{keys || "none"}}</div>`;
        return;
      }}

      cardsEl.innerHTML = items.map(m => {{
        const title = m.match || `${{m.home || "?"}} vs ${{m.away || "?"}}`;
        const time = m.kickoff || m.time || "";
        const status = m.status || "Upcoming";
        const league = m.competition || m.league || "";
        const gd = m.gd_text || (m.home_gd !== undefined && m.away_gd !== undefined ? `GD ${{m.home_gd >= 0 ? "+" : ""}}${{m.home_gd}} vs ${{m.away_gd >= 0 ? "+" : ""}}${{m.away_gd}}` : "");
        const metaParts = [time ? `${{time}} (${{status}})` : status, league, gd].filter(Boolean).join(" • ");
        const pick = m.pick || m.market || m.selection || "1X";
        const rawProb = m.probability ?? m.confidence ?? m.prob;
        const prob = rawProb !== undefined ? (rawProb <= 1 ? Math.round(rawProb * 100) : Math.round(rawProb)) + "%" : "";

        return `
          <div class="card">
            <div>
              <div class="match-title">${{title}}</div>
              <div class="match-meta">${{metaParts}}</div>
            </div>
            <div class="badges">
              <span class="pick-badge">${{pick}}</span>
              ${{prob ? `<span class="prob-pill">${{prob}}</span>` : ""}}
            </div>
          </div>`;
      }}).join("");
    }}

    async function syncAndScan() {{
      setBusy(true, "Syncing standings...");
      cardsEl.innerHTML = "";
      try {{
        const base = normBase();
        const rSync = await fetch(`${{base}}/sync?prune_empty=true`, {{method: "POST", headers: hdrs()}});
        if (!rSync.ok) throw new Error(`Sync failed (HTTP ${{rSync.status}}): ${{await rSync.text()}}`);

        const rawText = document.getElementById("fixtures").value.trim();
        const today = getTodayLabel();
        let fixtureKey = "fixtures_" + today.replace(/[^0-9A-Za-z]+/g, "_");
        if (rawText) {{
          statusLine.textContent = `Ingesting & training cache for ${{today}}...`;
          const rIng = await fetch(`${{base}}/fixtures/ingest`, {{
            method: "POST",
            headers: hdrs(),
            body: JSON.stringify({{
              date_label: today,
              raw_text: rawText
            }})
          }});
          if (!rIng.ok) throw new Error(`Ingest failed (HTTP ${{rIng.status}}): ${{await rIng.text()}}`);
          const ingData = await rIng.json();
          fixtureKey = ingData.cache_key || fixtureKey;
          const tr = ingData.standings_training || {{}};
          statusLine.textContent = `Ingested ${{ingData.fixture_count ?? 0}} fixtures (trained: ${{tr.trained_count ?? 0}}, fresh: ${{tr.cached_fresh_count ?? 0}}). Scanning...`;
        }}

        const rScan = await fetch(`${{base}}/scan`, {{
          method: "POST",
          headers: hdrs(),
          body: JSON.stringify({{fixture_key: fixtureKey, include_unseeded: false}})
        }});
        if (!rScan.ok) throw new Error(`Scan failed (HTTP ${{rScan.status}}): ${{await rScan.text()}}`);
        renderCards(await rScan.json());
      }} catch (err) {{
        statusLine.textContent = "Error";
        showError(err.message);
      }} finally {{
        setBusy(false);
      }}
    }}

    async function scanCached() {{
      setBusy(true, "Scanning cached fixtures...");
      cardsEl.innerHTML = "";
      try {{
        const fixtureKey = getFixtureKey();
        const rScan = await fetch(`${{normBase()}}/scan`, {{
          method: "POST",
          headers: hdrs(),
          body: JSON.stringify({{fixture_key: fixtureKey, include_unseeded: false}})
        }});
        if (!rScan.ok) throw new Error(`Scan failed (HTTP ${{rScan.status}}): ${{await rScan.text()}}`);
        renderCards(await rScan.json());
      }} catch (err) {{
        statusLine.textContent = "Error";
        showError(err.message);
      }} finally {{
        setBusy(false);
      }}
    }}

    function clearAll() {{
      document.getElementById("fixtures").value = "";
      statusLine.textContent = `Ready to scan (${{getTodayLabel()}} • ${{SERVER_TZ}}).`;
      countLine.textContent = "";
      cardsEl.innerHTML = "";
    }}
  </script>
</body>
</html>"""


@app.get("/health")
def health() -> dict[str, Any]:
    store = _store()
    now_local = _now_local()
    return {
        "status": "ok",
        "timezone": TIMEZONE_NAME,
        "local_date": now_local.strftime("%Y-%m-%d"),
        "local_time": now_local.isoformat(),
        "default_fixture_key": _date_to_fixture_key(),
        "cache_dir": CACHE_DIR,
        "entries": len(store.list_entries()),
        "total_size_bytes": store.total_size_bytes(),
    }


@app.get("/coverage")
def coverage(fixture_key: str | None = None) -> dict[str, Any]:
    store = _store()
    resolved_key = (fixture_key or "").strip() or _date_to_fixture_key()
    try:
        return build_coverage_report(store, fixture_key=resolved_key)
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
        "synced_at_local": _now_local().isoformat(),
        "timezone": TIMEZONE_NAME,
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
    effective_date = (req.date_label or "").strip() or _today_label()
    try:
        key, parsed = save_fixtures_to_cache(
            store,
            raw_text=req.raw_text,
            date_label=effective_date,
            key_prefix=req.key_prefix,
        )
        training = train_cache_from_fixtures(
            cache_dir=CACHE_DIR,
            parsed_fixtures=parsed,
            ttl_seconds=max(CACHE_TTL, TRAIN_TTL),
            max_per_ingest=TRAIN_MAX_PER_INGEST,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"{type(exc).__name__}: {exc}",
        ) from exc
    return {
        "cache_key": key,
        "date_label": effective_date,
        "timezone": TIMEZONE_NAME,
        "competition_count": parsed["competition_count"],
        "fixture_count": parsed["fixture_count"],
        "standings_training": training,
    }


@app.post("/scan")
def run_scan(
    req: ScanRequest,
    x_api_key: str | None = Header(default=None),
) -> dict[str, Any]:
    _check_auth(x_api_key)
    resolved_key = (req.fixture_key or "").strip() or _date_to_fixture_key()
    try:
        report = scan_cached_fixtures(
            cache_dir=CACHE_DIR,
            fixture_key=resolved_key,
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
        "timezone": TIMEZONE_NAME,
        "scanned_at_local": _now_local().isoformat(),
        "telegram_digest": format_telegram_digest(report),
    }
