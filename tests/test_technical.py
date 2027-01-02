import json
from datetime import UTC, date, datetime, timedelta

import pytest

from invest import technical
from invest.core import TechnicalRule

RULE = TechnicalRule(version=7, average_days=3, buffer=0.02, confirm_days=3)


def trend(*closes):
    return technical.trend(list(closes), [100.0] * len(closes), RULE)


def test_moving_average_starts_on_the_first_full_window():
    assert technical.moving_average([1, 2, 3, 4], 3) == [2, 3]
    assert technical.moving_average([1, 2], 3) == []


@pytest.mark.parametrize(
    ("closes", "uptrend"),
    [
        ((101,), True),
        ((99,), False),
        ((101, 99, 99), True),  # inside the buffer, not for long enough
        ((101, 99, 99, 99), False),  # confirmed by time
        ((101, 99, 99, 101, 99, 99), True),  # the count starts again
        ((101, 97.9), False),  # beyond the buffer
        ((99, 102.1), True),
        ((99, 101, 101, 101), True),
        ((101, 97, 101), False),  # needs confirmation to come back too
    ],
)
def test_trend_changes_only_when_confirmed(closes, uptrend):
    assert trend(*closes) is uptrend


def test_view_explains_itself():
    start = date(2026, 1, 1)
    prices = [
        {"date": start + timedelta(days=i), "adj_close": close}
        for i, close in enumerate([100.0, 100.0, 100.0, 130.0])
    ]
    now = datetime(2026, 1, 5, tzinfo=UTC)
    view = technical.view("AAA", prices, RULE, now)
    assert (view["verdict"], view["date"], view["rule_version"]) == (
        "positive",
        date(2026, 1, 4),
        7,
    )
    assert json.loads(view["evidence"])["average"] == 110
    assert technical.view("AAA", prices[:2], RULE, now)["verdict"] == "no_data"
