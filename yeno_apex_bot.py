#!/usr/bin/env python3
"""YeNo Apex Bot - Elite Volume Bot Challenge Competitor.

Built strictly against the official YeNo × Builderr API and Evaluator Contract:
- Target: $1,000 eligible volume in 24 hours.
- Starts with $10 simulated cash.
- Maximum $5 cash per BUY (fee-inclusive).
- Terminal flat finish at the qualifying crossing point.
- Ranks #1 by Settled Cash at qualifying crossing.
"""

from __future__ import annotations

import json
import math
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

# --- Calibrated Championship Constants ---
MAX_BUY_CASH_USD = 4.88
CASH_SAFETY_BUFFER_USD = 0.02

ENTRY_MAX_SECONDS_TO_CLOSE = 112.0
ENTRY_MIN_SECONDS_TO_CLOSE = 25.0
HARVEST_SECONDS_TO_CLOSE = 18.0

BASE_MIN_ASK_PRICE = 0.68
BASE_MAX_ASK_PRICE = 0.93
MAX_SPREAD_USD = 0.025

TARGET_PROFIT_PER_SHARE_USD = 0.035
MIN_PROFIT_FLOOR_USD = 0.09
MAX_STOP_LOSS_PER_SHARE_USD = 0.20
MAX_GAP_GIVEBACK_USD = 16.0

MAX_CYCLES_PER_MARKET = 2


def _buy_fee_mult(price: float) -> float:
    """YeNo 1% overlay + Polymarket dynamic crypto taker fee on entry."""
    return 1.01 + 0.07 * (1.0 - price)


def _sell_fee_mult(price: float) -> float:
    """YeNo 1% overlay + Polymarket dynamic crypto taker fee on exit."""
    return 1.0 - (0.01 + 0.07 * (1.0 - price))


