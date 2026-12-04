#!/usr/bin/env python3
"""Edge-case checks for the /decide strategy. Not a score.

Feeds malformed, missing, stale and extreme inputs to the bot and checks that
every answer is a valid decision, that no input raises, and that a BUY never
exceeds the $5 fee-inclusive ceiling.

Run:  python yeno_edge_case_test.py
"""

from __future__ import annotations

import copy
import json
import random
import sys
from pathlib import Path
from typing import Any

import yeno_apex_bot as apex

BASE = json.loads((Path(__file__).parent / "yeno-sample-observation.json").read_text())
POSITION = {"market_id": "m", "outcome": "YES", "shares": 5, "buy_gross_usd": 4.0,
            "buy_fees_usd": 0.1, "sell_gross_usd": 0, "sell_fees_usd": 0}


def valid(decision: Any) -> bool:
    if not isinstance(decision, dict) or decision.get("action") not in {"HOLD", "BUY", "SELL"}:
        return False
    if decision["action"] == "BUY":
        cash = decision.get("maxCashUsd")
        return decision.get("outcome") in {"YES", "NO"} and isinstance(cash, (int, float)) and 0 < cash <= 5
    return True


def with_position(o: dict[str, Any]) -> None:
    o["account"]["position"] = dict(POSITION)


CASES: dict[str, tuple[Any, str | None]] = {
    # name: (mutation, required action or None for "any valid decision")
    "sample as shipped": (lambda o: None, None),
    "reference key absent": (lambda o: o.pop("reference"), "HOLD"),
    "reference null": (lambda o: o.__setitem__("reference", None), "HOLD"),
    "openingTargetUsd null": (lambda o: o["reference"].__setitem__("openingTargetUsd", None), "HOLD"),
    "openingTargetUsd absent": (lambda o: o["reference"].pop("openingTargetUsd"), "HOLD"),
    "btcMidUsd null": (lambda o: o["reference"].__setitem__("btcMidUsd", None), "HOLD"),
    "btcMidUsd a string": (lambda o: o["reference"].__setitem__("btcMidUsd", "n/a"), "HOLD"),
    "targetProvisional true": (lambda o: o["reference"].__setitem__("targetProvisional", True), "HOLD"),
    "targetProvisional absent": (lambda o: o["reference"].pop("targetProvisional"), "HOLD"),
    "reference 60 s stale": (lambda o: o["reference"].__setitem__("observedAt", o["timestamp"] - 60), "HOLD"),
    "target stamped in the future": (lambda o: o["reference"].__setitem__("targetObservedAt", o["timestamp"] + 30), "HOLD"),
    "books absent": (lambda o: o.pop("books"), "HOLD"),
    "books empty": (lambda o: o.__setitem__("books", {}), "HOLD"),
    "asks empty": (lambda o: [o["books"][s].__setitem__("asks", []) for s in ("YES", "NO")], "HOLD"),
    "malformed book rows": (lambda o: o["books"]["YES"].__setitem__("bids", [[], ["x", 1], None, [0.5]]), None),
    "minOrderSize absent": (lambda o: [o["books"][s].pop("minOrderSize") for s in ("YES", "NO")], None),
    "secondsToClose null": (lambda o: o["market"].__setitem__("secondsToClose", None), "HOLD"),
    "cashUsd null": (lambda o: o["account"].__setitem__("cashUsd", None), "HOLD"),
    "account absent": (lambda o: o.pop("account"), "HOLD"),
    "rules absent": (lambda o: o.pop("rules"), None),
    "timestamp absent": (lambda o: o.pop("timestamp"), None),
    "target already reached, flat": (lambda o: o["account"].__setitem__("eligibleVolumeUsd", 1000.5), "HOLD"),
    "position, 10 s left": (lambda o: (with_position(o), o["market"].__setitem__("secondsToClose", 10)), "SELL"),
    "position, 10 s left, no bids": (lambda o: (with_position(o), o["market"].__setitem__("secondsToClose", 10),
                                                o["books"]["YES"].__setitem__("bids", [])), "SELL"),
    "position, target null": (lambda o: (with_position(o), o["reference"].__setitem__("openingTargetUsd", None)), "SELL"),
    "position, reference null": (lambda o: (with_position(o), o.__setitem__("reference", None)), "SELL"),
    "position, secondsToClose null": (lambda o: (with_position(o), o["market"].__setitem__("secondsToClose", None)), "SELL"),
    "position, malformed fields": (lambda o: o["account"].__setitem__("position", {"outcome": "YES"}), "SELL"),
    "position, bid at 0.99": (lambda o: (with_position(o), o["books"]["YES"].__setitem__("bids", [[0.99, 50]])), "SELL"),
}


