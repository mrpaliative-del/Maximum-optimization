import json
import os
import urllib.error
import urllib.request
from datetime import datetime, timezone

FB_MIN_ODDS = 1.28
FB_MIN_SPREAD_1 = 3
FB_MIN_SPREAD_1X = 2
FB_MIN_SPREAD_O15 = 2
FB_MIN_PROB_1 = 68
FB_MIN_PROB_1X = 70
FB_MIN_PROB_O15 = 74

BB_MIN_ODDS = 1.28
BB_MIN_MARGIN = 6.0
BB_SHRINKAGE = 0.78
BB_MIN_PROB = 68


def _norm_key(name: str) -> str:
  cleaned = "".join(
      ch.lower() if (ch.isalnum() or ch.isspace()) else " "
      for ch in str(name or "")
  )
  tokens = [
      t
      for t in cleaned.split()
      if t
      not in {
          "fc",
          "cf",
          "sc",
          "ac",
          "as",
          "fk",
          "sk",
          "nk",
          "utd",
          "united",
          "city",
          "town",
          "club",
      }
  ]
  return " ".join(tokens) if tokens else " ".join(cleaned.split())


def load_verified_fixtures(path: str) -> dict:
  if not os.path.exists(path):
    return {
        "team_audit_inputs": [],
        "match_log_entries": [],
        "fixtures": [],
    }
  with open(path, "r", encoding="utf-8") as f:
    data = json.load(f)
  return data if isinstance(data, dict) else {}


def load_ledger(path: str) -> dict:
  if not os.path.exists(path):
    return {"seen_fixture_ids": [], "runs": []}
  try:
    with open(path, "r", encoding="utf-8") as f:
      data = json.load(f)
    if isinstance(data, dict):
      data.setdefault("seen_fixture_ids", [])
      data.setdefault("runs", [])
      return data
  except (OSError, json.JSONDecodeError):
    pass
  return {"seen_fixture_ids": [], "runs": []}


def save_ledger(path: str, ledger: dict) -> None:
  parent = os.path.dirname(path)
  if parent:
    os.makedirs(parent, exist_ok=True)
  with open(path, "w", encoding="utf-8") as f:
    json.dump(ledger, f, indent=2)


def build_team_lookup(audit_inputs: list[dict]) -> dict[str, dict]:
  lookup = {}
  for item in audit_inputs:
    sport = str(item.get("sport") or "").strip().lower()
    team = str(item.get("team") or "").strip()
    norm = str(item.get("normalized_key") or _norm_key(team)).strip().lower()
    if not team or not norm:
      continue
    lookup[f"{sport}:{norm}"] = item
    lookup[f"{sport}:{_norm_key(team)}"] = item
  return lookup


