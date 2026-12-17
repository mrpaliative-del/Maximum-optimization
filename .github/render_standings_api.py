from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from post_game_standings import (
    apply_completed_matches,
    finalize_ended_league_season,
    load_reusable_standings,
)

app = FastAPI(title="Neon Reusable Standings Service")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/standings/{sport}")
def get_standings(
    sport: str,
    seasons: str = Query(default="2026-2027,2026,2025-2026"),
):
    season_list = [s.strip() for s in seasons.split(",") if s.strip()]
    data = load_reusable_standings(sport=sport, preferred_seasons=season_list)
    return {
        "sport": sport.lower(),
        "preferred_seasons": season_list,
        "count": len(data),
        "teams": data,
    }


@app.post("/matches/completed")
def post_completed_matches(payload: dict):
    matches = payload.get("matches") or []
    return apply_completed_matches(matches)


@app.post("/seasons/finalize")
def finalize_season(payload: dict):
    sport = str(payload["sport"]).strip().lower()
    season = str(payload["season"]).strip()
    league_id = payload.get("league_id")
    updated = finalize_ended_league_season(sport=sport, season=season, league_id=league_id)
    return {"sport": sport, "season": season, "league_id": league_id, "updated_rows": updated}
