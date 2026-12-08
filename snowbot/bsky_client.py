"""
The one place the bot makes a Bluesky client.

atproto's default request timeout is httpx's 5 seconds. On the Pi's network a
DNS lookup can take 5 seconds by itself (the T-Mobile gateway doesn't answer
IPv6 lookups, so each one waits out the resolver's timeout), and then every
request on a new connection times out. That cost the morning posts and the DM
polling on Dec 8, 2026. 30 seconds is plenty of room and still gives up.
"""

from __future__ import annotations

TIMEOUT_S = 30.0


def make_client():
    from atproto import Client
    from atproto_client.request import Request
    return Client(request=Request(timeout=TIMEOUT_S))
