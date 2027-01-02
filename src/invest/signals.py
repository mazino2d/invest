"""One state for each stock, from its value and its trend.

Value decides first: a stock that fails a quality filter is out, whatever its price and trend.
"""

import json
from datetime import datetime
from typing import Literal

from invest.core import SignalRule
from invest.store import Row

LENS = "signal"

# Most worth reading first.
State = Literal["act", "wait", "watch", "expensive", "skip", "failed", "no_data"]
CHEAP: tuple[State, ...] = ("act", "wait")


def view(
    value: Row,
    technical: Row,
    previous: str | None,
    margin_of_safety: float,
    rule: SignalRule,
    now: datetime,
) -> Row:
    """`previous` is the state the reader was last told, if any."""
    figures = json.loads(value["evidence"])
    margin = figures.get("margin")
    state, reason = _state(value, technical, figures, previous, margin_of_safety, rule)
    evidence = {
        "margin": margin,
        "previous": previous,
        "verdicts": {row["lens"]: row["verdict"] for row in (value, technical)},
        "rule_versions": {row["lens"]: row["rule_version"] for row in (value, technical)},
    }
    return {
        "symbol": value["symbol"],
        "date": value["date"],
        "lens": LENS,
        "verdict": state,
        "reason": reason,
        "evidence": json.dumps(evidence),
        "rule_version": rule.version,
        "created_at": now,
    }


def _state(
    value: Row,
    technical: Row,
    figures: dict,
    previous: str | None,
    margin_of_safety: float,
    rule: SignalRule,
) -> tuple[State, str]:
    if value["verdict"] == "no_data":
        return "no_data", value["reason"]
    if value["verdict"] == "negative":
        return "failed", value["reason"]
    # A state is left only once the price is clearly past the limit that started it, so
    # that a price moving around a limit does not send a message every day.
    # Expensive means above even the high scenario: the base value alone is too rough for that.
    limit = figures["value_high"] * (1 - (rule.price_buffer if previous == "expensive" else 0))
    if figures["price"] > limit:
        return "expensive", "the price is above the high value"
    if technical["verdict"] == "no_data":
        return "no_data", technical["reason"]
    uptrend = technical["verdict"] == "positive"
    trend = "in an uptrend" if uptrend else "in a downtrend"
    margin = figures["margin"]  # none when the base value is not positive
    if margin is not None and margin >= margin_of_safety - (
        rule.price_buffer if previous in CHEAP else 0
    ):
        return "act" if uptrend else "wait", f"good and cheap, {trend}"
    return "watch" if uptrend else "skip", f"good but not cheap enough, {trend}"
