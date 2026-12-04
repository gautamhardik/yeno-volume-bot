#!/usr/bin/env python3
"""Local market simulator for the YeNo x Builderr Volume Bot Challenge.

This is a development aid, not the official evaluator. It follows the published
contract where the contract is explicit:

- $10 starting cash, $5 fee-inclusive BUY ceiling, $1,000 completed-cycle target
- 288 five-minute markets (24 hours), one position or pending BUY at a time
- 250 ms latency: an order fills against a later book for its own outcome
- fees per side: 0.07 * shares * price * (1 - price) plus 1% of gross notional
- a BUY below minOrderSize is rejected; new entries are blocked in the final 15 s
- only fully closed cycles add volume; a position left to settlement adds none
- the run stops at the first completed cycle that reaches the target while flat

Everything else is an assumption, stated here so results can be judged:

- BTC is a driftless random walk (default 7 USD per sqrt-second, about 49%
  annualised at 80k, varied per market). The book is priced with the same
  volatility, so by default there is NO trading edge: a bot only pays fees and
  spread. `book_lag_s` prices the book off an older BTC value, which is the one
  edge mechanism modelled. `legacy_trend=True` restores the earlier generator
  (constant per-market drift with a book that ignores it); it is optimistic and
  kept only for comparison.
- Spread is 1-3 cents by default, depth 15-60 shares at the top level, prices on
  a 1-cent grid from 0.01 to 0.99 with one-sided books near certainty.
- Only the last `window_s` seconds of each market are simulated.
"""

from __future__ import annotations

import argparse
import importlib
import math
import random
import statistics
import sys
from dataclasses import dataclass
from multiprocessing import Pool
from typing import Any

GRID_S = 0.1
STARTING_CASH = 10.0
TARGET_VOLUME = 1000.0
MAX_BUY_CASH = 5.0
LATENCY_S = 0.25
ENTRY_BLOCK_S = 15.0


@dataclass(frozen=True)
class SimConfig:
    num_markets: int = 288
    vol_usd_per_sqrt_s: float = 7.0
    vol_dispersion: float = 0.25
    book_lag_s: float = 0.0
    legacy_trend: bool = False
    p_missing_reference: float = 0.0
    missing_as: str = "null_reference"  # or "null_target"
    call_interval_scale: float = 1.0
    extra_spread_cents: float = 0.0
    spread_lo_cents: float = 1.0
    spread_hi_cents: float = 3.0
    window_s: float = 130.0


def calc_fees(fills: list[tuple[float, float]]) -> float:
    gross = sum(price * shares for price, shares in fills)
    protocol = sum(0.07 * shares * price * (1.0 - price) for price, shares in fills)
    return round(protocol + 1e-12, 5) + round(gross * 0.01 + 1e-12, 5)


