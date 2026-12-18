from __future__ import annotations

import argparse
import json
import re
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from seed_predictors_from_cache import (
    FootballSplitPredictor,
    init_basketball_predictor_from_cache,
    init_football_predictor_from_cache,
    init_tennis_predictor_from_cache,
)
from standings_cache import StandingsFolderCache
from standings_gate import filter_fixture_competitions_with_tables
from unified_standings_sync import UnifiedStandingsManager

TEAM_ALIASES: dict[str, str] = {
    "man utd": "Manchester United",
    "manchester utd": "Manchester United",
    "man city": "Manchester City",
    "tottenham": "Tottenham Hotspur",
    "wolves": "Wolverhampton Wanderers",
    "newcastle": "Newcastle United",
    "west ham": "West Ham United",
    "nottingham": "Nottingham Forest",
    "b. monchengladbach": "Borussia Monchengladbach",
    "fc koln": "1. FC Koln",
    "mainz": "1. FSV Mainz 05",
    "dortmund": "Borussia Dortmund",
    "leverkusen": "Bayer 04 Leverkusen",
    "inter": "Inter Milan",
    "ac milan": "AC Milan",
    "as roma": "AS Roma",
    "atl. madrid": "Atletico Madrid",
    "dep. a coruna": "Deportivo La Coruna",
    "din. zagreb": "Dinamo Zagreb",
    "rangers int'l": "Enugu Rangers",
}

COMPETITION_ALIASES: dict[str, list[str]] = {
    "ENGLAND: Premier League": ["epl_2026_27", "premier_league_2026_27"],
    "GERMANY: Bundesliga": ["bundesliga_2026_27"],
    "ITALY: Serie A": ["serie_a_2026_27"],
    "SPAIN: LaLiga": ["laliga_2026_27"],
    "NETHERLANDS: Eredivisie": ["eredivisie_2026_27", "eredivisie_bottom_2026_27"],
    "TURKEY: Super Lig": ["tur_1_2026_27", "super_lig_2026_27"],
    "NIGERIA: NPFL": ["npfl_2026_27"],
    "USA: MLS - Play Offs": ["usa_1_2026"],
    "USA: NBA": ["nba_standings_2026_27", "nba_east_2026_27", "nba_west_2026_27"],
    "ATP Rankings": ["atp_rankings_2026"],
    "WTA Rankings": ["wta_rankings_2026"],
}

DEFAULT_ALIASES_FILENAME = "aliases.json"
COVERAGE_TIERS = ("FULL_SPLIT", "UNIFIED_ONLY", "UNSEEDED")


