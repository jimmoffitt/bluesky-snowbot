"""
Post the resorts with significant snow in the forecast to @snowbot.bsky.social:
a table image (biggest first, up to 12 rows; every resort is in its alt text)
with a short headline as the post text.

Usage:
    python scripts/post_forecast_summary.py --dry-run          # print, don't post
    python scripts/post_forecast_summary.py                    # post publicly
    python scripts/post_forecast_summary.py --days 3 --min-inches 6

Reads the forecasts the running bot caches every hour (data/snowbot.db), so it
makes no weather requests of its own. Runs from cron on the Pi at 6:00 AM Mountain:
    0 6 * * * cd ~/projects/bluesky-snowbot && .venv/bin/python scripts/post_forecast_summary.py >> logs/forecast_summary.log 2>&1

Only resorts in their ski season are listed (Northern Hemisphere mid-October
to mid-June, Southern June to October). Posts nothing when no resort is over the threshold, or the cache is empty.
Credentials are read from .local.env.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime
from pathlib import Path

# Allow running from the project root
sys.path.insert(0, str(Path(__file__).parent.parent))

from snowbot.config.settings import Settings
from snowbot.snow.forecast_summary import (
    DEFAULT_DAYS, DEFAULT_MIN_IN, build_forecast_alt, build_forecast_text, load_cached_forecasts,
    pick_resorts,
)
from snowbot.post_retry import post_image_with_retries
from snowbot.snow.summary_card import render_forecast_card
from snowbot.storage.db import Database


def main() -> int:
    parser = argparse.ArgumentParser(description="Post resorts with big snow in the forecast")
    parser.add_argument("--dry-run", action="store_true", help="Print the post without posting")
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS,
                        help=f"Days to add up, starting tomorrow (default {DEFAULT_DAYS})")
    parser.add_argument("--min-inches", type=float, default=DEFAULT_MIN_IN,
                        help=f"Snow total that counts as significant (default {DEFAULT_MIN_IN:.0f})")
    parser.add_argument("--image-out", default="logs/forecast_summary.png",
                        help="Where to save a copy of the image (default: logs/forecast_summary.png)")
    args = parser.parse_args()

    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    settings = Settings.load()
    today = date.today()
    with Database(path=settings.db_path) as db:
        forecasts = load_cached_forecasts(db, today=today)    # in-season resorts only
    picked = pick_resorts(forecasts, today, days=args.days, min_in=args.min_inches)
    print(f"{stamp} {len(forecasts)} in-season resorts cached, {len(picked)} at {args.min_inches:.0f}\"+ "
          f"over {args.days} days")
    if not picked:
        print(f"{stamp} Nothing over the threshold — nothing posted.")
        return 0

    text = build_forecast_text(picked, today, days=args.days)
    alt = build_forecast_alt(picked, today, days=args.days, min_in=args.min_inches)
    png, (width, height) = render_forecast_card(picked, today, days=args.days, min_in=args.min_inches)
    Path(args.image_out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.image_out).write_bytes(png)
    print(f"{stamp} image {len(png) // 1024} KB saved to {args.image_out}:\n{text}\n[alt]\n{alt}")
    if args.dry_run:
        print("[dry-run] Not posted.")
        return 0

    try:
        uri = post_image_with_retries(
            settings.bluesky_handle, settings.bluesky_app_password, text, png, alt, (width, height),
            log=lambda msg: print(f"{datetime.now():%Y-%m-%d %H:%M} {msg}", flush=True))
    except RuntimeError as exc:
        print(f"{stamp} Not posted: {exc} ({exc.__cause__!r})")
        return 1
    print(f"{datetime.now():%Y-%m-%d %H:%M} Posted: {uri}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
