"""
Post the morning summary of resort-reported snow, lifts and trails
(Copper, Eldora, Snowbird, Mt. Bachelor) to @snowbot.bsky.social.

Usage:
    python scripts/post_resort_summary.py --dry-run   # print, save the image, don't post
    python scripts/post_resort_summary.py             # post publicly

The post is an image of the table (snowbot/snow/summary_card.py) with a short
text: a headline and a thank-you to the resorts, linked to their snow-report
pages. The table's numbers are also in the image's alt text.

Runs from cron on the Pi at 8:15 AM Mountain, after all four resorts have
usually published (Mt. Bachelor posts at 7:00 AM Pacific):
    15 8 * * * cd ~/projects/bluesky-snowbot && .venv/bin/python scripts/post_resort_summary.py >> logs/resort_summary.log 2>&1

Posts nothing when no resort has a recent report (off-season or feeds down).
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
from snowbot.content import load_snow_reports
from snowbot.snow.morning_summary import build_alt_text, build_post, build_rows, fetch_all, post_length
from snowbot.snow.summary_card import render_card


def main() -> int:
    parser = argparse.ArgumentParser(description="Post the morning resort snow summary")
    parser.add_argument("--dry-run", action="store_true", help="Print the post without posting")
    parser.add_argument("--image-out", default="logs/resort_summary.png",
                        help="Where to save a copy of the image (default: logs/resort_summary.png)")
    args = parser.parse_args()

    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    today = date.today()
    rows = build_rows(fetch_all(), today=today)
    if not rows:
        print(f"{stamp} No recent resort reports — nothing posted.")
        return 0

    text = build_post(rows, today, load_snow_reports())
    alt = build_alt_text(rows, today)
    png, (width, height) = render_card(rows, today)
    Path(args.image_out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.image_out).write_bytes(png)

    print(f"{stamp} {post_length(text.build_text())} chars, image {len(png) // 1024} KB "
          f"saved to {args.image_out}:\n{text.build_text()}\n[alt]\n{alt}")
    if args.dry_run:
        print("[dry-run] Not posted.")
        return 0

    from atproto import Client, models

    settings = Settings.load()
    client = Client()
    client.login(settings.bluesky_handle, settings.bluesky_app_password)
    ref = client.send_image(
        text=text, image=png, image_alt=alt,
        image_aspect_ratio=models.AppBskyEmbedDefs.AspectRatio(width=width, height=height),
    )
    print(f"{stamp} Posted: {ref.uri}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