def evaluate_fixture(fx: dict, lookup: dict[str, dict]) -> dict:
  fx_id = str(fx.get("fixture_id") or "").strip()
  sport = str(fx.get("sport") or "").strip().lower()
  league = str(fx.get("league") or "").strip()
  home = str(fx.get("home_team") or "").strip()
  away = str(fx.get("away_team") or "").strip()
  odds = fx.get("odds") or {}

  h_rec = lookup.get(f"{sport}:{_norm_key(home)}")
  a_rec = lookup.get(f"{sport}:{_norm_key(away)}")
  if not h_rec or not a_rec:
    return {
        "fixture_id": fx_id,
        "sport": sport,
        "league": league,
        "match": f"{home} vs {away}",
        "qualified": False,
        "reason": "Missing standings/rating",
    }

  if sport == "football":
    h_gd = int(h_rec.get("gd", 0))
    a_gd = int(a_rec.get("gd", 0))
    h_elo = float(h_rec.get("elo", 1500.0))
    a_elo = float(a_rec.get("elo", 1500.0))
    o1 = float(odds.get("home") or 0.0)
    ox = float(odds.get("draw") or 0.0)

    if not (h_gd >= 0 and a_gd < 0):
      return {
          "fixture_id": fx_id,
          "sport": sport,
          "league": league,
          "match": f"{home} vs {away}",
          "qualified": False,
          "reason": f"GD gate ({h_gd} vs {a_gd})",
      }

    spread = h_gd - a_gd
    gd_prob = max(52.0, min(95.0, 50.0 + spread * 2.2 + h_gd * 0.6))
    elo_prob = 100.0 / (1.0 + 10.0 ** (-(h_elo - a_elo) / 400.0))
    prob = round(gd_prob * 0.72 + elo_prob * 0.28)

    candidates = []
    if o1 >= FB_MIN_ODDS and spread >= FB_MIN_SPREAD_1 and prob >= FB_MIN_PROB_1:
      candidates.append(("1", round(o1, 2), prob))
    if o1 > 1.0 and ox > 1.0:
      odd_1x = 1.0 / ((1.0 / o1) + (1.0 / ox))
      if (
          odd_1x >= FB_MIN_ODDS
          and spread >= FB_MIN_SPREAD_1X
          and prob >= FB_MIN_PROB_1X
      ):
        candidates.append(("1X", round(odd_1x, 2), prob))
    o15_prob = min(94, prob + 2)
    if (
        o1 >= FB_MIN_ODDS
        and spread >= FB_MIN_SPREAD_O15
        and o15_prob >= FB_MIN_PROB_O15
    ):
      candidates.append(("Over 1.5", round(o1, 2), o15_prob))

    if not candidates:
      return {
          "fixture_id": fx_id,
          "sport": sport,
          "league": league,
          "match": f"{home} vs {away}",
          "qualified": False,
          "reason": f"Below gate (spread={spread}, prob={prob}%)",
      }

    candidates.sort(key=lambda c: (c[2], c[1]), reverse=True)
    mkt, odd_val, p_val = candidates[0]
    return {
        "fixture_id": fx_id,
        "sport": sport,
        "league": league,
        "match": f"{home} vs {away}",
        "qualified": True,
        "market": mkt,
        "odd": odd_val,
        "prob": p_val,
    }

  if sport == "basketball":
    h_net = float(h_rec.get("net_rating", h_rec.get("net", 0.0)))
    a_net = float(a_rec.get("net_rating", a_rec.get("net", 0.0)))
    o1 = float(odds.get("home") or 0.0)
    o2 = float(odds.get("away") or 0.0)
    if o1 <= 1.0 or o2 <= 1.0:
      return {
          "fixture_id": fx_id,
          "sport": sport,
          "league": league,
          "match": f"{home} vs {away}",
          "qualified": False,
          "reason": "Missing moneyline odds",
      }

    fav_home = o1 <= o2
    fav_odd = min(o1, o2)
    raw_margin = (h_net - a_net) if fav_home else (a_net - h_net)
    shrunk_margin = round(raw_margin * BB_SHRINKAGE, 2)
    prob = min(92, max(50, round(60.0 + shrunk_margin * 1.15)))

    if (
        fav_odd < BB_MIN_ODDS
        or shrunk_margin < BB_MIN_MARGIN
        or prob < BB_MIN_PROB
    ):
      return {
          "fixture_id": fx_id,
          "sport": sport,
          "league": league,
          "match": f"{home} vs {away}",
          "qualified": False,
          "reason": (
              f"Below gate (margin={shrunk_margin}, odd={fav_odd}, prob={prob}%)"
          ),
      }

    return {
        "fixture_id": fx_id,
        "sport": sport,
        "league": league,
        "match": f"{home} vs {away}",
        "qualified": True,
        "market": "1" if fav_home else "2",
        "odd": round(fav_odd, 2),
        "prob": prob,
    }

  return {
      "fixture_id": fx_id,
      "sport": sport,
      "league": league,
      "match": f"{home} vs {away}",
      "qualified": False,
      "reason": f"Unsupported sport '{sport}'",
  }


