"""Resumable CLI script to auto-match and sync the Entertainment Library with TMDb.

Downloads movie/series cover pictures locally to `data/entertainment_covers/`, preserves
all personal ratings, watch statuses, favorites, notes, and manual edits.

Usage:
    .venv\\Scripts\\python scripts/sync_library_tmdb.py --limit 100
    .venv\\Scripts\\python scripts/sync_library_tmdb.py --all
"""

from __future__ import annotations

import argparse
from automation_service.domain.entertainment import entertainment_service


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync local entertainment library with TMDb.")
    parser.add_argument("--limit", type=int, default=50, help="Max items to sync in this run.")
    parser.add_argument("--all", action="store_true", help="Sync all remaining unlinked items.")
    args = parser.parse_args()

    status = entertainment_service.get_tmdb_status()
    if not status.configured:
        raise SystemExit("TMDb credentials are not configured in .env.")

    total_synced = 0
    total_unmatched = 0
    total_errors = 0

    while True:
        batch_size = 50 if args.all else min(50, max(1, args.limit - total_synced - total_unmatched - total_errors))
        if batch_size <= 0:
            break
        res = entertainment_service.bulk_sync_tmdb(limit=batch_size, only_unlinked=True)
        total_synced += res["synced"]
        total_unmatched += res["unmatched"]
        total_errors += res["errors"]
        print(
            f"Batch: processed={res['processed']} synced={res['synced']} "
            f"unmatched={res['unmatched']} errors={res['errors']} remaining={res['remaining']}",
            flush=True,
        )
        if res["processed"] == 0 or res["remaining"] == 0 or not args.all:
            break

    print(f"Done. synced={total_synced} unmatched={total_unmatched} errors={total_errors}")


if __name__ == "__main__":
    main()
