import json
from datetime import UTC, date, datetime

import pytest

from invest import signals
from invest.core import SignalRule

RULE = SignalRule(version=1, price_buffer=0.03)


def state(value="neutral", margin=0.1, trend="positive", previous=None):
    """For a stock worth 100, or 150 in the high scenario."""

    def row(lens, verdict, **evidence):
        return {
            "symbol": "AAA",
            "date": date(2026, 1, 9),
            "lens": lens,
            "verdict": verdict,
            "reason": "",
            "evidence": json.dumps(evidence),
            "rule_version": 1,
        }

    price = 100 if margin is None else 100 * (1 - margin)
    figures = {"price": price, "margin": margin, "value_high": 90 if margin is None else 150}
    views = row("value", value, **figures), row("technical", trend)
    return signals.view(*views, previous, 0.30, RULE, datetime.now(UTC))["verdict"]


@pytest.mark.parametrize(
    ("margin", "trend", "expected"),
    [
        (0.30, "positive", "act"),
        (0.30, "negative", "wait"),
        (0.29, "positive", "watch"),
        (0.29, "negative", "skip"),
        (-0.49, "positive", "watch"),  # above the base value, within the high one
        (-0.49, "negative", "skip"),
        (-0.51, "positive", "expensive"),
        (-0.51, "negative", "expensive"),
        (None, "positive", "expensive"),  # the business is worth nothing to its owners
        (0.30, "no_data", "no_data"),
    ],
)
def test_state_of_a_good_stock(margin, trend, expected):
    assert state(margin=margin, trend=trend) == expected


def test_price_and_trend_cannot_save_a_bad_stock():
    assert state("negative", margin=0.9) == "failed"
    assert state("no_data", margin=None) == "no_data"


@pytest.mark.parametrize(
    ("previous", "margin", "expected"),
    [
        ("act", 0.28, "act"),
        ("wait", 0.28, "act"),  # only the trend changed
        ("act", 0.26, "watch"),
        ("watch", 0.28, "watch"),
        ("expensive", -0.47, "expensive"),
        ("expensive", -0.45, "watch"),
        ("watch", -0.47, "watch"),
        ("failed", 0.28, "watch"),
    ],
)
def test_a_price_near_a_limit_keeps_the_last_state(previous, margin, expected):
    assert state(margin=margin, previous=previous) == expected
