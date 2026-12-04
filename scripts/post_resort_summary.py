"""
Post the morning summary of resort-reported snow, lifts and trails
(Copper, Eldora, Snowbird, Mt. Bachelor) to @snowbot.bsky.social.

Usage:
    python scripts/post_resort_summary.py --dry-run   # print, don't post
    python scripts/post_resort_summary.py             # post publicly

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
from snowbot.snow.morning_summary import build_summary, fetch_all, post_length


def main() -> int:
    parser = argparse.ArgumentParser(description="Post the morning resort snow summary")
    parser.add_argument("--dry-run", action="store_true", help="Print the post without posting")
    args = parser.parse_args()

    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    text = build_summary(fetch_all(), today=date.today())
    if text is None:
        print(f"{stamp} No recent resort reports — nothing posted.")
        return 0

    print(f"{stamp} {post_length(text)} chars:\n{text}")
    if args.dry_run:
        print("[dry-run] Not posted.")
        return 0

    from atproto import Client

    settings = Settings.load()
    client = Client()
    client.login(settings.bluesky_handle, settings.bluesky_app_password)
    ref = client.send_post(text=text)
    print(f"{stamp} Posted: {ref.uri}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
