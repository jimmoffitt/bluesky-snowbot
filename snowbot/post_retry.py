"""
Posting an image to Bluesky from the morning scripts, with retries.

The Pi's network sometimes goes bad for minutes or hours (Dec 8, 2026: Wi-Fi
packet loss, DNS lookups failing). One failed login or upload used to cost the
whole morning post, so a failed attempt is retried for about half an hour.

A timeout can happen after Bluesky has already accepted the post, so every
retry first looks at the account's latest posts and stops if the same text
went out in the last couple of hours, rather than posting it twice.
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

# Seconds to wait before each retry: about 33 minutes in all
RETRY_WAITS = (60, 120, 300, 600, 900)
RECENT = timedelta(hours=2)


def _client():
    from snowbot.bsky_client import make_client
    return make_client()


def find_recent_post(client, handle: str, text: str) -> Optional[str]:
    """URI of a post by handle with exactly this text from the last couple of hours, if any."""
    feed = client.get_author_feed(actor=handle, limit=10).feed
    now = datetime.now(timezone.utc)
    for item in feed:
        post = item.post
        if getattr(post.record, "text", None) != text:
            continue
        created = datetime.fromisoformat(post.record.created_at.replace("Z", "+00:00"))
        if now - created <= RECENT:
            return post.uri
    return None


def post_image_with_retries(handle: str, password: str, text: str, png: bytes, alt: str,
                            size: tuple[int, int], waits=RETRY_WAITS,
                            log: Callable[[str], None] = print,
                            sleep: Callable[[float], None] = time.sleep,
                            client_factory=_client) -> str:
    """Post text + image; returns the post's URI. Raises after the last retry fails."""
    from atproto import models

    last_exc: Optional[Exception] = None
    for attempt, wait in enumerate((0, *waits), start=1):
        if wait:
            log(f"Retrying in {wait // 60} min (attempt {attempt} of {len(waits) + 1})")
            sleep(wait)
        try:
            client = client_factory()
            client.login(handle, password)
            if attempt > 1:
                already = find_recent_post(client, handle, text)
                if already:
                    log("The earlier attempt went through after all")
                    return already
            ref = client.send_image(
                text=text, image=png, image_alt=alt,
                image_aspect_ratio=models.AppBskyEmbedDefs.AspectRatio(width=size[0], height=size[1]),
            )
            return ref.uri
        except Exception as exc:          # network errors, timeouts, server errors
            last_exc = exc
            log(f"Attempt {attempt} failed: {type(exc).__name__}: {exc}")
    raise RuntimeError(f"Gave up after {len(waits) + 1} attempts") from last_exc
