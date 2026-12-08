"""
Post the morning summary of resort-reported snow, lifts and trails
(Copper, Eldora, Snowbird, Mt. Bachelor) to @snowbot.bsky.social.

Usage:
    python scripts/post_resort_summary.py --dry-run   # print, save the image, don't post
    python scripts/post_resort_summary.py             # post publicly

The post is an image of the table (snowbot/snow/summary_card.py), which also
thanks the resorts, with a short headline as its text. The table's numbers
are also in the image's alt text.

Runs from cron on the Pi at 8:15 AM Mountain, after all four resorts have
usually published (Mt. Bachelor posts at 7:00 AM Pacific):
    15 8 * * * cd ~/projects/bluesky-snowbot && .venv/bin/python scripts/post_resort_summary.py >> logs/resort_summary.log 2>&1

Posts nothing when no resort has a recent report (off-season or feeds down).
Credentials are read from .local.env.
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import date, datetime
from pathlib import Path

# Allow running from the project root
sys.path.insert(0, str(Path(__file__).parent.parent))

from snowbot.config.settings import Settings
from snowbot.snow.morning_summary import build_alt_text, build_post, build_rows, fetch_all, post_length
from snowbot.post_retry import post_image_with_retries
from snowbot.snow.resort_feed_client import ResortFeedClient
from snowbot.snow.summary_card import render_card


FEED_RETRY_WAITS = (60, 180, 300)    # seconds; about 9 minutes in all


def fetch_with_retries(waits=FEED_RETRY_WAITS, sleep=time.sleep):
    """
    Every resort's report and lift/trail counts. A resort that returns nothing
    at all is almost always a network failure (Dec 8, 2026: DNS lookups failing
    on the Pi), so it's fetched again a few times before posting without it.
    """
    client = ResortFeedClient()
    reports = fetch_all(client)
    for wait in waits:
        missing = [k for k, (rr, lt) in reports.items() if rr is None and lt is None]
        if not missing:
            break
        print(f"{datetime.now():%Y-%m-%d %H:%M} No data for {', '.join(k[0] for k in missing)}; "
              f"retrying in {wait // 60} min", flush=True)
        sleep(wait)
        for key in missing:
            reports[key] = (client.fetch(*key), client.fetch_lift_trail(*key))
    return reports


def main() -> int:
    parser = argparse.ArgumentParser(description="Post the morning resort snow summary")
    parser.add_argument("--dry-run", action="store_true", help="Print the post without posting")
    parser.add_argument("--image-out", default="logs/resort_summary.png",
                        help="Where to save a copy of the image (default: logs/resort_summary.png)")
    args = parser.parse_args()

    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    today = date.today()
    rows = build_rows(fetch_with_retries(), today=today)
    if not rows:
        print(f"{stamp} No recent resort reports — nothing posted.")
        return 0

    text = build_post(rows, today)
    alt = build_alt_text(rows, today)
    png, (width, height) = render_card(rows, today)
    Path(args.image_out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.image_out).write_bytes(png)

    print(f"{stamp} {post_length(text)} chars, image {len(png) // 1024} KB "
          f"saved to {args.image_out}:\n{text}\n[alt]\n{alt}")
    if args.dry_run:
        print("[dry-run] Not posted.")
        return 0

    settings = Settings.load()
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