def load_aliases(
    cache_dir: str | Path = "sports_standings_store",
    base_aliases: dict[str, str] | None = None,
) -> dict[str, str]:
    """Merge built-in TEAM_ALIASES with optional sports_standings_store/aliases.json."""
    merged: dict[str, str] = {
        str(k).strip().lower(): str(v).strip()
        for k, v in (base_aliases if base_aliases is not None else TEAM_ALIASES).items()
    }
    alias_path = Path(cache_dir) / DEFAULT_ALIASES_FILENAME
    if alias_path.exists():
        try:
            data = json.loads(alias_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = None
        if isinstance(data, dict):
            for raw_key, canonical in data.items():
                key = str(raw_key).strip().lower()
                if key and canonical is not None:
                    merged[key] = str(canonical).strip()
    return merged


@dataclass
class ScanSignal:
    date: str
    sport: str
    competition: str
    kickoff: str
    home: str
    away: str
    home_elo: float
    away_elo: float
    elo_diff: float
    p_home: float
    p_away: float
    edge_vs_fair: float
    coverage: str
    implied_decimal_home: float | None = None
    market_odds_home: float | None = None
    market_edge: float | None = None


def _norm_name(name: str, aliases: dict[str, str] | None = None) -> str:
    cleaned = re.sub(r"\s+\([A-Za-z]+\)$", "", name.strip()).lower()
    cleaned = re.sub(r"[^a-z0-9.' ]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    lookup = aliases if aliases is not None else TEAM_ALIASES
    return lookup.get(cleaned, cleaned)


def _resolve_rating_key(
    mapping: dict[str, float],
    name: str,
    aliases: dict[str, str] | None = None,
) -> tuple[str | None, float | None]:
    if name in mapping:
        return name, float(mapping[name])
    target = _norm_name(name, aliases=aliases)
    for k, v in mapping.items():
        if _norm_name(k, aliases=aliases) == target:
            return k, float(v)
    return None, None


def _score_football_fixture(
    predictor: FootballSplitPredictor,
    date_label: str,
    competition: str,
    kickoff: str,
    home: str,
    away: str,
    market_odds_home: float | None = None,
    aliases: dict[str, str] | None = None,
) -> ScanSignal:
    h_key, h_elo = _resolve_rating_key(predictor.home_elo, home, aliases=aliases)
    a_key, a_elo = _resolve_rating_key(predictor.away_elo, away, aliases=aliases)

    h_rating = h_elo if h_elo is not None else float(predictor.base_elo)
    a_rating = a_elo if a_elo is not None else float(predictor.base_elo)

    probs = predictor.predict_proba(h_key or home, a_key or away)
    p_home = float(probs["home"])
    p_away = float(probs["away"])

    has_home_split = bool(h_key and h_key in predictor.home_k_factors)
    has_away_split = bool(a_key and a_key in predictor.away_k_factors)

    if h_key is not None and a_key is not None:
        coverage = "FULL_SPLIT" if (has_home_split and has_away_split) else "UNIFIED_ONLY"
    else:
        coverage = "UNSEEDED"

    implied_dec = round(1.0 / p_home, 3) if p_home > 0 else None
    market_edge = None
    if market_odds_home and market_odds_home > 1.0:
        market_edge = round(p_home - (1.0 / market_odds_home), 4)

    return ScanSignal(
        date=date_label,
        sport="football",
        competition=competition,
        kickoff=kickoff,
        home=home,
        away=away,
        home_elo=round(h_rating, 2),
        away_elo=round(a_rating, 2),
        elo_diff=round(h_rating - a_rating, 2),
        p_home=round(p_home, 4),
        p_away=round(p_away, 4),
        edge_vs_fair=round(p_home - 0.5, 4),
        coverage=coverage,
        implied_decimal_home=implied_dec,
        market_odds_home=market_odds_home,
        market_edge=market_edge,
    )


def _finalize_competition_coverage(comp_stats: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    ordered: dict[str, dict[str, Any]] = {}
    for comp_name in sorted(comp_stats.keys()):
        row = comp_stats[comp_name]
        total = int(row["total"])
        seeded = int(row["full_split"]) + int(row["unified_only"])
        row["seeded_count"] = seeded
        row["coverage_pct"] = round((seeded / total) * 100.0, 1) if total > 0 else 0.0
        row["full_split_pct"] = round((int(row["full_split"]) / total) * 100.0, 1) if total > 0 else 0.0
        ordered[comp_name] = row
    return ordered


def scan_cached_fixtures(
    cache_dir: str = "sports_standings_store",
    fixture_key: str = "fixtures_2026_12_20",
    competitions_filter: set[str] | None = None,
    min_abs_elo_diff: float = 0.0,
    min_market_edge: float | None = None,
    include_unseeded: bool = False,
    require_standings: bool = True,
    odds_map: dict[str, float] | None = None,
) -> dict[str, Any]:
    cache = StandingsFolderCache(cache_dir=cache_dir, ttl_seconds=3600)
    mgr = UnifiedStandingsManager(cache=cache)
    aliases = load_aliases(cache_dir=cache_dir)

    entry = cache.inspect_entry(fixture_key)
    if not entry:
        raise FileNotFoundError(f"Fixture key '{fixture_key}' not found in {cache_dir}")

    payload = entry.get("fixtures") or entry.get("raw") or {}
    raw_comps = payload.get("competitions") if isinstance(payload, dict) else {}
    if not isinstance(raw_comps, dict):
        raw_comps = {}
    date_label = str(payload.get("date") or fixture_key)

    if require_standings:
        comps, dropped_no_table = filter_fixture_competitions_with_tables(
            cache=cache,
            mgr=mgr,
            competitions=raw_comps,
            aliases=COMPETITION_ALIASES,
        )
    else:
        comps = raw_comps
        dropped_no_table = []

    fb_pred = init_football_predictor_from_cache(cache, manager=mgr)
    _ = init_basketball_predictor_from_cache(cache, manager=mgr)
    _ = init_tennis_predictor_from_cache(cache, manager=mgr)

    odds_lookup = {_norm_name(k, aliases=aliases): float(v) for k, v in (odds_map or {}).items()}
    tiers_raw: dict[str, list[ScanSignal]] = {tier: [] for tier in COVERAGE_TIERS}
    comp_stats: dict[str, dict[str, Any]] = {}
    signals: list[ScanSignal] = []
    skipped_status = 0
    total_scheduled = 0

    for comp_name, comp_obj in comps.items():
        if competitions_filter and comp_name not in competitions_filter:
            continue

        bucket = comp_stats.setdefault(
            comp_name,
            {
                "total": 0,
                "full_split": 0,
                "unified_only": 0,
                "unseeded": 0,
                "seeded_count": 0,
                "coverage_pct": 0.0,
                "full_split_pct": 0.0,
            },
        )

        by_kickoff = (comp_obj or {}).get("by_kickoff") or {}
        for kickoff, matches in by_kickoff.items():
            for m in matches:
                if str(m.get("status", "scheduled")).lower() != "scheduled":
                    skipped_status += 1
                    continue
                home = str(m.get("home") or "").strip()
                away = str(m.get("away") or "").strip()
                if not home or not away:
                    continue

                total_scheduled += 1
                bucket["total"] += 1

                match_key = _norm_name(f"{home} - {away}", aliases=aliases)
                market_odds = odds_lookup.get(match_key)

                sig = _score_football_fixture(
                    predictor=fb_pred,
                    date_label=date_label,
                    competition=comp_name,
                    kickoff=kickoff,
                    home=home,
                    away=away,
                    market_odds_home=market_odds,
                    aliases=aliases,
                )

                tiers_raw[sig.coverage].append(sig)
                if sig.coverage == "FULL_SPLIT":
                    bucket["full_split"] += 1
                elif sig.coverage == "UNIFIED_ONLY":
                    bucket["unified_only"] += 1
                else:
                    bucket["unseeded"] += 1

                if not include_unseeded and sig.coverage == "UNSEEDED":
                    continue
                if abs(sig.elo_diff) < min_abs_elo_diff:
                    continue
                if min_market_edge is not None:
                    if sig.market_edge is None or sig.market_edge < min_market_edge:
                        continue
                signals.append(sig)

    signals.sort(key=lambda s: (s.market_edge if s.market_edge is not None else abs(s.elo_diff)), reverse=True)

    tiers_serialized = {tier: [asdict(s) for s in items] for tier, items in tiers_raw.items()}
    coverage_by_competition = _finalize_competition_coverage(comp_stats)

    tier_counts = {tier: len(tiers_raw[tier]) for tier in COVERAGE_TIERS}
    seeded_total = tier_counts["FULL_SPLIT"] + tier_counts["UNIFIED_ONLY"]

    return {
        "generated_at": time.time(),
        "fixture_key": fixture_key,
        "require_standings": require_standings,
        "total_scheduled_fixtures": total_scheduled,
        "signal_count": len(signals),
        "skipped_non_scheduled": skipped_status,
        "dropped_no_table_count": len(dropped_no_table),
        "dropped_no_table_competitions": dropped_no_table,
        "tier_counts": tier_counts,
        "coverage_summary": {
            "competitions": len(coverage_by_competition),
            "seeded_fixtures": seeded_total,
            "seeded_pct": round((seeded_total / total_scheduled) * 100.0, 1) if total_scheduled else 0.0,
            "full_split_pct": round((tier_counts["FULL_SPLIT"] / total_scheduled) * 100.0, 1) if total_scheduled else 0.0,
        },
        "coverage_by_competition": coverage_by_competition,
        "tiers": tiers_serialized,
        "signals": [asdict(s) for s in signals],
    }


def format_telegram_digest(
    report: dict[str, Any],
    limit: int = 12,
    coverage_limit: int = 15,
) -> str:
    tc = report.get("tier_counts") or {}
    dropped_count = int(report.get("dropped_no_table_count") or 0)
    lines = [
        f"Scanner Digest ({report['fixture_key']}) - {report['signal_count']} filtered / {report.get('total_scheduled_fixtures', 0)} scheduled",
        (
            f"Tiers: FULL_SPLIT={tc.get('FULL_SPLIT', 0)} | "
            f"UNIFIED_ONLY={tc.get('UNIFIED_ONLY', 0)} | "
            f"UNSEEDED={tc.get('UNSEEDED', 0)} | "
            f"DROPPED_NO_TABLE={dropped_count}"
        ),
    ]
    for s in report["signals"][:limit]:
        edge_txt = f" edge={s['market_edge']:+.1%}" if s["market_edge"] is not None else ""
        lines.append(
            f"{s['kickoff']} [{s['coverage']}] {s['home']} vs {s['away']} "
            f"| dElo={s['elo_diff']:+.1f} pH={s['p_home']:.0%}{edge_txt}"
        )

    cov = report.get("coverage_by_competition") or {}
    if cov:
        lines.append("")
        lines.append("Coverage by Competition (top seeded/active):")
        ranked = sorted(
            cov.items(),
            key=lambda kv: (kv[1]["seeded_count"], kv[1]["total"]),
            reverse=True,
        )
        for comp_name, st in ranked[:coverage_limit]:
            lines.append(
                f"- {comp_name}: {st['coverage_pct']}% seeded "
                f"(SPLIT={st['full_split']}, UNI={st['unified_only']}, UNSEEDED={st['unseeded']}/{st['total']})"
            )
        if len(ranked) > coverage_limit:
            lines.append(f"... {len(ranked) - coverage_limit} more competitions")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Scan cached fixtures with standings gate and 3-tier coverage.")
    parser.add_argument("--cache-dir", default="sports_standings_store")
    parser.add_argument("--fixture-key", default="fixtures_2026_12_20")
    parser.add_argument("--league", action="append", help="Filter to exact competition name (repeatable)")
    parser.add_argument("--min-elo-diff", type=float, default=0.0)
    parser.add_argument("--min-market-edge", type=float, default=None)
    parser.add_argument("--include-unseeded", action="store_true")
    parser.add_argument("--allow-no-table", action="store_true", help="Include competitions without cached standings tables")
    parser.add_argument("--odds-json", help="Optional JSON dict of {'home - away': decimal_odds}")
    parser.add_argument("--out", help="Optional path to write JSON scan report")
    parser.add_argument("--digest-out", help="Optional path to write Telegram-ready text digest")
    parser.add_argument("--coverage-limit", type=int, default=20)
    args = parser.parse_args()

    odds_map = json.loads(Path(args.odds_json).read_text(encoding="utf-8")) if args.odds_json else None
    report = scan_cached_fixtures(
        cache_dir=args.cache_dir,
        fixture_key=args.fixture_key,
        competitions_filter=set(args.league) if args.league else None,
        min_abs_elo_diff=args.min_elo_diff,
        min_market_edge=args.min_market_edge,
        include_unseeded=args.include_unseeded,
        require_standings=not args.allow_no_table,
        odds_map=odds_map,
    )

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    digest = format_telegram_digest(report, coverage_limit=args.coverage_limit)
    if args.digest_out:
        d_path = Path(args.digest_out)
        d_path.parent.mkdir(parents=True, exist_ok=True)
        d_path.write_text(digest, encoding="utf-8")

    print(digest)


if __name__ == "__main__":
    main()
