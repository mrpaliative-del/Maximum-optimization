from datetime import datetime, timezone
import os
from typing import Iterable, Optional

import psycopg
from psycopg.rows import dict_row

from team_aliases import normalize_key


def ensure_post_game_schema(conn) -> None:
    with conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS league_seasons (
                sport TEXT NOT NULL,
                season TEXT NOT NULL,
                league_id TEXT NOT NULL,
                league_name TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active',
                is_final BOOLEAN NOT NULL DEFAULT FALSE,
                last_synced_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (sport, season, league_id)
            );

            CREATE TABLE IF NOT EXISTS team_standings (
                sport TEXT NOT NULL,
                season TEXT NOT NULL,
                league_id TEXT NOT NULL,
                league_name TEXT NOT NULL,
                team_name TEXT NOT NULL,
                normalized_key TEXT NOT NULL,
                pos INT NOT NULL DEFAULT 0,
                gp INT NOT NULL DEFAULT 0,
                w INT NOT NULL DEFAULT 0,
                d INT NOT NULL DEFAULT 0,
                l INT NOT NULL DEFAULT 0,
                gf INT NOT NULL DEFAULT 0,
                ga INT NOT NULL DEFAULT 0,
                gd INT NOT NULL DEFAULT 0,
                pts INT NOT NULL DEFAULT 0,
                net_rating DOUBLE PRECISION,
                elo DOUBLE PRECISION,
                is_final BOOLEAN NOT NULL DEFAULT FALSE,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (sport, season, league_id, normalized_key)
            );

            CREATE TABLE IF NOT EXISTS completed_matches (
                match_key TEXT PRIMARY KEY,
                sport TEXT NOT NULL,
                season TEXT NOT NULL,
                league_id TEXT NOT NULL,
                home_key TEXT NOT NULL,
                away_key TEXT NOT NULL,
                home_score INT NOT NULL,
                away_score INT NOT NULL,
                played_on TEXT NOT NULL DEFAULT '',
                applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );

            
            CREATE TABLE IF NOT EXISTS fixture_signals (
                sport TEXT NOT NULL,
                fixture_key TEXT NOT NULL,
                fav_side TEXT,
                est_prob DOUBLE PRECISION,
                selected_odd DOUBLE PRECISION,
                player_verified BOOLEAN,
                player_veto BOOLEAN,
                player_note TEXT NOT NULL DEFAULT '',
                player_strength DOUBLE PRECISION,
                fav_strength DOUBLE PRECISION,
                dog_strength DOUBLE PRECISION,
                player_available BOOLEAN,
                fav_available BOOLEAN,
                dog_available BOOLEAN,
                availability_verified BOOLEAN,
                source TEXT NOT NULL DEFAULT '',
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (sport, fixture_key)
            );

            CREATE TABLE IF NOT EXISTS team_aliases (
                sport TEXT NOT NULL DEFAULT 'all',
                alias_key TEXT NOT NULL,
                canonical_key TEXT NOT NULL,
                PRIMARY KEY (sport, alias_key)
            );

            CREATE INDEX IF NOT EXISTS idx_team_standings_reuse
                ON team_standings (sport, normalized_key, is_final DESC, updated_at DESC);
        """)


def _ensure_team_row(cur, sport: str, season: str, league_id: str, league_name: str, team_name: str, key: str) -> None:
    cur.execute("""
        INSERT INTO league_seasons (sport, season, league_id, league_name, status, is_final, last_synced_at)
        VALUES (%s, %s, %s, %s, 'active', FALSE, NOW())
        ON CONFLICT (sport, season, league_id) DO NOTHING;
    """, (sport, season, league_id, league_name))

    cur.execute("""
        INSERT INTO team_standings (
            sport, season, league_id, league_name, team_name, normalized_key
        )
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (sport, season, league_id, normalized_key) DO NOTHING;
    """, (sport, season, league_id, league_name, team_name, key))


def _recompute_league_positions(cur, sport: str, season: str, league_id: str) -> None:
    cur.execute("""
        WITH ranked AS (
            SELECT
                sport, season, league_id, normalized_key,
                ROW_NUMBER() OVER (
                    ORDER BY pts DESC, gd DESC, gf DESC, team_name ASC
                ) AS new_pos
            FROM team_standings
            WHERE sport = %s AND season = %s AND league_id = %s AND is_final = FALSE
        )
        UPDATE team_standings ts
        SET pos = ranked.new_pos, updated_at = NOW()
        FROM ranked
        WHERE ts.sport = ranked.sport
          AND ts.season = ranked.season
          AND ts.league_id = ranked.league_id
          AND ts.normalized_key = ranked.normalized_key
          AND ts.is_final = FALSE;
    """, (sport, season, league_id))


def apply_completed_matches(
    matches: Iterable[dict],
    database_url: Optional[str] = None,
) -> dict:
    url = database_url or os.environ["DATABASE_URL"]
    applied_count = 0
    skipped_duplicate_or_final = 0
    touched_leagues: set[tuple[str, str, str]] = set()

    with psycopg.connect(url) as conn:
        ensure_post_game_schema(conn)
        with conn.cursor(row_factory=dict_row) as cur:
            for m in matches:
                sport = str(m.get("sport") or "football").strip().lower()
                season = str(m.get("season") or "2026-2027").strip()
                league_id = str(m.get("league_id") or "global").strip()
                league_name = str(m.get("league_name") or league_id).strip()
                home_name = str(m.get("home_team") or m.get("home") or "").strip()
                away_name = str(m.get("away_team") or m.get("away") or "").strip()
                h_key = normalize_key(home_name)
                a_key = normalize_key(away_name)
                if not h_key or not a_key:
                    continue

                h_score = int(m["home_score"])
                a_score = int(m["away_score"])
                played_on = str(m.get("played_on") or m.get("date") or datetime.now(timezone.utc).date().isoformat()).strip()
                match_key = str(
                    m.get("match_id")
                    or f"{sport}:{season}:{league_id}:{h_key}:{a_key}:{played_on}"
                ).strip().lower()

                cur.execute("""
                    SELECT is_final FROM league_seasons
                    WHERE sport = %s AND season = %s AND league_id = %s
                """, (sport, season, league_id))
                s_row = cur.fetchone()
                if s_row and s_row["is_final"]:
                    skipped_duplicate_or_final += 1
                    continue

                _ensure_team_row(cur, sport, season, league_id, league_name, home_name, h_key)
                _ensure_team_row(cur, sport, season, league_id, league_name, away_name, a_key)

                cur.execute("""
                    INSERT INTO completed_matches (
                        match_key, sport, season, league_id, home_key, away_key,
                        home_score, away_score, played_on
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (match_key) DO NOTHING
                    RETURNING match_key;
                """, (match_key, sport, season, league_id, h_key, a_key, h_score, a_score, played_on))
                if not cur.fetchone():
                    skipped_duplicate_or_final += 1
                    continue

                if sport == "football":
                    h_w = 1 if h_score > a_score else 0
                    h_d = 1 if h_score == a_score else 0
                    h_l = 1 if h_score < a_score else 0
                    h_pts = 3 if h_w else (1 if h_d else 0)

                    a_w = 1 if a_score > h_score else 0
                    a_d = 1 if a_score == h_score else 0
                    a_l = 1 if a_score < h_score else 0
                    a_pts = 3 if a_w else (1 if a_d else 0)

                    cur.execute("""
                        UPDATE team_standings
                        SET gp = gp + 1, w = w + %s, d = d + %s, l = l + %s,
                            gf = gf + %s, ga = ga + %s, gd = gd + %s, pts = pts + %s,
                            updated_at = NOW()
                        WHERE sport = %s AND season = %s AND league_id = %s
                          AND normalized_key = %s AND is_final = FALSE;
                    """, (h_w, h_d, h_l, h_score, a_score, h_score - a_score, h_pts, sport, season, league_id, h_key))

                    cur.execute("""
                        UPDATE team_standings
                        SET gp = gp + 1, w = w + %s, d = d + %s, l = l + %s,
                            gf = gf + %s, ga = ga + %s, gd = gd + %s, pts = pts + %s,
                            updated_at = NOW()
                        WHERE sport = %s AND season = %s AND league_id = %s
                          AND normalized_key = %s AND is_final = FALSE;
                    """, (a_w, a_d, a_l, a_score, h_score, a_score - h_score, a_pts, sport, season, league_id, a_key))
                else:
                    h_win = 1 if h_score > a_score else 0
                    diff = h_score - a_score

                    cur.execute("""
                        UPDATE team_standings
                        SET gp = gp + 1, w = w + %s, l = l + %s,
                            gf = gf + %s, ga = ga + %s, gd = gd + %s,
                            net_rating = ROUND(((COALESCE(net_rating, 0.0) * gp) + %s)::numeric / (gp + 1), 2),
                            elo = COALESCE(elo, 1500.0) + %s,
                            updated_at = NOW()
                        WHERE sport = %s AND season = %s AND league_id = %s
                          AND normalized_key = %s AND is_final = FALSE;
                    """, (
                        h_win, 1 - h_win, h_score, a_score, diff,
                        float(diff), 12.0 if h_win else -12.0,
                        sport, season, league_id, h_key,
                    ))

                    cur.execute("""
                        UPDATE team_standings
                        SET gp = gp + 1, w = w + %s, l = l + %s,
                            gf = gf + %s, ga = ga + %s, gd = gd + %s,
                            net_rating = ROUND(((COALESCE(net_rating, 0.0) * gp) + %s)::numeric / (gp + 1), 2),
                            elo = COALESCE(elo, 1500.0) + %s,
                            updated_at = NOW()
                        WHERE sport = %s AND season = %s AND league_id = %s
                          AND normalized_key = %s AND is_final = FALSE;
                    """, (
                        a_win, 1 - a_win, a_score, h_score, -diff,
                        float(-diff), 12.0 if a_win else -12.0,
                        sport, season, league_id, a_key,
                    ))

                touched_leagues.add((sport, season, league_id))
                applied_count += 1

            for sp, sea, lid in touched_leagues:
                if sp == "football":
                    _recompute_league_positions(cur, sp, sea, lid)

        conn.commit()

    return {
        "matches_applied": applied_count,
        "matches_skipped": skipped_duplicate_or_final,
        "leagues_recomputed": len(touched_leagues),
    }


def finalize_ended_league_season(
    sport: str,
    season: str,
    league_id: Optional[str] = None,
    database_url: Optional[str] = None,
) -> int:
    url = database_url or os.environ["DATABASE_URL"]
    with psycopg.connect(url) as conn:
        ensure_post_game_schema(conn)
        with conn.cursor() as cur:
            if league_id:
                cur.execute("""
                    UPDATE league_seasons SET status = 'completed', is_final = TRUE
                    WHERE sport = %s AND season = %s AND league_id = %s
                """, (sport.lower(), season, league_id))
                cur.execute("""
                    UPDATE team_standings SET is_final = TRUE
                    WHERE sport = %s AND season = %s AND league_id = %s
                """, (sport.lower(), season, league_id))
            else:
                cur.execute("""
                    UPDATE league_seasons SET status = 'completed', is_final = TRUE
                    WHERE sport = %s AND season = %s
                """, (sport.lower(), season))
                cur.execute("""
                    UPDATE team_standings SET is_final = TRUE
                    WHERE sport = %s AND season = %s
                """, (sport.lower(), season))
            updated = cur.rowcount
        conn.commit()
    return updated


def load_reusable_standings(
    sport: str,
    preferred_seasons: list[str],
    database_url: Optional[str] = None,
) -> dict[str, dict]:
    url = database_url or os.environ["DATABASE_URL"]
    sport_norm = sport.strip().lower()
    prio = {s: idx for idx, s in enumerate(preferred_seasons)}

    with psycopg.connect(url, row_factory=dict_row) as conn:
        ensure_post_game_schema(conn)
        with conn.cursor() as cur:
            cur.execute("""
                SELECT *
                FROM team_standings
                WHERE sport = %s
                ORDER BY is_final DESC, updated_at DESC
            """, (sport_norm,))
            rows = cur.fetchall()

            cur.execute("""
                SELECT alias_key, canonical_key
                FROM team_aliases
                WHERE sport IN ('all', %s)
            """, (sport_norm,))
            db_aliases = {r["alias_key"]: r["canonical_key"] for r in cur.fetchall()}

    best: dict[str, tuple[tuple[int, int, str], dict]] = {}
    for row in rows:
        k = normalize_key(row["normalized_key"] or row["team_name"])
        s = row["season"]
        if s in prio:
            score = (0, prio[s], "")
        else:
            score = (1, 0 if row.get("is_final") else 1, s)
        if k not in best or score < best[k][0]:
            best[k] = (score, {**row, "normalized_key": k, "reused_from_prior_season": s not in prio})

    out = {k: v[1] for k, v in best.items()}
    for alias_k, canon_k in db_aliases.items():
        canon_norm = normalize_key(canon_k)
        alias_norm = normalize_key(alias_k)
        if canon_norm in out and alias_norm not in out:
            out[alias_norm] = out[canon_norm]

    return out