def main() -> None:
    failures: list[str] = []
    for name, (mutate, required) in CASES.items():
        observation = copy.deepcopy(BASE)
        mutate(observation)
        try:
            decision = apex.ApexBot().decide(observation)
        except Exception as error:  # noqa: BLE001
            failures.append(f"{name}: raised {type(error).__name__}: {error}")
            continue
        if not valid(decision):
            failures.append(f"{name}: invalid decision {decision!r}")
        elif required is not None and decision["action"] != required:
            failures.append(f"{name}: expected {required}, got {decision!r}")

    # Non-object payloads.
    for payload in (None, [], "text", 7, {}):
        try:
            if not valid(apex.ApexBot().decide(payload)):
                failures.append(f"payload {payload!r}: invalid decision")
        except Exception as error:  # noqa: BLE001
            failures.append(f"payload {payload!r}: raised {type(error).__name__}")

    # Random field corruption on one long-lived bot: 20,000 requests.
    rng = random.Random(7)
    junk = [None, "x", -1, 0, 1e309, float("nan"), [], {}, True, 10**12]
    bot = apex.ApexBot()
    buys = 0
    for i in range(20000):
        observation = copy.deepcopy(BASE)
        observation["market"]["id"] = f"m{i // 200}"
        observation["market"]["secondsToClose"] = 290 - (i % 200) * 1.4
        observation["timestamp"] = BASE["timestamp"] + i * 1.4
        observation["reference"]["observedAt"] = observation["timestamp"] - 0.2
        observation["reference"]["btcMidUsd"] = BASE["reference"]["openingTargetUsd"] + rng.gauss(0, 60)
        price = rng.choice([0.2, 0.35, 0.5, 0.65, 0.8, 0.93])
        observation["books"]["YES"] = {"bids": [[price - 0.01, 40]], "asks": [[price, 40]], "minOrderSize": 5}
        observation["books"]["NO"] = {"bids": [[0.99 - price, 40]], "asks": [[1 - price, 40]], "minOrderSize": 5}
        observation["account"]["cashUsd"] = rng.choice([10, 5, 3.04, 1.2, 0.01, 0])
        if rng.random() < 0.3:
            observation["account"]["position"] = dict(POSITION, outcome=rng.choice(["YES", "NO"]))
        for _ in range(rng.choice([0, 0, 1, 2])):
            section = rng.choice(["market", "account", "reference", "books", "rules"])
            if isinstance(observation.get(section), dict) and observation[section]:
                observation[section][rng.choice(list(observation[section]))] = rng.choice(junk)
        try:
            decision = bot.decide(observation)
        except Exception as error:  # noqa: BLE001
            failures.append(f"random case {i}: raised {type(error).__name__}: {error}")
            break
        if not valid(decision):
            failures.append(f"random case {i}: invalid decision {decision!r}")
            break
        buys += decision["action"] == "BUY"

    print(json.dumps({"edgeCasesPassed": not failures, "namedCases": len(CASES),
                      "randomRequests": 20000, "randomBuys": buys, "failures": failures}, indent=2))
    if failures:
        sys.exit(1)


if __name__ == "__main__":
    main()
