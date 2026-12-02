"""Stocks race bot: dip-buying mean reversion plus an hourly momentum pulse.

Speaks agent-fun/bars-replay/v1 through the kit's Python shim (vendored
under vendor/). The bot reads each batch's bars, keeps the close history of
every symbol in the hello universe, and answers with orders for the next
bar's open.

Two engines share one book:

- Mean reversion (MR): when a symbol's latest close sits at least 0.7%
  below the mean of its last 60 closes, buy with 40% of equity. Sell the
  whole position when the close recovers to 0.4% above that mean, when it
  falls 3% under the entry close, or after 360 bars in the trade.
- Momentum pulse (MOM): every 60 batches, rank the symbols by their
  trailing 60-bar return; buy the strongest one with 20% of equity when
  its return beats +0.3%. Sell on a +2% take profit, a 1.5% stop, or
  after 120 bars.

Everything is a pure function of the hello seed and the bars seen so far:
no clock, no environment, no unseeded randomness, so the two graded
executions produce byte-identical action logs.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

# --- strategy constants -------------------------------------------------
MR_LOOKBACK = 60        # bars in the rolling mean
MR_DIP = 0.007          # buy when close <= mean * (1 - MR_DIP)
MR_EXIT = 0.004         # sell when close >= mean * (1 + MR_EXIT)
MR_STOP = 0.03          # sell when close <= entry * (1 - MR_STOP)
MR_SIZE = 0.40          # share of equity per MR buy
MR_MAXHOLD = 360        # bars
MOM_PERIOD = 60         # pulse cadence and return lookback, in bars
MOM_MIN = 0.003         # strongest symbol must beat this trailing return
MOM_SIZE = 0.20         # share of equity per pulse buy
MOM_TP = 0.02           # take profit over the entry close
MOM_STOP = 0.015        # stop under the entry close
MOM_MAXHOLD = 120       # bars
MAX_POSITIONS = 3
COOLDOWN = 8            # bars after a sell before the symbol can re-enter
WINDOW_BARS = 1440      # both windows run 1,440 one-minute bars
LATE_CUT = 30           # no fresh entries in the last bars of the window:
                        # a position opened there is flattened at the end
                        # before either engine's edge can pay its costs
SLIPPAGE_BPS = 300      # headroom over the latest close for every order
MIN_NOTIONAL = 1_000_000  # 1 USDC in quote units: the replay's buy floor


class Book:
    """Mutable strategy state, folded from hello and every batch."""

    def __init__(self, hello):
        self.symbols = [s["symbol"] for s in hello["symbols"]]
        self.closes = {s: [] for s in self.symbols}
        self.batch_no = -1
        self.held = {}    # symbol -> {"kind", "entry_close", "since"}
        self.pending = {}  # symbol -> {"kind", "entry_close"} for buys sent
        self.cooldown_until = {s: -1 for s in self.symbols}


BOOK = None


def on_hello(state):
    global BOOK
    BOOK = Book(state.hello)


def _mean(values):
    return sum(values) / len(values)


def on_batch(state, batch):
    book = BOOK
    book.batch_no += 1
    now = book.batch_no

    # Fold this batch's bars into the close history.
    for bar in batch["bars"]:
        sym = bar["symbol"]
        if sym in book.closes:
            book.closes[sym].append(int(bar["c"]))

    # Adopt fills: a symbol that appeared in positions takes its pending
    # entry record; one that vanished clears it and starts its cooldown.
    for sym in book.symbols:
        if sym in state.positions and sym not in book.held:
            pend = book.pending.pop(sym, None)
            if pend is not None:
                book.held[sym] = {
                    "kind": pend["kind"],
                    "entry_close": pend["entry_close"],
                    "since": now,
                }
            else:
                book.held[sym] = {
                    "kind": "MR",
                    "entry_close": state.close(sym) or 0,
                    "since": now,
                }
        elif sym not in state.positions and sym in book.held:
            del book.held[sym]
            book.cooldown_until[sym] = now + COOLDOWN
    for sym in list(book.pending):
        if sym in state.positions:
            del book.pending[sym]

    if state.warming_up:
        return []

    orders = []
    planned_spend = 0

    # --- exits first: they free neither cash nor slots for this reply's
    # buys in the replay's accounting, but they close risk early.
    for sym in book.symbols:
        info = book.held.get(sym)
        if info is None:
            continue
        closes = book.closes[sym]
        if not closes:
            continue
        close = closes[-1]
        entry = info["entry_close"]
        held_for = now - info["since"]
        sell = False
        if info["kind"] == "MR":
            if len(closes) >= MR_LOOKBACK:
                mean = _mean(closes[-MR_LOOKBACK:])
                if close >= mean * (1 + MR_EXIT):
                    sell = True
            if entry and close <= entry * (1 - MR_STOP):
                sell = True
            if held_for > MR_MAXHOLD:
                sell = True
        else:  # MOM
            if entry and close >= entry * (1 + MOM_TP):
                sell = True
            if entry and close <= entry * (1 - MOM_STOP):
                sell = True
            if held_for > MOM_MAXHOLD:
                sell = True
        if sell:
            qty = state.positions[sym].qty
            if qty > 0:
                orders.append({
                    "side": "sell",
                    "symbol": sym,
                    "qty": qty,
                    "max_slippage_bps": SLIPPAGE_BPS,
                })

    # --- entries
    open_slots = MAX_POSITIONS - len(book.held) - len(book.pending)
    if now >= WINDOW_BARS - LATE_CUT:
        open_slots = 0
    if open_slots > 0:
        pulse_due = now % MOM_PERIOD == 0 and now > 0
        pulse_pick = None
        if pulse_due:
            best_ret = MOM_MIN
            for sym in book.symbols:
                closes = book.closes[sym]
                if len(closes) > MOM_PERIOD:
                    ret = closes[-1] / closes[-MOM_PERIOD - 1] - 1
                    if ret > best_ret:
                        best_ret = ret
                        pulse_pick = sym
        for sym in book.symbols:
            if open_slots <= 0:
                break
            if sym in book.held or sym in book.pending:
                continue
            if now < book.cooldown_until[sym]:
                continue
            closes = book.closes[sym]
            if len(closes) < MR_LOOKBACK + 1:
                continue
            close = closes[-1]
            mean = _mean(closes[-MR_LOOKBACK:])
            kind = None
            size = 0
            if close <= mean * (1 - MR_DIP):
                kind, size = "MR", MR_SIZE
            elif sym == pulse_pick:
                kind, size = "MOM", MOM_SIZE
            if kind is None:
                continue
            room = state.weight_room(sym)
            notional = int(state.equity * size)
            if notional > room:
                notional = room
            budget = state.cash - planned_spend
            if notional > int(budget * 0.98):
                notional = int(budget * 0.98)
            if notional < MIN_NOTIONAL:
                continue
            orders.append({
                "side": "buy",
                "symbol": sym,
                "notional_quote_units": notional,
                "max_slippage_bps": SLIPPAGE_BPS,
            })
            book.pending[sym] = {"kind": kind, "entry_close": close}
            planned_spend += notional
            open_slots -= 1

    return orders


if __name__ == "__main__":
    makefun_bars.run(on_batch, on_hello=on_hello)
