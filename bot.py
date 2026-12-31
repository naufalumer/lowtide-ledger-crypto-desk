#!/usr/bin/env python3
"""Lowtide Ledger: a low-gross, volatility-targeted spot crypto desk.

Idea in one paragraph: the score for this race punishes variance hard
(MPPM with gamma 10), so this desk would rather be small and steady than
right and loud. It only holds spot BTC, ETH and SOL, only when each coin
sits above its own three-day mean with positive one-day momentum, sizes
the whole basket as one correlated bet (crypto majors move together, so
three names are not three independent risks), scales gross down when
realised volatility runs hot, and rebalances in a few slices a day
instead of chasing every tick. A daily loss breaker flattens the book
and parks it until the next UTC day. No leverage, no shorts, no
averaging down into a falling coin: a name that loses its trend is sold
toward zero, never topped up.

Prices come from Kraken's public OHLC endpoint (no key). Orders go to
predicted.gg with client_order_id mf1.<commit8>.<n> so every race order
is attributable to the submitted commit. The sequence counter persists
in a state file and is reconciled against venue orders on restart, so a
restarted bot never reuses an idempotency key.
"""

from __future__ import annotations

import json
import math
import os
import statistics
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API_BASE = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
KRAKEN = "https://api.kraken.com/0/public/OHLC"
USER_AGENT = "lowtide-ledger-crypto-desk/1.0"

# symbol on predicted.gg -> Kraken pair name
UNIVERSE = {
    "BTC-USD": "XBTUSD",
    "ETH-USD": "ETHUSD",
    "SOL-USD": "SOLUSD",
}

TREND_HOURS = 72          # three days of hourly closes for the trend mean
MOMENTUM_HOURS = 24       # one day momentum check
VOL_TARGET_ANNUAL = 0.35  # scale gross so basket vol aims near this
GROSS_RISK_ON = 0.28      # BTC above trend: most we will ever hold
GROSS_NEUTRAL = 0.14      # BTC near trend
GROSS_RISK_OFF = 0.05     # BTC below trend: only a token in the strongest name
NAME_CAP = 0.12           # per-coin cap, fraction of equity
MIN_TRADE_USD = 250.0     # ignore dust rebalances
DRIFT_BAND = 0.04         # rebalance early if a name drifts this far (of equity)
REBALANCE_SECONDS = 12 * 3600  # twice a day: fee churn ate the edge at 4h
POLL_SECONDS = int(os.environ.get("BOT_POLL_SEC", "300"))
DAILY_LOSS_LIMIT = 0.008  # flatten and park for the day past -0.8%
FLATTEN_AT = os.environ.get("FLATTEN_AT", "2027-01-04T20:30:00Z")


def log(message: str) -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"{stamp} {message}", flush=True)


def http_json(url: str, api_key: str | None = None, payload: dict | None = None) -> dict:
    data = None if payload is None else json.dumps(payload).encode()
    headers = {"Accept": "application/json", "User-Agent": USER_AGENT,
               "Connection": "close"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    # The venue occasionally drops a connection mid-answer; order posts
    # carry an idempotency key, so a retry can never double-fill.
    last_error: Exception | None = None
    for attempt in range(4):
        request = urllib.request.Request(url, data=data, headers=headers,
                                         method="POST" if data else "GET")
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.loads(response.read().decode())
        except Exception as exc:
            last_error = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"request failed after retries: {last_error}")


def kraken_closes(pair: str) -> list[float]:
    """Hourly closes, oldest first, from Kraken public OHLC."""
    body = http_json(f"{KRAKEN}?pair={pair}&interval=60")
    if body.get("error"):
        raise RuntimeError(f"kraken {pair}: {body['error']}")
    series = next(v for k, v in body["result"].items() if k != "last")
    return [float(candle[4]) for candle in series]


def realised_vol_annual(closes: list[float]) -> float:
    """Annualised volatility from hourly log returns over the trend window."""
    window = closes[-(TREND_HOURS + 1):]
    returns = [math.log(b / a) for a, b in zip(window, window[1:]) if a > 0 and b > 0]
    if len(returns) < 12:
        return 1.0
    return statistics.pstdev(returns) * math.sqrt(24 * 365)


