# v2.1 Multi-Sport Scanner

Headless-ready multi-sport filter (`Football`, `Basketball`, `Tennis`) with:
- Minimum sample requirement (`>= 5` completed current-season/active-surface matches)
- Explicit overall / venue / surface basis tracking and Zero Placeholders / Zero Blending checks
- Individual player strength & availability flags (`player_verified`, `player_veto`, `player_note`)
- Post-filter minimum odds (`>= 1.25`) and Expected Value (`EV >= +2.0%`) gate
- Daily cap of `0–3` selections (`NO BET DAY` when no fixture qualifies)
- Neon Postgres standings persistence (`team_aliases`, `post_game_standings.py`, `auto_populate_standings.py`) & Render FastAPI service (`render_standings_api.py`) with browser CORS and `Sync & Scan Qualified` support
