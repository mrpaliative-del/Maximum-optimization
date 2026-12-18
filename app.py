@app.get("/scanner", response_class=HTMLResponse)
def scanner_page(request: Request) -> str:
    default_base = _resolve_base_url(request)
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
      <label>Date Label</label>
      <input id="date_label" value="2026-12-20">
      <label>Fixtures Text</label>
      <textarea id="fixtures" rows="6" placeholder="Paste Flashscore mobile fixture text here..."></textarea>
      <div class="btn-row">
        <button id="btnSyncScan" class="btn-primary" onclick="syncAndScan()">Sync &amp; Scan Qualified</button>
        <button id="btnScanCached" class="btn-secondary" onclick="scanCached()">Scan Cached</button>
        <button class="btn-clear" onclick="clearAll()">Clear</button>
      </div>
    </div>

    <div class="panel" id="resultsPanel">
      <div id="statusLine" class="status-line">Ready to scan.</div>
      <div id="countLine" class="count-line"></div>
      <div id="cards"></div>
    </div>
  </div>

  <script>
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

    function getFixtureKey() {{
      const d = document.getElementById("date_label").value.trim() || "2026-12-20";
      return "fixtures_" + d.replace(/[^0-9A-Za-z]+/g, "_").replace(/^_+|_+$/g, "");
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

    function renderCards(data) {{
      const items = data.qualified || data.filtered || data.matches || data.results || [];
      const meta = data.meta || {{}};
      if (meta.teams && meta.leagues) {{
        statusLine.textContent = `Synced (${{meta.teams}} teams across ${{meta.leagues}} leagues cached) — showing qualified matches only.`;
      }} else {{
        statusLine.textContent = `Scanned ${{data.fixture_key || getFixtureKey()}} — showing qualified matches only.`;
      }}
      countLine.textContent = `${{items.length}} Qualified`;

      if (!items.length) {{
        cardsEl.innerHTML = `<div class="status-line">No qualified matches found.</div>`;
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
        let fixtureKey = getFixtureKey();
        if (rawText) {{
          statusLine.textContent = "Ingesting fixtures...";
          const rIng = await fetch(`${{base}}/fixtures/ingest`, {{
            method: "POST",
            headers: hdrs(),
            body: JSON.stringify({{
              date_label: document.getElementById("date_label").value.trim() || "2026-12-20",
              raw_text: rawText
            }})
          }});
          if (!rIng.ok) throw new Error(`Ingest failed (HTTP ${{rIng.status}}): ${{await rIng.text()}}`);
          const ingData = await rIng.json();
          fixtureKey = ingData.cache_key || fixtureKey;
        }}

        statusLine.textContent = "Running scan...";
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
        const rScan = await fetch(`${{normBase()}}/scan`, {{
          method: "POST",
          headers: hdrs(),
          body: JSON.stringify({{fixture_key: getFixtureKey(), include_unseeded: false}})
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
      statusLine.textContent = "Ready to scan.";
      countLine.textContent = "";
      cardsEl.innerHTML = "";
    }}
  </script>
</body>
</html>"""
