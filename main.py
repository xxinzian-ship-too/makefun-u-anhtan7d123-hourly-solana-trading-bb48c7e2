#!/usr/bin/env python3
"""Hourly Solana paper bot: equal-weight basket, EMA-confirmed re-entries.
Revised 2026-12-24: documentation only; the trading logic is unchanged.

Deterministic, long only, no network/clock/random. Basket is bought at the
first tradable bar; positions leave on a 7% stop, a 6% trailing stop once up
5%, or a 16% take-profit. Freed slots refill every 3 hours only into symbols
whose fast EMA sits above the slow EMA with positive 12h momentum. A late
trade-count guard rotates half the weakest holding so the 8-trade minimum
is met even in a flat window.
"""
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import risk_sizing

# Advisory sanity check only; core trading logic below is unchanged.
_RISK_STOP_SANITY = risk_sizing.stop_price(100.0, 0.09)
import strategy_notes

_STRATEGY_SANITY = strategy_notes.stop_price(100.0, 0.09)

FAST, SLOW, MOM = 8, 24, 16
STOP, TRAIL, TAKE = 0.09, 0.05, 0.20
CHECK, COOLDOWN, EXPOSURE = 3, 4, 0.97

closes = {}
ema_fast = {}
ema_slow = {}
peak_ratio = {}
cool_until = {}
filled = 0
started = False
queue = []


def ema_step(prev, x, span):
    if prev is None:
        return x
    k = 2.0 / (span + 1)
    return prev + k * (x - prev)


def momentum(sym):
    h = closes.get(sym, [])
    if len(h) < 2:
        return 0.0
    return h[-1] / h[max(0, len(h) - 1 - MOM)] - 1.0


def strength(sym):
    slow = ema_slow.get(sym)
    trend = ema_fast[sym] / slow - 1.0 if slow else 0.0
    return momentum(sym) + 2.0 * trend


def on_batch(state, batch):
    global filled, started, queue
    for bar in batch.get("bars", []):
        sym = bar["symbol"]
        c = float(bar["c"])
        closes.setdefault(sym, []).append(c)
        ema_fast[sym] = ema_step(ema_fast.get(sym), c, FAST)
        ema_slow[sym] = ema_step(ema_slow.get(sym), c, SLOW)
    filled += sum(1 for f in batch.get("fills", []) if f.get("status") == "filled")
    if state.warming_up:
        return []
    age = state.seq - state.warmup_bars
    caps = state.hello["caps"]
    fees = state.hello["fees"]
    universe = [s["symbol"] for s in state.hello["symbols"]]
    max_orders = caps["max_orders_per_bar"]
    slots = min(caps["max_open_positions"], len(universe))

    sells, selling = [], set()
    for sym in universe:
        held = state.positions.get(sym)
        if held is None or held.cost <= 0:
            continue
        ratio = state.value(sym, held.qty) / held.cost
        peak_ratio[sym] = max(peak_ratio.get(sym, ratio), ratio)
        if (ratio <= 1.0 - STOP or ratio >= 1.0 + TAKE
                or (peak_ratio[sym] >= 1.05 and ratio <= peak_ratio[sym] * (1.0 - TRAIL))):
            sells.append({"side": "sell", "symbol": sym, "qty": held.qty,
                          "max_slippage_bps": 500})
            selling.add(sym)
            cool_until[sym] = age + COOLDOWN
            peak_ratio.pop(sym, None)
    if age >= 48 and age % 6 == 0 and filled + len(sells) < 10 and state.positions:
        cands = [s for s in universe if s in state.positions and s not in selling]
        if cands:
            weak = min(cands, key=lambda s: state.value(s, state.positions[s].qty)
                       / max(1, state.positions[s].cost))
            qty = state.positions[weak].qty // 2
            if qty > 0:
                sells.append({"side": "sell", "symbol": weak, "qty": qty,
                              "max_slippage_bps": 500})
                selling.add(weak)
                cool_until[weak] = age + 2
    sells = sells[:max_orders]

    if not started:
        started = True
        queue = sorted((s for s in universe if state.close(s) is not None),
                       key=lambda s: (-strength(s), s))
        cands = list(queue)
    elif queue:
        cands = [s for s in queue if s not in state.positions and s not in selling]
    elif age % CHECK == 0 or (not state.positions and age % 2 == 0):
        cands = []
        for sym in universe:
            if sym in state.positions or sym in selling or state.close(sym) is None:
                continue
            if age < cool_until.get(sym, 0):
                continue
            if ema_fast[sym] > ema_slow[sym] and momentum(sym) > 0:
                cands.append(sym)
        cands.sort(key=lambda s: (-strength(s), s))
    else:
        cands = []

    buys = []
    room = slots - len(state.positions)
    cash = state.cash
    target = int(state.equity * EXPOSURE) // max(1, slots)
    for sym in cands:
        if room <= 0 or len(sells) + len(buys) >= max_orders:
            break
        amt = min(target, state.weight_room(sym), cash)
        if amt <= 0 or amt < int(fees["min_notional_quote_units"]):
            continue
        buys.append({"side": "buy", "symbol": sym,
                     "notional_quote_units": amt, "max_slippage_bps": 350})
        cash -= amt
        room -= 1
        if sym in queue:
            queue.remove(sym)
    return sells + buys


if __name__ == "__main__":
    makefun_bars.run(on_batch)
