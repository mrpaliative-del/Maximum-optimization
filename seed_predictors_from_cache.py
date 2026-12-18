from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from standings_cache import StandingsFolderCache, extract_rows
from unified_standings_sync import UnifiedStandingsManager


@dataclass
class FootballSplitPredictor:
    base_elo: float = 1500.0
    home_elo: dict[str, float] = field(default_factory=dict)
    away_elo: dict[str, float] = field(default_factory=dict)
    home_k_factors: dict[str, float] = field(default_factory=dict)
    away_k_factors: dict[str, float] = field(default_factory=dict)

    def predict_proba(self, home: str, away: str) -> dict[str, float]:
        h_rating = self.home_elo.get(home, self.base_elo)
        a_rating = self.away_elo.get(away, self.base_elo)
        diff = h_rating - a_rating
        p_home = 1.0 / (1.0 + 10.0 ** (-diff / 400.0))
        return {"home": p_home, "away": 1.0 - p_home}


def init_football_predictor_from_cache(
    cache: StandingsFolderCache,
    manager: UnifiedStandingsManager | None = None,
) -> FootballSplitPredictor:
    mgr = manager or UnifiedStandingsManager(cache=cache)
    home_elo: dict[str, float] = {}
    away_elo: dict[str, float] = {}
    home_k: dict[str, float] = {}
    away_k: dict[str, float] = {}

    for key, spec in mgr.specs.items():
        if spec.sport != "football":
            continue
        entry = cache.inspect_entry(key)
        rows = extract_rows(entry)
        enrichment = (entry or {}).get("enrichment") or {}
        splits = enrichment.get("splits") if isinstance(enrichment, dict) else {}

        for row in rows:
            team = str(row.get("team") or "").strip()
            if not team:
                continue
            strength = float(row.get("strength_index") or 50.0)
            elo = 1200.0 + (strength * 6.0)
            home_elo[team] = elo
            away_elo[team] = elo
            if isinstance(splits, dict) and team in splits:
                home_k[team] = 24.0
                away_k[team] = 24.0

    return FootballSplitPredictor(
        home_elo=home_elo,
        away_elo=away_elo,
        home_k_factors=home_k,
        away_k_factors=away_k,
    )


def init_basketball_predictor_from_cache(
    cache: StandingsFolderCache,
    manager: UnifiedStandingsManager | None = None,
) -> dict[str, Any]:
    return {"status": "ready"}


def init_tennis_predictor_from_cache(
    cache: StandingsFolderCache,
    manager: UnifiedStandingsManager | None = None,
) -> dict[str, Any]:
    return {"status": "ready"}
