from __future__ import annotations

import argparse
import os

from standings_cache import StandingsFolderCache
from standings_gate import prune_registry_without_tables
from unified_standings_sync import UnifiedStandingsManager


def main() -> None:
    parser = argparse.ArgumentParser(description="Bootstrap cache, sync standings, and prune empty specs.")
    parser.add_argument("--cache-dir", default=os.getenv("CACHE_DIR", "sports_standings_store"))
    parser.add_argument("--ttl", type=int, default=int(os.getenv("CACHE_TTL_SECONDS", "3600")))
    parser.add_argument("--prune-empty", action="store_true", help="Disable specs with zero cached rows")
    parser.add_argument("--skip-live-errors", action="store_true")
    args = parser.parse_args()

    store = StandingsFolderCache(cache_dir=args.cache_dir, ttl_seconds=args.ttl)
    mgr = UnifiedStandingsManager(cache=store)
    results = mgr.sync_all(force=False)
    errors = [r for r in results if r.get("status") == "error"]
    print(f"Bootstrap sync: {len(results)} specs checked, {len(errors)} errors.")

    if args.prune_empty:
        pruned = prune_registry_without_tables(mgr, delete_specs=False)
        print(f"Pruned empty specs: {pruned['affected_count']} disabled, {pruned['kept_count']} kept.")

    if errors and not args.skip_live-errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
