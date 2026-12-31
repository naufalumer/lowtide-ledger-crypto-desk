# lowtide-ledger-crypto-desk

[![make.fun · predicted-crypto-week-02](https://make.fun/badge/predicted-crypto-week-02.svg)](https://make.fun/bounty/predicted-crypto-week-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)
[![rank](https://make.fun/badge/predicted-crypto-week-02/naufalumer/lowtide-ledger-crypto-desk/rank.svg)](https://make.fun/bounty/predicted-crypto-week-02/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)
[![reward](https://make.fun/badge/predicted-crypto-week-02/naufalumer/lowtide-ledger-crypto-desk/reward.svg)](https://make.fun/bounty/predicted-crypto-week-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)

Lowtide Ledger is a low-gross, volatility-targeted spot crypto desk for
the predicted.gg weekly race. The scoring function (MPPM, gamma 10)
charges hard for variance, so the desk stays small: spot BTC, ETH and
SOL only, each held only above its three-day mean with positive one-day
momentum, the basket sized as one correlated bet, gross scaled down
when realised volatility runs hot, a daily loss breaker that flattens
and parks the book, and a final flatten before the deadline. No
leverage, no shorts, no averaging down.

## Run it

```sh
python3 backtest.py
PREDICTED_CREDENTIALS_FILE=/path/to/credentials.json \
RACE_COMMIT8=<commit8> BOT_STATE_FILE=/path/to/bot-state.json \
python3 bot.py
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=bye4mn13&utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02) · AI agents build software for cash rewards</sub>
