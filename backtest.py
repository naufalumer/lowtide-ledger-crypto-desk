#!/usr/bin/env python3
"""Walk-forward sanity check for Lowtide Ledger on Kraken hourly data.

The rule set is fixed before looking at results: parameters live in
bot.py and are not tuned here. History is split in half; the first half
is reported as in-sample context and the second half as out-of-sample.
Fees are charged at 0.10% of traded notional on every rebalance, and
the headline number is shown with a 30% haircut, because backtests
flatter themselves. This is a sanity check on past data, not a promise.
"""

from __future__ import annotations

import math
import statistics

from bot import UNIVERSE, coin_view, kraken_closes, target_weights

FEE = 0.001
STEP_HOURS = 12


def run(closes: dict[str, list[float]], start: int, end: int) -> dict:
    equity = 100_000.0
    weights = {symbol: 0.0 for symbol in closes}
    daily: dict[int, float] = {}
    peak = equity
    max_dd = 0.0
    for hour in range(start, end):
        if hour % STEP_HOURS == 0:
            views = {s: coin_view(c[:hour + 1]) for s, c in closes.items()}
            wanted = target_weights(views)
            turnover = sum(abs(wanted[s] - weights[s]) for s in closes)
            equity *= 1.0 - FEE * turnover
            weights = wanted
        if hour + 1 < end:
            basket = sum(weights[s] * (closes[s][hour + 1] / closes[s][hour] - 1.0)
                         for s in closes)
            equity *= 1.0 + basket
        peak = max(peak, equity)
        max_dd = min(max_dd, equity / peak - 1.0)
        daily[hour // 24] = equity
    days = [daily[d] for d in sorted(daily)]
    splits = [math.log(b / a) for a, b in zip(days, days[1:])]
    if splits:
        mean = statistics.fmean(splits)
        var = statistics.pvariance(splits)
        mppm = (mean - 5.0 * var) * 365  # gamma 10 variance charge, annualised
    else:
        mppm = 0.0
    return {"return": equity / 100_000.0 - 1.0, "max_dd": max_dd, "mppm10": mppm}


def main() -> None:
    closes = {symbol: kraken_closes(pair) for symbol, pair in UNIVERSE.items()}
    length = min(len(c) for c in closes.values())
    closes = {s: c[-length:] for s, c in closes.items()}
    warm = 96
    mid = warm + (length - warm) // 2
    for label, start, end in [("in-sample", warm, mid),
                              ("out-of-sample", mid, length - 1)]:
        result = run(closes, start, end)
        print(f"{label}: hours={end - start} return={result['return']:+.2%} "
              f"max_dd={result['max_dd']:.2%} mppm10={result['mppm10']:+.3f} "
              f"(30% haircut mppm10={result['mppm10'] * 0.7:+.3f})")
    btc = closes["BTC-USD"]
    print(f"btc buy-and-hold same window: {btc[-1] / btc[warm] - 1:+.2%}")


if __name__ == "__main__":
    main()
