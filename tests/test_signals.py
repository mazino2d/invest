import json
from datetime import UTC, date, datetime

import pytest

from invest import signals
from invest.core import SignalRule

RULE = SignalRule(version=1, price_buffer=0.03)


def state(value="neutral", margin=0.1, previous=None):
    """For a stock worth 100, or 150 in the high scenario."""

    price = 100 if margin is None else 100 * (1 - margin)
    figures = {"price": price, "margin": margin, "value_high": 90 if margin is None else 150}
    view = {
        "symbol": "AAA",
        "date": date(2026, 1, 9),
        "verdict": value,
        "reason": "",
        "evidence": json.dumps(figures),
        "rule_version": 1,
    }
    return signals.view(view, previous, 0.30, RULE, datetime.now(UTC))["verdict"]


@pytest.mark.parametrize(
    ("margin", "expected"),
    [
        (0.30, "act"),
        (0.29, "watch"),
        (-0.49, "watch"),  # above the base value, within the high one
        (-0.51, "expensive"),
        (None, "expensive"),  # the business is worth nothing to its owners
    ],
)
def test_state_of_a_good_stock(margin, expected):
    assert state(margin=margin) == expected


def test_price_cannot_save_a_bad_stock():
    assert state("negative", margin=0.9) == "failed"
    assert state("no_data", margin=None) == "no_data"


@pytest.mark.parametrize(
    ("previous", "margin", "expected"),
    [
        ("act", 0.28, "act"),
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