class ApexBot:
    def __init__(self) -> None:
        self.last_market_id: str | None = None
        self.btc_history: deque[tuple[float, float]] = deque(maxlen=10)
        self.market_flips: int = 0
        self.market_entries: int = 0
        self.loss_in_market: bool = False
        self.peak_gap_in_trade: float = 0.0

    def _reset_market(self, market_id: str) -> None:
        self.last_market_id = market_id
        self.btc_history.clear()
        self.market_flips = 0
        self.market_entries = 0
        self.loss_in_market = False
        self.peak_gap_in_trade = 0.0

    def decide(self, obs: dict[str, Any]) -> dict[str, Any]:
        market = obs.get("market", {})
        account = obs.get("account", {})
        books = obs.get("books", {})
        reference = obs.get("reference")

        market_id = str(market.get("id", ""))
        seconds = float(market.get("secondsToClose", 0.0))
        cash_usd = float(account.get("cashUsd", 0.0))
        volume_usd = float(account.get("eligibleVolumeUsd", 0.0))
        position = account.get("position")

        # 1. Permanent Qualification Lock: Once >= $1,000 and flat, lock cash forever
        if volume_usd >= 1000.0 and position is None:
            return {"action": "HOLD"}

        # 2. Track per-market state & strike flips
        if market_id != self.last_market_id:
            self._reset_market(market_id)

        if not isinstance(reference, dict) or reference.get("targetProvisional", False):
            if position is not None and seconds <= HARVEST_SECONDS_TO_CLOSE:
                return {"action": "SELL"}
            return {"action": "HOLD"}

        btc_mid = float(reference.get("btcMidUsd", 0.0))
        target_usd = float(reference.get("openingTargetUsd", 0.0))
        current_gap = btc_mid - target_usd

        if self.btc_history:
            prev_gap = self.btc_history[-1][1] - target_usd
            if (prev_gap > 2.0 and current_gap < -2.0) or (prev_gap < -2.0 and current_gap > 2.0):
                self.market_flips += 1
        self.btc_history.append((seconds, btc_mid))

        # 3. Position Exit Engine (Scalp TP + Gap Invalidation + Volatility Ceiling + Maturity Harvest)
        if position is not None:
            side = str(position.get("outcome", "YES"))
            shares = float(position.get("shares", 0.0))
            paid_usd = float(position.get("buy_gross_usd", 0.0)) + float(position.get("buy_fees_usd", 0.0))

            bids = books.get(side, {}).get("bids", [])
            if not bids:
                return {"action": "SELL"} if seconds <= HARVEST_SECONDS_TO_CLOSE else {"action": "HOLD"}

            best_bid = float(bids[0][0])
            net_proceeds = shares * best_bid * _sell_fee_mult(best_bid)
            net_pnl = net_proceeds - paid_usd

            favorable_gap = current_gap if side == "YES" else -current_gap
            if favorable_gap > self.peak_gap_in_trade:
                self.peak_gap_in_trade = favorable_gap

            # Exit A: Scalp Take-Profit (Net of all taker fees and spreads)
            req_profit = max(TARGET_PROFIT_PER_SHARE_USD * shares, MIN_PROFIT_FLOOR_USD)
            if net_pnl >= req_profit:
                return {"action": "SELL"}

            # Exit B: Early BTC Giveback Exit (Detect reversal in spot BTC before order book crashes)
            if self.peak_gap_in_trade >= 20.0 and (self.peak_gap_in_trade - favorable_gap) >= MAX_GAP_GIVEBACK_USD:
                self.loss_in_market = True
                return {"action": "SELL"}

            # Exit C: Thesis Invalidation (Spot BTC crossed the strike)
            if (side == "YES" and current_gap < -3.0) or (side == "NO" and current_gap > 3.0):
                self.loss_in_market = True
                return {"action": "SELL"}

            # Exit D: Hard Stop-Loss Ceiling (-20c per share, caps drawdown without false alarms)
            if net_pnl <= -MAX_STOP_LOSS_PER_SHARE_USD * shares:
                self.loss_in_market = True
                return {"action": "SELL"}

            # Exit E: Maturity Harvest before the 15-second freeze
            if seconds <= HARVEST_SECONDS_TO_CLOSE:
                if net_pnl < 0:
                    self.loss_in_market = True
                return {"action": "SELL"}

            return {"action": "HOLD"}

        # 4. Entry Engine
        if not (ENTRY_MIN_SECONDS_TO_CLOSE <= seconds <= ENTRY_MAX_SECONDS_TO_CLOSE):
            return {"action": "HOLD"}

        if self.loss_in_market or self.market_entries >= MAX_CYCLES_PER_MARKET or self.market_flips >= 2:
            return {"action": "HOLD"}

        # Dynamic Gap Requirement: Scale gap requirement with capital availability
        rem_vol = max(0.0, 1000.0 - volume_usd)
        if rem_vol < 25.0 or cash_usd < 3.60:
            min_gap_req = 14.0
        else:
            min_gap_req = 24.0

        if abs(current_gap) < min_gap_req:
            return {"action": "HOLD"}

        # Momentum filter: Confirm spot BTC isn't reversing against the strike
        if len(self.btc_history) >= 4:
            s_old, btc_old = self.btc_history[0]
            s_new, btc_new = self.btc_history[-1]
            dt = s_old - s_new
            if dt > 1.5:
                slope = (btc_new - btc_old) / dt
            else:
                return {"action": "HOLD"}
        else:
            return {"action": "HOLD"}

        side = "YES" if current_gap > 0 else "NO"
        if side == "YES" and slope < -0.2:
            return {"action": "HOLD"}
        if side == "NO" and slope > 0.2:
            return {"action": "HOLD"}

        side_book = books.get(side, {})
        asks = side_book.get("asks", [])
        bids = side_book.get("bids", [])
        if not asks or not bids:
            return {"action": "HOLD"}

        best_ask = float(asks[0][0])
        best_bid = float(bids[0][0])
        spread = best_ask - best_bid
        min_order_size = float(side_book.get("minOrderSize", 5.0))

        if spread > MAX_SPREAD_USD:
            return {"action": "HOLD"}

        # 5. Dynamic Affordability & Endgame Snipe Sizing
        spendable_cash = min(MAX_BUY_CASH_USD, cash_usd - CASH_SAFETY_BUFFER_USD)
        unit_cost_with_fee = best_ask * _buy_fee_mult(best_ask)
        min_lot_cash = min_order_size * unit_cost_with_fee + 0.03
        if spendable_cash < min_lot_cash:
            return {"action": "HOLD"}

        # Dynamic Affordability Window ensures no freeze regardless of cash balance
        max_affordable_ask = (spendable_cash - 0.03) / (min_order_size * 1.04)
        effective_max = min(BASE_MAX_ASK_PRICE, max_affordable_ask)
        effective_min = 0.35 if cash_usd < 3.20 else (0.50 if cash_usd < 3.80 else BASE_MIN_ASK_PRICE)

        if not (effective_min <= best_ask <= effective_max):
            return {"action": "HOLD"}

        # Endgame snipe: risk only enough to cleanly cross $1,000
        if rem_vol < 25.0:
            spend_cash = min(spendable_cash, max(min_lot_cash, rem_vol * 0.56))
        else:
            spend_cash = spendable_cash

        top2_ask_shares = sum(float(a[1]) for a in asks[:2] if float(a[0]) <= best_ask + 0.01)
        max_liquidity_cash = top2_ask_shares * unit_cost_with_fee * 0.90
        final_max_cash = round(min(spend_cash, max_liquidity_cash), 2)

        if final_max_cash < min_lot_cash - 0.02:
            return {"action": "HOLD"}

        self.market_entries += 1
        self.peak_gap_in_trade = current_gap if side == "YES" else -current_gap
        return {
            "action": "BUY",
            "outcome": side,
            "maxCashUsd": final_max_cash,
        }


BOT = ApexBot()


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/decide":
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length))
            response = BOT.decide(payload)
            body = json.dumps(response, separators=(",", ":")).encode()
        except Exception:
            self.send_error(400)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format: str, *_args: Any) -> None:
        return


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 8080), Handler).serve_forever()
