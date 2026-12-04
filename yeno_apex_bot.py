#!/usr/bin/env python3
"""ApexBot: /decide strategy for the YeNo x Builderr Volume Bot Challenge.

Contract (yeno-evaluator-contract.md): $10 start, $5 fee-inclusive BUY ceiling,
$1,000 completed-cycle volume in 24 hours, one position at a time, flat at the
first clean crossing. Ranking is cash at that crossing.

Design in one paragraph. A round trip costs two fee layers on each side plus
the spread, so a cycle only keeps cash if the price moves in its favour by more
than that. The bot buys only when the BTC reference says a side is worth more
than its ask by at least the round-trip fees plus a margin, and only when a BTC
move in the last few seconds explains that difference (a quote that has not yet
caught up, rather than a disagreement about volatility). Fair value is a normal
model of the BTC gap and time left, with volatility read back from the book
itself. It sells when the bid has caught up, after a short maximum hold, on a
per-share stop, and always before the close. The required margin rises
automatically while completed cycles are losing money.

Input handling: any missing, null, stale, provisional or malformed field makes
the bot more conservative; no input raises out of `decide`. Without a usable
BTC reference the bot does not open positions.
"""

from __future__ import annotations

import json
import math
from collections import OrderedDict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from statistics import NormalDist, median
from typing import Any

# --- Sizing -----------------------------------------------------------------
BUY_CEILING_MARGIN_USD = 0.02       # stay this far under the evaluator ceiling
CASH_BUFFER_USD = 0.02
DEFAULT_MIN_ORDER_SIZE = 5.0
TICK = 0.01

# --- Entry ------------------------------------------------------------------
ENTRY_MAX_SECONDS = 285.0
ENTRY_MIN_SECONDS = 22.0
MIN_ASK = 0.25
MAX_ASK = 0.94
MAX_SPREAD = 0.03
EDGE_MARGIN = 0.015                 # required fair-minus-ask beyond round-trip fees, per share
MOVE_SHARE_OF_EDGE = 0.5            # part of the required edge a recent BTC move must explain
MOVE_LOOKBACK_SECONDS = 4.0
MOVE_MIN_SPAN_SECONDS = 1.5
MAX_HISTORY_GAP_SECONDS = 12.0
MAX_FILLS_PER_MARKET = 8
MAX_BUY_ATTEMPTS_PER_MARKET = 16
BUY_RETRY_COOLDOWN_SECONDS = 1.0

# --- Adaptive margin ----------------------------------------------------------
LOSS_EWMA_ALPHA = 0.25              # weight of the newest completed cycle
SLIPPAGE_EWMA_ALPHA = 0.35          # weight of the newest fill
LOSS_PENALTY_MULTIPLIER = 2.0       # required edge added per unit of recent loss per share
DRAWDOWN_PENALTY_PER_USD = 0.03     # required edge added per dollar below the first cash balance seen
MAX_PENALTY = 0.30                  # per share, all penalty terms together
PENALTY_DECAY_PER_MARKET = 0.97     # lets the bot test the market again after a quiet spell

# --- Exit -------------------------------------------------------------------
HARVEST_SECONDS = 18.0              # always sell at or below this time to close
MAX_BID = 0.99                      # nothing better is available; sell
CAUGHT_UP_EDGE = 0.02               # sell once fair-minus-bid is this small
MAX_HOLD_SECONDS = 6.0
STOP_LOSS_PER_SHARE_USD = 0.10

# --- Reference data ---------------------------------------------------------
MAX_REFERENCE_AGE_SECONDS = 1.5
PRIOR_VOL_FRACTION = 8.8e-5         # BTC move per sqrt(second) as a fraction of price (~49% annualised)
VOL_CAP_VS_PRIOR = 4.0
VOL_FLOOR_VS_PRIOR = 0.25
IMPLIED_MIN_ABS_Z = 0.35            # ignore near-even quotes when reading volatility from the book
IMPLIED_MIN_MARKET_SAMPLES = 6
IMPLIED_MIN_GLOBAL_SAMPLES = 20

DEFAULT_TARGET_VOLUME_USD = 1000.0
MAX_TRACKED_MARKETS = 8
_NORMAL = NormalDist()


def _num(value: Any) -> float | None:
    """Finite float or None. Booleans, nulls and non-numeric values give None."""
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _levels(rows: Any, *, descending: bool) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for row in rows if isinstance(rows, (list, tuple)) else []:
        try:
            price, size = _num(row[0]), _num(row[1])
        except (IndexError, KeyError, TypeError):
            continue
        if price is not None and size is not None and 0.0 < price < 1.0 and size > 0.0:
            out.append((price, size))
    return sorted(out, reverse=descending)