def _phi(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def generate_market(rng: random.Random, cfg: SimConfig, index: int) -> tuple[list[dict[str, Any]], bool]:
    """Return the observations for one market and whether YES wins at settlement."""
    target = 80000.0 + rng.gauss(0, 1500.0)
    steps = int(round(cfg.window_s / GRID_S))
    path = [0.0] * (steps + 1)

    if cfg.legacy_trend:
        trend = rng.choice([-1.0, 1.0]) * rng.uniform(1.0, 4.0) * 1.5
        choppy = rng.random() < 0.25
        step_sd = (11.4 if choppy else 7.6) * math.sqrt(GRID_S)
        drift = 0.0 if choppy else trend * GRID_S
        price_vol = 75.0 / math.sqrt(300.0)
        btc = target + rng.gauss(0, 25.0)
    else:
        market_vol = cfg.vol_usd_per_sqrt_s * math.exp(rng.gauss(0, cfg.vol_dispersion))
        step_sd = market_vol * math.sqrt(GRID_S)
        drift = 0.0
        price_vol = market_vol
        btc = target + rng.gauss(0, market_vol * math.sqrt(max(300.0 - cfg.window_s, 1.0)))

    path[0] = btc
    for i in range(1, steps + 1):
        btc += drift + rng.gauss(0, step_sd)
        path[i] = btc

    missing = rng.random() < cfg.p_missing_reference
    lag_steps = int(round(cfg.book_lag_s / GRID_S))
    base_time = 1789880000.0 + index * 300.0
    market_id = f"mkt-{index:03d}"
    observations: list[dict[str, Any]] = []

    t = cfg.window_s
    while True:
        t -= rng.uniform(0.8, 1.4) * cfg.call_interval_scale
        if t < 2.0:
            break
        i = min(steps, int(round((cfg.window_s - t) / GRID_S)))
        now = base_time + (300.0 - t)
        book_gap = path[max(0, i - lag_steps)] - target
        prob_yes = _phi(book_gap / max(price_vol * math.sqrt(max(t, 1.0)), 0.5))
        prob_yes = max(0.001, min(0.999, prob_yes))
        spread = max(0.01, (rng.uniform(cfg.spread_lo_cents, cfg.spread_hi_cents) + cfg.extra_spread_cents) / 100.0)

        # Prices live on a 1-cent grid from 0.01 to 0.99. Near certainty the book
        # becomes one-sided: no asks above 0.99, no bids below 0.01.
        books: dict[str, Any] = {}
        for side, mid in (("YES", prob_yes), ("NO", 1.0 - prob_yes)):
            bid = round(min(0.99, mid - spread / 2.0), 2)
            ask = round(max(bid + 0.01, mid + spread / 2.0), 2)
            depth = max(5, int(rng.uniform(15, 60)))
            bids = [[p, d] for p, d in ((bid, depth), (round(bid - 0.01, 2), depth * 2)) if p >= 0.01]
            asks = [[p, d] for p, d in ((ask, depth), (round(ask + 0.01, 2), depth * 2)) if p <= 0.99]
            books[side] = {"bids": bids, "asks": asks, "minOrderSize": 5}

        reference: dict[str, Any] | None = {
            "btcMidUsd": round(path[i], 3),
            "openingTargetUsd": round(target, 3),
            "observedAt": round(now - rng.uniform(0.1, 0.4), 3),
            "targetObservedAt": round(base_time, 3),
            "targetProvisional": False,
        }
        if missing:
            if cfg.missing_as == "null_target":
                reference["openingTargetUsd"] = None  # type: ignore[index]
            else:
                reference = None

        observations.append({
            "schemaVersion": 1,
            "timestamp": now,
            "market": {"id": market_id, "secondsToClose": round(t, 2)},
            "rules": {
                "maximumBuyCashUsd": MAX_BUY_CASH,
                "targetVolumeUsd": TARGET_VOLUME,
                "evaluationWindowHours": 24,
                "onePositionAtATime": True,
                "buyFeesIncludedInMaximum": True,
            },
            "reference": reference,
            "books": books,
        })

    return observations, path[steps] >= target


def run_evaluation(bot: Any, seed: int = 42, cfg: SimConfig | None = None) -> dict[str, Any]:
    cfg = cfg or SimConfig()
    rng = random.Random(seed)

    cash = STARTING_CASH
    volume = 0.0
    fees_paid = 0.0
    position: dict[str, Any] | None = None
    pending: dict[str, Any] | None = None
    cycles = 0
    settled_without_exit = 0
    rejected_buys = 0
    decision_errors = 0
    peak = STARTING_CASH
    max_drawdown = 0.0
    qualified = False
    cash_at_crossing = 0.0
    crossing_market: int | None = None

    for m_idx in range(cfg.num_markets):
        observations, yes_wins = generate_market(rng, cfg, m_idx)
        for obs in observations:
            if pending is not None and obs["timestamp"] >= pending["at"] + LATENCY_S:
                book = obs["books"][pending["outcome"]] if pending["action"] == "BUY" else obs["books"][position["outcome"]]  # type: ignore[index]
                if pending["action"] == "BUY":
                    budget = min(float(pending["maxCashUsd"]), cash, MAX_BUY_CASH)
                    fills: list[tuple[float, float]] = []
                    for price, size in book["asks"]:
                        unit = price * (1.01 + 0.07 * (1.0 - price))
                        take = min(budget / unit, size)
                        if take > 1e-9:
                            fills.append((price, take))
                            budget -= take * unit
                        if budget < 0.01:
                            break
                    shares = sum(s for _, s in fills)
                    gross = sum(p * s for p, s in fills)
                    fee = calc_fees(fills) if fills else 0.0
                    if fills and shares + 1e-9 >= book["minOrderSize"] and gross + fee <= cash + 1e-9:
                        cash -= gross + fee
                        fees_paid += fee
                        position = {
                            "market_id": obs["market"]["id"],
                            "outcome": pending["outcome"],
                            "shares": round(shares, 6),
                            "buy_gross_usd": round(gross, 5),
                            "buy_fees_usd": round(fee, 5),
                            "sell_gross_usd": 0.0,
                            "sell_fees_usd": 0.0,
                        }
                    else:
                        rejected_buys += 1
                else:
                    remaining = position["shares"]  # type: ignore[index]
                    fills = []
                    for price, size in book["bids"]:
                        take = min(remaining, size)
                        fills.append((price, take))
                        remaining -= take
                        if remaining <= 1e-9:
                            break
                    if fills:
                        gross = sum(p * s for p, s in fills)
                        fee = calc_fees(fills)
                        cash += gross - fee
                        fees_paid += fee
                        position["sell_gross_usd"] = round(position["sell_gross_usd"] + gross, 5)  # type: ignore[index]
                        position["sell_fees_usd"] = round(position["sell_fees_usd"] + fee, 5)  # type: ignore[index]
                        position["shares"] = round(remaining, 6)  # type: ignore[index]
                        if remaining <= 1e-9:
                            volume += position["buy_gross_usd"] + position["sell_gross_usd"]  # type: ignore[index]
                            cycles += 1
                            position = None
                            if volume >= TARGET_VOLUME:
                                qualified = True
                                cash_at_crossing = cash
                                crossing_market = m_idx
                pending = None
                if qualified:
                    break

            equity = cash + ((position["buy_gross_usd"] + position["buy_fees_usd"]) if position else 0.0)
            peak = max(peak, equity)
            max_drawdown = max(max_drawdown, peak - equity)

            if pending is not None:
                continue  # the evaluator does not ask while an action is pending

            request = dict(obs)
            request["account"] = {
                "cashUsd": round(cash, 5),
                "eligibleVolumeUsd": round(volume, 5),
                "completedCycles": cycles,
                "position": dict(position) if position else None,
            }
            try:
                decision = bot.decide(request)
            except Exception:  # noqa: BLE001 - an HTTP 400 in the real server
                decision_errors += 1
                decision = {"action": "HOLD"}

            action = decision.get("action") if isinstance(decision, dict) else None
            if action == "BUY" and position is None:
                if obs["market"]["secondsToClose"] > ENTRY_BLOCK_S and decision.get("outcome") in ("YES", "NO"):
                    pending = {"action": "BUY", "outcome": decision["outcome"],
                               "maxCashUsd": decision.get("maxCashUsd", 0.0), "at": obs["timestamp"]}
                else:
                    rejected_buys += 1
            elif action == "SELL" and position is not None:
                pending = {"action": "SELL", "at": obs["timestamp"]}

        if qualified:
            break
        if pending is not None and pending["action"] == "BUY":
            rejected_buys += 1
        pending = None
        if position is not None:
            won = yes_wins if position["outcome"] == "YES" else not yes_wins
            cash += position["shares"] if won else 0.0
            settled_without_exit += 1
            position = None

    return {
        "volume": round(volume, 2),
        "endingCash": round(cash, 4),
        "fees": round(fees_paid, 4),
        "grossPnl": round(cash - STARTING_CASH + fees_paid, 4),
        "completedCycles": cycles,
        "maxDrawdown": round(max_drawdown, 4),
        "qualified": qualified,
        "cashAtCrossing": round(cash_at_crossing, 4) if qualified else None,
        "crossingMarket": crossing_market,
        "settledWithoutExit": settled_without_exit,
        "rejectedBuys": rejected_buys,
        "decisionErrors": decision_errors,
    }


def _load(spec: str, extra_path: str | None) -> Any:
    if extra_path and extra_path not in sys.path:
        sys.path.insert(0, extra_path)
    module_name, class_name = spec.split(":")
    return getattr(importlib.import_module(module_name), class_name)()


def _job(args: tuple[str, int, SimConfig, str | None]) -> dict[str, Any]:
    spec, seed, cfg, extra_path = args
    return run_evaluation(_load(spec, extra_path), seed=seed, cfg=cfg)


def summarize(results: list[dict[str, Any]]) -> dict[str, Any]:
    crossing = [r["cashAtCrossing"] for r in results if r["qualified"]]
    med = statistics.median
    return {
        "runs": len(results),
        "qualified": len(crossing),
        "volumeMedian": med(r["volume"] for r in results),
        "volumeMin": min(r["volume"] for r in results),
        "volumeMax": max(r["volume"] for r in results),
        "cyclesMedian": med(r["completedCycles"] for r in results),
        "endingCashMedian": med(r["endingCash"] for r in results),
        "crossingCashMedian": med(crossing) if crossing else None,
        "crossingCashMin": min(crossing) if crossing else None,
        "feePctOfVolume": 100.0 * sum(r["fees"] for r in results) / max(sum(r["volume"] for r in results), 1e-9),
        "grossPer100Volume": 100.0 * sum(r["grossPnl"] for r in results) / max(sum(r["volume"] for r in results), 1e-9),
        "netPer100Volume": 100.0 * sum(r["endingCash"] - STARTING_CASH for r in results) / max(sum(r["volume"] for r in results), 1e-9),
        "settledWithoutExit": sum(r["settledWithoutExit"] for r in results),
        "rejectedBuys": sum(r["rejectedBuys"] for r in results),
        "decisionErrors": sum(r["decisionErrors"] for r in results),
    }


SCENARIOS: dict[str, SimConfig] = {
    "fair book (no edge)": SimConfig(),
    "book lags BTC by 0.5 s": SimConfig(book_lag_s=0.5),
    "book lags BTC by 1.0 s": SimConfig(book_lag_s=1.0),
    "book lags BTC by 2.0 s": SimConfig(book_lag_s=2.0),
    "book lags BTC by 3.0 s": SimConfig(book_lag_s=3.0),
    "lag 2.0 s, 27% markets no reference": SimConfig(book_lag_s=2.0, p_missing_reference=0.27),
    "lag 2.0 s, 27% markets null target": SimConfig(book_lag_s=2.0, p_missing_reference=0.27, missing_as="null_target"),
    "lag 2.0 s, +2c spread": SimConfig(book_lag_s=2.0, extra_spread_cents=2.0),
    "lag 2.0 s, calls 5x faster": SimConfig(book_lag_s=2.0, call_interval_scale=0.2),
    "lag 2.0 s, calls 3x slower": SimConfig(book_lag_s=2.0, call_interval_scale=3.0),
    "legacy trend generator (optimistic)": SimConfig(legacy_trend=True, window_s=120.0),
}


def run_table(specs: list[str], scenarios: dict[str, SimConfig], seeds: list[int],
              extra_path: str | None = None, processes: int | None = None) -> None:
    header = (f"{'bot':28} {'scenario':38} {'qual':>7} {'vol med':>8} {'vol max':>8} {'cyc':>5} "
              f"{'cash med':>8} {'x-cash med':>10} {'fee%':>5} {'gross%':>7} {'net%':>6} {'unsold':>6} {'rej':>5} {'err':>6}")
    print(header)
    with Pool(processes) as pool:
        for spec in specs:
            for name, cfg in scenarios.items():
                s = summarize(pool.map(_job, [(spec, seed, cfg, extra_path) for seed in seeds]))
                xc = f"{s['crossingCashMedian']:.2f}" if s["crossingCashMedian"] is not None else "n/a"
                print(f"{spec.split(':')[0][:28]:28} {name[:38]:38} {s['qualified']:>3}/{s['runs']:<3} {s['volumeMedian']:>8.1f} "
                      f"{s['volumeMax']:>8.1f} {s['cyclesMedian']:>5.0f} {s['endingCashMedian']:>8.2f} {xc:>10} "
                      f"{s['feePctOfVolume']:>5.2f} {s['grossPer100Volume']:>7.2f} {s['netPer100Volume']:>6.2f} "
                      f"{s['settledWithoutExit']:>6} {s['rejectedBuys']:>5} {s['decisionErrors']:>6}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--bots", nargs="+", default=["yeno_apex_bot:ApexBot", "yeno-house-bot-v1:HouseBot"])
    parser.add_argument("--seeds", type=int, default=24)
    parser.add_argument("--path", default=None, help="extra import path for bots outside this folder")
    args = parser.parse_args()
    run_table(args.bots, SCENARIOS, list(range(1, args.seeds + 1)), extra_path=args.path)