def coin_view(closes: list[float]) -> dict:
    """Trend, momentum and volatility snapshot for one coin."""
    price = closes[-1]
    trend_mean = statistics.fmean(closes[-TREND_HOURS:])
    momentum = price / closes[-MOMENTUM_HOURS] - 1.0
    return {
        "price": price,
        "above_trend": price > trend_mean,
        "trend_gap": price / trend_mean - 1.0,
        "momentum_1d": momentum,
        "vol": realised_vol_annual(closes),
    }


def target_weights(views: dict[str, dict]) -> dict[str, float]:
    """Desired fraction of equity per coin.

    Regime comes from BTC's distance to its three-day mean. Eligible
    names must be above trend with positive momentum; they share the
    gross budget in inverse-volatility proportion, each capped. The
    gross budget itself is volatility-scaled, because the scoring
    function charges for variance quadratically.
    """
    btc_gap = views["BTC-USD"]["trend_gap"]
    if btc_gap > 0.005:
        gross = GROSS_RISK_ON
    elif btc_gap < -0.005:
        gross = GROSS_RISK_OFF
    else:
        gross = GROSS_NEUTRAL

    eligible = {s: v for s, v in views.items()
                if v["above_trend"] and v["momentum_1d"] > 0}
    if gross == GROSS_RISK_OFF and eligible:
        strongest = max(eligible, key=lambda s: eligible[s]["momentum_1d"])
        eligible = {strongest: eligible[strongest]}
    if not eligible:
        return {symbol: 0.0 for symbol in views}

    basket_vol = statistics.fmean(v["vol"] for v in eligible.values())
    vol_scale = min(1.0, VOL_TARGET_ANNUAL / max(basket_vol, 0.05))
    gross *= max(0.35, vol_scale)

    inverse = {s: 1.0 / max(v["vol"], 0.05) for s, v in eligible.items()}
    total_inverse = sum(inverse.values())
    weights = {symbol: 0.0 for symbol in views}
    for symbol, inv in inverse.items():
        weights[symbol] = min(NAME_CAP, gross * inv / total_inverse)
    return weights


