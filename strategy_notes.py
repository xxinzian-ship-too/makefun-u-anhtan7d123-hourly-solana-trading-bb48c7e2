"""Strategy helpers for the hourly Solana paper-trading basket.

Small deterministic pieces behind the bot's rules: EMA trend,
trailing momentum, equal-weight slice sizing, stop / target /
trailing exit levels, and post-exit cooldown bookkeeping.
Plain standard-library arithmetic only -- no clock, no network,
no randomness -- so the same bars always give the same numbers.
"""

# Trend spans in bars, matching the values main.py trades with.
FAST_SPAN, SLOW_SPAN, MOMENTUM_BARS = 8, 24, 16
STOP_FRACTION, TRAIL_FRACTION, TAKE_FRACTION = 0.09, 0.05, 0.20
COOLDOWN_BARS = 4


def ema_weight(span):
    """Weight given to the newest bar in an EMA of the given span."""
    if span <= 0:
        raise ValueError("EMA span must be a positive number of bars")
    return 2.0 / (span + 1.0)


def ema_update(previous, price, span):
    """Fold one new price into an EMA, seeding from the first price."""
    if previous is None:
        return float(price)
    return previous + ema_weight(span) * (float(price) - previous)


def ema_track(prices, span):
    """EMA value after each price, in the same order as the input."""
    track, current = [], None
    for price in prices:
        current = ema_update(current, price, span)
        track.append(current)
    return track


def trailing_momentum(prices, lookback=MOMENTUM_BARS):
    """Fractional gain over the lookback window; 0 while it fills."""
    if lookback <= 0 or len(prices) <= lookback or not prices[-lookback - 1]:
        return 0.0
    return prices[-1] / prices[-lookback - 1] - 1.0


def trend_allows_entry(fast_ema, slow_ema, momentum):
    """A refill needs fast EMA above slow EMA and rising prices."""
    return fast_ema is not None and slow_ema is not None \
        and fast_ema > slow_ema and momentum > 0.0


def trend_strength(fast_ema, slow_ema, momentum):
    """Ranking score: momentum plus twice the fast/slow EMA spread."""
    return momentum if not slow_ema else momentum + 2.0 * (fast_ema / slow_ema - 1.0)


def equal_slice_notional(equity, slots, exposure=0.97):
    """Quote amount for one equal-weight slot of the basket."""
    return 0.0 if slots <= 0 else max(0.0, float(equity)) * exposure / slots


def stop_price(entry_price, stop_fraction=STOP_FRACTION):
    """Hard stop level sitting stop_fraction below the entry price."""
    return entry_price * (1.0 - stop_fraction)


def take_profit_price(entry_price, take_fraction=TAKE_FRACTION):
    """Take-profit level sitting take_fraction above the entry price."""
    return entry_price * (1.0 + take_fraction)


def trailing_stop_price(peak_price, trail_fraction=TRAIL_FRACTION):
    """Trailing stop anchored to the highest price seen since entry."""
    return peak_price * (1.0 - trail_fraction)


def exit_signal(price, entry_price, peak_price, stop=STOP_FRACTION,
                trail=TRAIL_FRACTION, take=TAKE_FRACTION):
    """Name the exit rule firing at this price, or None to hold."""
    if price <= stop_price(entry_price, stop):
        return "stop"
    if price >= take_profit_price(entry_price, take):
        return "take"
    if peak_price > entry_price and price <= trailing_stop_price(peak_price, trail):
        return "trail"
    return None


def cooldown_finished(current_bar, cool_until_bar):
    """True once a symbol's post-exit cooldown has fully elapsed."""
    return current_bar >= cool_until_bar


def rank_refill_candidates(symbols, fast, slow, momentum):
    """Symbols passing the trend gate, strongest momentum first."""
    passing = [s for s in symbols
               if trend_allows_entry(fast.get(s), slow.get(s), momentum.get(s, 0.0))]
    return sorted(passing, key=lambda s: (-momentum.get(s, 0.0), s))


def drawdown(equity, peak_equity):
    """Fraction by which equity sits below its running peak."""
    return 0.0 if peak_equity <= 0 else max(0.0, 1.0 - equity / peak_equity)