def _buy_unit_cost(price: float) -> float:
    """Cash per share for a BUY at `price`, both fee layers included."""
    return price * (1.01 + 0.07 * (1.0 - price))


def _sell_unit_net(price: float) -> float:
    """Cash per share received for a SELL at `price`, both fee layers deducted."""
    return price * (0.99 - 0.07 * (1.0 - price))


def _round_trip_fees(price: float) -> float:
    """Both fee layers on a buy and a sell at `price`, per share."""
    return 2.0 * price * (0.01 + 0.07 * (1.0 - price))


def _phi(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


class _MarketState:
    __slots__ = ("gaps", "implied", "fills", "attempts", "last_attempt_seconds", "position_open",
                 "entry_seconds", "entry_shares", "cash_before_entry", "attempt_ask")

    def __init__(self) -> None:
        self.gaps: deque[tuple[float, float]] = deque(maxlen=4000)  # (secondsToClose, btc - target)
        self.implied: deque[float] = deque(maxlen=120)              # book-implied volatility samples
        self.fills = 0
        self.attempts = 0
        self.last_attempt_seconds: float | None = None
        self.position_open = False
        self.entry_seconds = 0.0
        self.entry_shares = 0.0
        self.cash_before_entry: float | None = None
        self.attempt_ask: float | None = None


class ApexBot:
    def __init__(self) -> None:
        self.markets: OrderedDict[str, _MarketState] = OrderedDict()
        self.implied: deque[float] = deque(maxlen=400)
        self.loss_per_share = 0.0  # EWMA of net loss per share on completed cycles (negative = winning)
        self.slippage = 0.0        # EWMA of fill price minus the ask seen when deciding
        self.start_cash: float | None = None  # first flat cash balance seen by this process

    # ------------------------------------------------------------------ public
    def decide(self, observation: Any) -> dict[str, Any]:
        try:
            return self._decide(observation)
        except Exception:  # noqa: BLE001 - never answer with an error
            return self._fallback(observation)

    @staticmethod
    def _fallback(observation: Any) -> dict[str, Any]:
        """Used only if `_decide` raised: close any position, otherwise do nothing."""
        try:
            if observation["account"]["position"] is not None:
                return {"action": "SELL"}
        except Exception:  # noqa: BLE001
            pass
        return {"action": "HOLD"}

    # ---------------------------------------------------------------- internals
    def _state(self, market_id: str) -> _MarketState:
        state = self.markets.get(market_id)
        if state is None:
            state = self.markets[market_id] = _MarketState()
            self.loss_per_share *= PENALTY_DECAY_PER_MARKET
            self.slippage *= PENALTY_DECAY_PER_MARKET
            while len(self.markets) > MAX_TRACKED_MARKETS:
                self.markets.popitem(last=False)
        return state

    @staticmethod
    def _read_reference(observation: dict[str, Any]) -> tuple[bool, float, float]:
        """Return (usable, btc_mid, gap). Unusable: absent, null, provisional, stale or future-stamped."""
        reference = observation.get("reference")
        if not isinstance(reference, dict):
            return False, 0.0, 0.0
        btc_mid = _num(reference.get("btcMidUsd"))
        target = _num(reference.get("openingTargetUsd"))
        if btc_mid is None or target is None or btc_mid <= 0.0 or target <= 0.0:
            return False, 0.0, 0.0
        if reference.get("targetProvisional", True) is not False:
            return False, 0.0, 0.0
        now = _num(observation.get("timestamp"))
        if now is not None:
            observed_at = _num(reference.get("observedAt"))
            target_at = _num(reference.get("targetObservedAt"))
            if observed_at is None or now - observed_at > MAX_REFERENCE_AGE_SECONDS or observed_at > now + 1e-6:
                return False, 0.0, 0.0
            if target_at is not None and target_at > now + 1e-6:
                return False, 0.0, 0.0
        return True, btc_mid, btc_mid - target

    def _volatility(self, state: _MarketState, btc_mid: float) -> float | None:
        """Book-implied BTC volatility in USD per sqrt(second); None until enough quotes were seen."""
        if len(state.implied) >= IMPLIED_MIN_MARKET_SAMPLES:
            vol = median(state.implied)
        elif len(self.implied) >= IMPLIED_MIN_GLOBAL_SAMPLES:
            vol = median(self.implied)
        else:
            return None
        prior = PRIOR_VOL_FRACTION * btc_mid
        return min(max(vol, prior * VOL_FLOOR_VS_PRIOR), prior * VOL_CAP_VS_PRIOR)

    def _record_implied(self, state: _MarketState, seconds: float, gap: float, yes_book: Any) -> None:
        bids, asks, _ = yes_book
        if not bids or not asks or seconds < 5.0:
            return
        mid = 0.5 * (bids[0][0] + asks[0][0])
        if not 0.05 < mid < 0.95:
            return
        z = _NORMAL.inv_cdf(mid)
        if abs(z) < IMPLIED_MIN_ABS_Z or z * gap <= 0.0:
            return
        sample = gap / (z * math.sqrt(seconds))
        state.implied.append(sample)
        self.implied.append(sample)

    def _decide(self, observation: Any) -> dict[str, Any]:
        if not isinstance(observation, dict):
            return {"action": "HOLD"}
        market = observation.get("market") if isinstance(observation.get("market"), dict) else {}
        account = observation.get("account") if isinstance(observation.get("account"), dict) else {}
        books = observation.get("books") if isinstance(observation.get("books"), dict) else {}
        rules = observation.get("rules") if isinstance(observation.get("rules"), dict) else {}

        position = account.get("position")
        if not isinstance(position, dict):
            position = None
        seconds = _num(market.get("secondsToClose"))
        if seconds is None:
            return {"action": "SELL"} if position is not None else {"action": "HOLD"}

        cash = _num(account.get("cashUsd"))
        target_volume = _num(rules.get("targetVolumeUsd")) or DEFAULT_TARGET_VOLUME_USD
        volume = _num(account.get("eligibleVolumeUsd")) or 0.0

        state = self._state(str(market.get("id", "")))
        side_books: dict[str, tuple[list[tuple[float, float]], list[tuple[float, float]], float]] = {}
        for side in ("YES", "NO"):
            raw = books.get(side) if isinstance(books.get(side), dict) else {}
            min_size = _num(raw.get("minOrderSize"))
            side_books[side] = (
                _levels(raw.get("bids"), descending=True),
                _levels(raw.get("asks"), descending=False),
                min_size if min_size is not None and min_size > 0 else DEFAULT_MIN_ORDER_SIZE,
            )

        usable, btc_mid, gap = self._read_reference(observation)
        vol: float | None = None
        if usable:
            state.gaps.append((seconds, gap))
            self._record_implied(state, seconds, gap, side_books["YES"])
            vol = self._volatility(state, btc_mid)

        if position is not None:
            if not state.position_open:
                state.position_open = True
                state.fills += 1
                state.entry_seconds = seconds
                state.entry_shares = _num(position.get("shares")) or 0.0
                buy_gross = _num(position.get("buy_gross_usd"))
                if buy_gross and state.entry_shares > 0.0 and state.attempt_ask is not None:
                    slip = buy_gross / state.entry_shares - state.attempt_ask
                    self.slippage += SLIPPAGE_EWMA_ALPHA * (slip - self.slippage)
            return self._manage(position, state, seconds, usable, gap, vol, side_books)

        if state.position_open:  # a cycle just completed: learn from its result
            state.position_open = False
            if cash is not None and state.cash_before_entry is not None and state.entry_shares > 0.0:
                loss = (state.cash_before_entry - cash) / state.entry_shares
                self.loss_per_share += LOSS_EWMA_ALPHA * (loss - self.loss_per_share)
            state.cash_before_entry = None

        if cash is not None and self.start_cash is None:
            self.start_cash = cash
        if volume >= target_volume or cash is None or not usable or vol is None:
            return {"action": "HOLD"}
        return self._enter(cash, rules, state, seconds, gap, vol, side_books)

    # ------------------------------------------------------------------- exits
    def _manage(self, position: dict[str, Any], state: _MarketState, seconds: float, usable: bool,
                gap: float, vol: float | None, side_books: dict[str, Any]) -> dict[str, Any]:
        sell = {"action": "SELL"}
        side = str(position.get("outcome", ""))
        shares = _num(position.get("shares")) or 0.0
        if side not in side_books or shares <= 0.0:
            return sell
        bids = side_books[side][0]
        if seconds <= HARVEST_SECONDS:
            return sell
        if not bids:
            return {"action": "HOLD"}  # nothing to sell into yet
        best_bid = bids[0][0]
        if best_bid >= MAX_BID - 1e-9:
            return sell
        if (_num(position.get("sell_gross_usd")) or 0.0) > 0.0:
            return sell  # an exit is already partly filled: finish it
        if state.entry_seconds - seconds >= MAX_HOLD_SECONDS:
            return sell
        if not usable or vol is None:
            return sell  # no information left to justify holding

        remaining = shares
        proceeds = 0.0
        for price, size in bids:
            take = min(remaining, size)
            proceeds += take * _sell_unit_net(price)
            remaining -= take
            if remaining <= 1e-9:
                break
        if remaining > 1e-9:
            proceeds += remaining * _sell_unit_net(bids[-1][0])
        paid = (_num(position.get("buy_gross_usd")) or 0.0) + (_num(position.get("buy_fees_usd")) or 0.0)
        if proceeds - paid <= -STOP_LOSS_PER_SHARE_USD * shares:
            return sell

        favourable = gap if side == "YES" else -gap
        fair = _phi(favourable / (vol * math.sqrt(max(seconds, 1.0))))
        if fair - best_bid <= CAUGHT_UP_EDGE:
            return sell
        return {"action": "HOLD"}

    # ----------------------------------------------------------------- entries
    def _enter(self, cash: float, rules: dict[str, Any], state: _MarketState, seconds: float,
               gap: float, vol: float, side_books: dict[str, Any]) -> dict[str, Any]:
        hold = {"action": "HOLD"}
        if not (ENTRY_MIN_SECONDS <= seconds <= ENTRY_MAX_SECONDS):
            return hold
        if state.fills >= MAX_FILLS_PER_MARKET or state.attempts >= MAX_BUY_ATTEMPTS_PER_MARKET:
            return hold
        if state.last_attempt_seconds is not None and state.last_attempt_seconds - seconds < BUY_RETRY_COOLDOWN_SECONDS:
            return hold

        # BTC move over the last few seconds: measured from the oldest sample inside the
        # lookback, or from the one just before it when calls are sparse.
        past: tuple[float, float] | None = None
        for row in state.gaps:
            age = row[0] - seconds
            if age > MAX_HISTORY_GAP_SECONDS:
                continue
            if age > MOVE_LOOKBACK_SECONDS:
                past = row
                continue
            if age >= MOVE_MIN_SPAN_SECONDS:
                past = row
            break
        if past is None:
            return hold
        move = gap - past[1]
        if move == 0.0:
            return hold
        side = "YES" if move > 0 else "NO"

        bids, asks, min_size = side_books[side]
        if not bids or not asks:
            return hold
        best_bid, best_ask = bids[0][0], asks[0][0]
        if not (MIN_ASK - 1e-9 <= best_ask <= MAX_ASK + 1e-9) or best_ask - best_bid > MAX_SPREAD + 1e-9:
            return hold

        sigma = vol * math.sqrt(max(seconds, 1.0))
        favourable = gap if side == "YES" else -gap
        fair = _phi(favourable / sigma)
        penalty = min(LOSS_PENALTY_MULTIPLIER * max(self.loss_per_share, 0.0) + max(self.slippage, 0.0)
                      + DRAWDOWN_PENALTY_PER_USD * max((self.start_cash or cash) - cash, 0.0), MAX_PENALTY)
        required = _round_trip_fees(best_ask) + EDGE_MARGIN + penalty
        if fair - best_ask < required:
            return hold
        mid = 0.5 * (best_bid + best_ask)
        density = math.exp(-0.5 * _NORMAL.inv_cdf(mid) ** 2) / math.sqrt(2.0 * math.pi)
        if density * abs(move) / sigma < MOVE_SHARE_OF_EDGE * required:
            return hold

        ceiling = min(_num(rules.get("maximumBuyCashUsd")) or 5.0, 5.0)
        spendable = min(ceiling - BUY_CEILING_MARGIN_USD, cash - CASH_BUFFER_USD)
        unit = _buy_unit_cost(min(best_ask + TICK, 0.99))
        need = min_size * unit + 0.01
        ask_depth = sum(size for price, size in asks if price <= best_ask + TICK + 1e-9)
        bid_depth = sum(size for price, size in bids if price >= best_bid - 2 * TICK - 1e-9)
        if ask_depth < min_size or bid_depth < min_size:
            return hold
        max_cash = min(spendable, min(ask_depth, bid_depth) * unit)
        max_cash = math.floor(max_cash * 100.0 + 1e-9) / 100.0
        if max_cash < need:
            return hold

        state.attempts += 1
        state.last_attempt_seconds = seconds
        state.cash_before_entry = cash
        state.attempt_ask = best_ask
        return {"action": "BUY", "outcome": side, "maxCashUsd": max_cash}


BOT = ApexBot()


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/decide":
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length))
        except Exception:  # noqa: BLE001 - unreadable request: the safe answer is to do nothing
            payload = None
        body = json.dumps(BOT.decide(payload), separators=(",", ":")).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format: str, *_args: Any) -> None:
        return


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 8080), Handler).serve_forever()