class Desk:
    def __init__(self) -> None:
        creds_path = os.environ["PREDICTED_CREDENTIALS_FILE"]
        creds = json.loads(Path(creds_path).read_text())
        self.api_key = creds["api_key"]
        self.handle = creds["handle"]
        self.commit8 = os.environ["RACE_COMMIT8"]
        self.state_path = Path(os.environ["BOT_STATE_FILE"])
        self.state = self._load_state()

    def _load_state(self) -> dict:
        if self.state_path.exists():
            return json.loads(self.state_path.read_text())
        return {"seq": 0, "day": None, "day_start_equity": None,
                "halted_day": None, "last_rebalance": 0}

    def save_state(self) -> None:
        self.state_path.write_text(json.dumps(self.state, indent=2) + "\n")

    def api(self, path: str, payload: dict | None = None) -> dict:
        return http_json(API_BASE + path, api_key=self.api_key, payload=payload)

    def sync_counter(self) -> None:
        """Never reuse a client_order_id after a restart."""
        try:
            page = self.api("/v1/orders?limit=200")
            orders = page.get("orders") or page.get("items") or []
            prefix = f"mf1.{self.commit8}."
            seen = [int(o["client_order_id"][len(prefix):]) for o in orders
                    if str(o.get("client_order_id", "")).startswith(prefix)
                    and str(o["client_order_id"][len(prefix):]).isdigit()]
            if seen:
                self.state["seq"] = max(self.state["seq"], max(seen))
        except Exception as exc:  # counter in state file still protects us
            log(f"counter sync skipped: {exc}")
        log(f"order counter at {self.state['seq']}")

    def equity_and_positions(self) -> tuple[float, dict[str, float]]:
        account = self.api("/v1/account")
        equity = float(account.get("equity") or account.get("equity_usd")
                       or account.get("balance") or 0)
        page = self.api("/v1/positions")
        rows = page.get("positions") or page.get("items") or []
        held: dict[str, float] = {}
        for row in rows:
            symbol = row.get("symbol")
            qty = float(row.get("qty") or row.get("quantity") or 0)
            if symbol in UNIVERSE and qty:
                held[symbol] = qty
        return equity, held

    def place(self, symbol: str, side: str, notional_usd: float) -> None:
        self.state["seq"] += 1
        client_id = f"mf1.{self.commit8}.{self.state['seq']}"
        order = {
            "client_order_id": client_id,
            "symbol": symbol,
            "asset_class": "crypto",
            "side": side,
            "type": "market",
            "notional": f"{notional_usd:.2f}",
            "time_in_force": "gtc",
        }
        if side == "sell":
            order["position_effect"] = "close"
        accepted = self.api("/v1/orders", payload=order)
        record = accepted.get("order") or {}
        log(f"order {client_id} {side} {symbol} ${notional_usd:,.0f} "
            f"status={record.get('status')} filled={record.get('filled_qty')}")
        self.save_state()

    def tick(self) -> None:
        now = datetime.now(timezone.utc)
        today = now.strftime("%Y-%m-%d")
        equity, held = self.equity_and_positions()
        views = {symbol: coin_view(kraken_closes(pair))
                 for symbol, pair in UNIVERSE.items()}
        held_usd = {s: held.get(s, 0.0) * views[s]["price"] for s in UNIVERSE}
        gross_now = sum(held_usd.values()) / equity if equity else 0.0
        log(f"tick equity=${equity:,.2f} gross={gross_now:.1%} "
            + " ".join(f"{s.split('-')[0]} mom={v['momentum_1d']:+.2%} "
                       f"gap={v['trend_gap']:+.2%} vol={v['vol']:.0%}"
                       for s, v in views.items()))

        if self.state["day"] != today:
            self.state.update(day=today, day_start_equity=equity)
            self.save_state()
        day_pnl = equity / self.state["day_start_equity"] - 1.0

        flatten_time = datetime.strptime(FLATTEN_AT, "%Y-%m-%dT%H:%M:%SZ") \
            .replace(tzinfo=timezone.utc)
        if now >= flatten_time:
            targets = {symbol: 0.0 for symbol in UNIVERSE}
            reason = "final flatten"
        elif day_pnl <= -DAILY_LOSS_LIMIT or self.state["halted_day"] == today:
            if self.state["halted_day"] != today:
                log(f"daily loss breaker tripped at {day_pnl:.2%}, flattening")
                self.state["halted_day"] = today
                self.save_state()
            targets = {symbol: 0.0 for symbol in UNIVERSE}
            reason = "loss breaker"
        else:
            targets = target_weights(views)
            reason = "rebalance"

        due = time.time() - self.state["last_rebalance"] >= REBALANCE_SECONDS
        drift = max((abs(targets[s] - held_usd[s] / equity) for s in UNIVERSE),
                    default=0.0)
        if reason == "rebalance" and not due and drift < DRIFT_BAND:
            log(f"holding, next rebalance in "
                f"{int(REBALANCE_SECONDS - (time.time() - self.state['last_rebalance']))}s "
                f"drift={drift:.1%}")
            return

        # Sells first so buys never stack on top of a stale book.
        for symbol in UNIVERSE:
            delta = targets[symbol] * equity - held_usd[symbol]
            if delta < -MIN_TRADE_USD:
                self.place(symbol, "sell", min(-delta, held_usd[symbol]))
        for symbol in UNIVERSE:
            delta = targets[symbol] * equity - held_usd[symbol]
            if delta > MIN_TRADE_USD:
                self.place(symbol, "buy", delta)
        self.state["last_rebalance"] = time.time()
        self.save_state()
        log(f"{reason} done, targets=" +
            ",".join(f"{s.split('-')[0]} {w:.1%}" for s, w in targets.items()))


def main() -> int:
    desk = Desk()
    log(f"lowtide ledger live handle={desk.handle} commit8={desk.commit8} "
        f"poll={POLL_SECONDS}s flatten_at={FLATTEN_AT}")
    desk.sync_counter()
    while True:
        try:
            desk.tick()
        except Exception as exc:
            log(f"tick error: {type(exc).__name__}: {exc}")
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    sys.exit(main())