def format_telegram_report(
    run_ts: str,
    audit_count: int,
    log_count: int,
    results: list[dict],
    new_qualified: list[dict],
) -> str:
  total_fx = len(results)
  qual_count = sum(1 for r in results if r.get("qualified"))
  lines = [
      "<b>Multi-Sport Scanner v2.1 Audit</b>",
      f"Run: <code>{run_ts}</code>",
      (
          f"Audit Teams: <b>{audit_count}</b> | Match Logs:"
          f" <b>{log_count}</b> | Fixtures: <b>{total_fx}</b> | Qualified:"
          f" <b>{qual_count}</b> (New: <b>{len(new_qualified)}</b>)"
      ),
  ]

  if new_qualified:
    lines.append("\n<b>New Qualified Picks:</b>")
    for item in new_qualified:
      lines.append(
          f"• [{item['sport'].upper()}] {item['match']} "
          f"<code>@{item['market']}:{item['odd']:.2f}</code> ({item['prob']}%)"
      )
  else:
    lines.append("\nNo new qualified picks in this run.")

  non_qual = [r for r in results if not r.get("qualified")]
  if non_qual:
    lines.append("\n<b>Filtered / Audit Notes:</b>")
    for item in non_qual[:8]:
      lines.append(f"• {item['match']} — {item['reason']}")

  return "\n".join(lines)


def send_telegram_message(text: str) -> bool:
  token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
  chat_id = (os.getenv("TELEGRAM_CHAT_ID") or "").strip()
  if not token or not chat_id:
    print(
        "[INFO] TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID not set; skipping"
        " Telegram send"
    )
    return False

  url = f"https://api.telegram.org/bot{token}/sendMessage"
  payload = json.dumps({
      "chat_id": chat_id,
      "text": text,
      "parse_mode": "HTML",
      "disable_web_page_preview": True,
  }).encode("utf-8")

  req = urllib.request.Request(
      url,
      data=payload,
      headers={"Content-Type": "application/json"},
      method="POST",
  )
  try:
    with urllib.request.urlopen(req, timeout=15) as resp:
      body = json.loads(resp.read().decode("utf-8"))
      ok = bool(body.get("ok"))
      print(f"[INFO] Telegram send status: {ok}")
      return ok
  except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
    print(f"[WARN] Telegram send failed: {exc}")
    return False


def main() -> None:
  fixtures_path = os.getenv("FIXTURES_JSON", "verified_fixtures.json")
  ledger_path = os.getenv("LEDGER_PATH", "daily_ledger.json")

  payload = load_verified_fixtures(fixtures_path)
  audit_inputs = payload.get("team_audit_inputs") or []
  match_logs = payload.get("match_log_entries") or []
  fixtures = payload.get("fixtures") or []

  lookup = build_team_lookup(audit_inputs)
  ledger = load_ledger(ledger_path)
  seen_ids = set(ledger.get("seen_fixture_ids") or [])

  results = [evaluate_fixture(fx, lookup) for fx in fixtures]
  new_qualified = []

  for r in results:
    fx_id = r.get("fixture_id") or ""
    if r.get("qualified") and fx_id and fx_id not in seen_ids:
      seen_ids.add(fx_id)
      new_qualified.append(r)

  run_ts = datetime.now(timezone.utc).isoformat()
  ledger["seen_fixture_ids"] = sorted(seen_ids)
  ledger["runs"] = (ledger.get("runs") or [])[-29:] + [{
      "timestamp": run_ts,
      "fixtures_evaluated": len(results),
      "qualified_total": sum(1 for r in results if r.get("qualified")),
      "new_qualified": [q.get("fixture_id") for q in new_qualified],
  }]
  save_ledger(ledger_path, ledger)

  report = format_telegram_report(
      run_ts=run_ts,
      audit_count=len(audit_inputs),
      log_count=len(match_logs),
      results=results,
      new_qualified=new_qualified,
  )
  print(report)
  send_telegram_message(report)


if __name__ == "__main__":
  main()
