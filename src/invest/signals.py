"""One state for each stock, from its value.

The trend does not count: on past prices, following it earned less than holding the same
stocks. Messages still show it, because it says whether a cheap stock is still falling.
"""

import json
from datetime import datetime
from typing import Literal

from invest.core import SignalRule
from invest.store import Row

LENS = "signal"

# Most worth reading first.
State = Literal["act", "watch", "expensive", "failed", "no_data"]


def view(
    value: Row, previous: str | None, margin_of_safety: float, rule: SignalRule, now: datetime
) -> Row:
    """`previous` is the state the reader was last told, if any."""
    figures = json.loads(value["evidence"])
    state, reason = _state(value, figures, previous, margin_of_safety, rule)
    evidence = {
        "margin": figures.get("margin"),
        "previous": previous,
        "value_verdict": value["verdict"],
        "value_rule_version": value["rule_version"],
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
    value: Row, figures: dict, previous: str | None, margin_of_safety: float, rule: SignalRule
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
    margin = figures["margin"]  # none when the base value is not positive
    enough = margin_of_safety - (rule.price_buffer if previous == "act" else 0)
    if margin is not None and margin >= enough:
        return "act", "good and cheap"
    return "watch", "good but not cheap enough"
