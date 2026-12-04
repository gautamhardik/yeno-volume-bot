#!/usr/bin/env python3
"""/decide server for the YeNo x Builderr Volume Bot Challenge.

Entry point kept under the starter-kit name. The strategy and the HTTP handler
live in yeno_apex_bot.py.
"""

from __future__ import annotations

from http.server import ThreadingHTTPServer
from typing import Any

from yeno_apex_bot import BOT, Handler


def decide(observation: dict[str, Any]) -> dict[str, Any]:
    """Return one decision: HOLD, BUY or SELL."""
    return BOT.decide(observation)


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 8080), Handler).serve_forever()
