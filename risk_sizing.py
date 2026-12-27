"""Hand-written risk helpers for the hourly Solana paper bot.

Pure standard library, no I/O: small deterministic calculations the
strategy can consult without changing its core trading logic.
"""
import math

__all__ = ["clamp", "position_notional", "equal_weight_slice", "stop_price",
           "trailing_stop_price", "take_profit_price", "cooldown_ready",
           "cooldown_remaining", "estimate_slippage_bps", "slippage_cost",
           "capped_exposure", "drawdown_fraction"]


def clamp(value, low, high):
    lo, hi = (low, high) if low <= high else (high, low)
    return max(lo, min(hi, value))


def position_notional(equity, risk_fraction, stop_fraction, max_fraction=0.25):
    """Notional so a stop-out loses about ``risk_fraction`` of equity."""
    if equity <= 0 or not math.isfinite(equity):
        return 0.0
    cap = equity * clamp(max_fraction, 0.0, 1.0)
    if stop_fraction <= 0 or risk_fraction <= 0:
        return cap
    return clamp(equity * risk_fraction / stop_fraction, 0.0, cap)


def equal_weight_slice(equity, slots, exposure=0.97):
    """One basket slice when ``slots`` positions share the exposure."""
    if equity <= 0 or slots <= 0:
        return 0.0
    return equity * clamp(exposure, 0.0, 1.0) / slots


def stop_price(entry, stop_fraction):
    return entry * (1.0 - clamp(stop_fraction, 0.0, 0.95)) if entry > 0 else 0.0


def trailing_stop_price(peak, trail_fraction):
    return peak * (1.0 - clamp(trail_fraction, 0.0, 0.95)) if peak > 0 else 0.0


def take_profit_price(entry, target_fraction):
    return entry * (1.0 + max(0.0, target_fraction)) if entry > 0 else 0.0


def cooldown_ready(current_bar, cool_until):
    return current_bar >= cool_until


def cooldown_remaining(current_bar, cool_until):
    return max(0, int(cool_until) - int(current_bar))


def estimate_slippage_bps(notional, liquidity, base_bps=5.0, impact=40.0):
    """Base cost plus size-versus-liquidity impact, in basis points."""
    if notional <= 0:
        return 0.0
    if liquidity <= 0:
        return base_bps + impact
    return base_bps + impact * math.sqrt(clamp(notional / liquidity, 0.0, 1.0))


def slippage_cost(notional, bps):
    return max(0.0, notional) * max(0.0, bps) / 10000.0


def capped_exposure(requested, equity, exposure_cap=0.97):
    if equity <= 0:
        return 0.0
    return clamp(requested, 0.0, equity * clamp(exposure_cap, 0.0, 1.0))


def drawdown_fraction(equity, peak_equity):
    if peak_equity <= 0 or equity >= peak_equity:
        return 0.0
    return clamp(1.0 - equity / peak_equity, 0.0, 1.0)
