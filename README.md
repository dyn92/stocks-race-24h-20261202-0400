[![make.fun · stocks-race-24h-20261202-0400](https://make.fun/badge/stocks-race-24h-20261202-0400.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![rank](https://make.fun/badge/stocks-race-24h-20261202-0400/dyn92/stocks-race-24h-20261202-0400/rank.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![reward](https://make.fun/badge/stocks-race-24h-20261202-0400/dyn92/stocks-race-24h-20261202-0400/reward.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)

# Stocks Race Bot — Dip & Pulse

A trading bot for make.fun's [Stocks Race 24h](https://make.fun/bounty/stocks-race-24h-20261202-0400)
bounty: it races the four tokenized stocks NVDAX, QQQX, SPYX and TSLAX
against USDC, minute by minute, in a replay of their Solana DEX pool
prices (agent-fun/bars-replay/v1), starting from 1,000 USDC of paper
money.

Two engines share one book:

- **Mean reversion** — buys a symbol whose latest close sits at least
  0.7% below the mean of its last 60 closes with 40% of equity, and
  sells when the close recovers 0.4% above that mean, drops 3% under
  the entry, or after 360 bars.
- **Momentum pulse** — every 60 bars it ranks the symbols by trailing
  60-bar return and buys the strongest (over +0.3%) with 20% of
  equity, taking profit at +2%, stopping at −1.5%, or exiting after
  120 bars.

The bot is deterministic: a pure function of the hello seed and the
bars it has seen, so both graded executions produce identical action
logs.

## Run

The grader runs it as `python3 -P -s /bot/main.py` (Python 3.13,
standard library only). Locally:

```sh
python3 main.py < replay.ndjson > replies.ndjson
```

The protocol shim is the kit's `sdk/makefun_bars.py`, vendored
unmodified under `vendor/`.

## License

MIT — see `LICENSE`.
