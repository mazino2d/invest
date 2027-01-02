"""The technical lens: is the price in an uptrend or a downtrend?"""

import json
from datetime import datetime

from invest.core import TechnicalRule, Verdict
from invest.store import Row

LENS = "technical"


def view(symbol: str, prices: list[Row], rule: TechnicalRule, now: datetime) -> Row:
    """The trend on the last day of `prices`, which must be oldest first and not empty."""
    closes = [row["adj_close"] for row in prices]
    verdict: Verdict = "no_data"
    reason = f"needs {rule.average_days} days of prices, has {len(closes)}"
    evidence = {"days": len(closes)}

    averages = moving_average(closes, rule.average_days)
    if averages:
        recent = closes[-len(averages) :]
        uptrend = trend(recent, averages, rule)
        distance = recent[-1] / averages[-1] - 1
        verdict = "positive" if uptrend else "negative"
        reason = f"{'up' if uptrend else 'down'}trend, {distance:+.1%} from the average"
        evidence = {
            "adj_close": round(recent[-1], 2),
            "average": round(averages[-1], 2),
            "average_days": rule.average_days,
            "distance": round(distance, 4),
        }
    return {
        "symbol": symbol,
        "date": prices[-1]["date"],
        "lens": LENS,
        "verdict": verdict,
        "reason": reason,
        "evidence": json.dumps(evidence),
        "rule_version": rule.version,
        "created_at": now,
    }


def moving_average(values: list[float], days: int) -> list[float]:
    """One average per day, from the first day that has `days` values."""
    return [sum(values[end - days : end]) / days for end in range(days, len(values) + 1)]


def trend(closes: list[float], averages: list[float], rule: TechnicalRule) -> bool:
    """True for an uptrend on the last day.

    The trend starts on whichever side of the average the first day closed. It then changes
    only on a close beyond the buffer, or after enough closes in a row on the other side,
    so that a price hovering around the average does not flip it back and forth.
    """
    uptrend = closes[0] >= averages[0]
    days_against = 0
    for close, average in zip(closes, averages, strict=True):
        distance = close / average - 1
        against = distance < 0 if uptrend else distance > 0
        days_against = days_against + 1 if against else 0
        if against and (abs(distance) > rule.buffer or days_against >= rule.confirm_days):
            uptrend = not uptrend
            days_against = 0
    return uptrend
