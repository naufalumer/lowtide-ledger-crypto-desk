"""Unit checks for the pure strategy functions (no network)."""

from bot import coin_view, target_weights


def view(gap, momentum, vol=0.45):
    return {"price": 100.0, "above_trend": gap > 0, "trend_gap": gap,
            "momentum_1d": momentum, "vol": vol}


def test_risk_on_weights_capped_and_positive():
    views = {s: view(0.03, 0.02) for s in ("BTC-USD", "ETH-USD", "SOL-USD")}
    weights = target_weights(views)
    assert all(0 < w <= 0.12 for w in weights.values())
    assert sum(weights.values()) <= 0.28


def test_no_eligible_name_means_cash():
    views = {s: view(-0.03, -0.02) for s in ("BTC-USD", "ETH-USD", "SOL-USD")}
    assert all(w == 0 for w in target_weights(views).values())


def test_risk_off_holds_only_strongest():
    views = {"BTC-USD": view(-0.03, 0.01), "ETH-USD": view(0.02, 0.05),
             "SOL-USD": view(0.01, 0.02)}
    weights = target_weights(views)
    held = [s for s, w in weights.items() if w > 0]
    assert held == ["ETH-USD"]


def test_hot_volatility_shrinks_gross():
    calm = {s: view(0.03, 0.02, vol=0.30) for s in ("BTC-USD", "ETH-USD", "SOL-USD")}
    hot = {s: view(0.03, 0.02, vol=0.90) for s in ("BTC-USD", "ETH-USD", "SOL-USD")}
    assert sum(target_weights(hot).values()) < sum(target_weights(calm).values())


def test_coin_view_reads_a_rising_series():
    closes = [100.0 + i * 0.1 for i in range(120)]
    snapshot = coin_view(closes)
    assert snapshot["above_trend"] and snapshot["momentum_1d"] > 0
