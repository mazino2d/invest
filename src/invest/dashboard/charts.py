"""Chart geometry. The templates draw it as SVG, so a page needs no chart library."""

import json
from datetime import date, timedelta
from math import floor, log10

from invest.dashboard.words import day, price
from invest.store import Row
from invest.technical import moving_average

# Units of the drawing, about the pixels of a phone.
WIDTH, HEIGHT = 360, 200
LEFT, RIGHT, TOP, BOTTOM = 54, 8, 10, 22

SPANS = (("1 năm", 365, 1), ("5 năm", 5 * 365, 5))  # title, days, sessions per point


def prices(rows: list[Row], average_days: int) -> list[dict]:
    """The adjusted price and its average: one chart for each span."""
    if len(rows) < 2:
        return []
    closes = [row["adj_close"] for row in rows]
    averages = moving_average(closes, average_days)
    averages = [None] * (len(closes) - len(averages)) + averages
    points = [(row["date"], c, a) for row, c, a in zip(rows, closes, averages, strict=True)]
    result = []
    for title, days, step in SPANS:
        start = rows[-1]["date"] - timedelta(days=days)
        shown = [point for point in points if point[0] >= start]
        if len(shown) < 2:
            continue
        # Counted from the end, so that the last session is always there.
        result.append(_chart(title, shown[::-1][::step][::-1], shown, average_days))
    return result


def _chart(title: str, points: list[tuple], sessions: list[tuple], average_days: int) -> dict:
    seen = [figure for _, *figures in points for figure in figures if figure is not None]
    ticks = _ticks(min(seen), max(seen))
    first, last = points[0][0], points[-1][0]

    def x(when: date) -> float:
        share = (when - first).days / max((last - first).days, 1)
        return round(LEFT + share * (WIDTH - LEFT - RIGHT), 1)

    def y(amount: float) -> float:
        share = (amount - ticks[0]) / (ticks[-1] - ticks[0])
        return round(HEIGHT - BOTTOM - share * (HEIGHT - TOP - BOTTOM), 1)

    def line(index: int) -> str:
        known = [(point[0], point[index]) for point in points if point[index] is not None]
        return " ".join(f"{x(when)},{y(amount)}" for when, amount in known)

    readout = [
        [x(when), y(close), day(when), price(close), price(average)]
        for when, close, average in points
    ]
    closes = [close for _, close, _ in sessions]
    return {
        "title": title,
        "price": line(1),
        "area": f"{line(1)} {x(last)},{HEIGHT - BOTTOM} {LEFT},{HEIGHT - BOTTOM}",
        "average": line(2),
        "average_days": average_days,
        "last": readout[-1][2:],
        "end": (x(last), y(points[-1][1])),
        "rows": [(y(tick), price(tick)) for tick in ticks],
        "columns": _columns(first, last, x),
        "low": min(closes),
        "high": max(closes),
        "readout": json.dumps(readout, ensure_ascii=False),
    }


def _columns(first: date, last: date, x) -> list[tuple[float, str]]:
    """Month labels every quarter for a short span, years for a long one."""
    long = (last - first).days > 2 * 365
    starts = [
        date(year, month, 1)
        for year in range(first.year, last.year + 1)
        for month in ((1,) if long else (1, 4, 7, 10))
    ]
    labels = [(x(s), f"{s.year}" if long else f"{s:%m/%y}") for s in starts if first <= s <= last]
    # A label is centred on its place: leave out those that would be cut off.
    return [(place, text) for place, text in labels if LEFT <= place <= WIDTH - 18]


def _ticks(low: float, high: float) -> list[float]:
    """Round numbers around the data, in about four steps."""
    rough = max(high - low, high * 0.01) / 4
    size = 10 ** floor(log10(rough))
    step = next(size * times for times in (1, 2, 2.5, 5, 10) if size * times >= rough)
    first = floor(low / step)
    ticks = [first * step]
    while len(ticks) < 2 or ticks[-1] < high:
        ticks.append(ticks[-1] + step)
    return ticks


def value_scale(figures: dict, buy_below: float, ends: tuple[float, float]) -> dict:
    """Where the price stands in the range of values. `ends` are shares of the base value."""
    start, end = (share * figures["value_base"] for share in ends)

    def x(amount: float) -> float:
        return round(6 + (amount - start) / (end - start) * (WIDTH - 12), 1)

    places = {name: x(figures[f"value_{name}"]) for name in ("low", "base", "high")}
    return places | {"buy_below": x(buy_below), "price": x(figures["price"])}


def scale_ends(stocks: list[tuple[dict, float]]) -> tuple[float, float]:
    """One scale for several stocks, as shares of their base values, so they compare."""
    shares = [
        amount / figures["value_base"]
        for figures, buy_below in stocks
        for amount in (
            *(figures[f"value_{n}"] for n in ("low", "high")),
            figures["price"],
            buy_below,
        )
    ]
    return min(shares) * 0.95, max(shares) * 1.03


def spark(values: list[float | None], width: int = 100, height: int = 32) -> dict | None:
    """A small line without axes, oldest first. The figures stand in a table nearby."""
    known = [(index, value) for index, value in enumerate(values) if value is not None]
    if len(known) < 2:
        return None
    low, high = (pick(value for _, value in known) for pick in (min, max))
    places = [
        (
            round(4 + index / (len(values) - 1) * (width - 8), 1),
            round(height - 4 - (value - low) / ((high - low) or 1) * (height - 8), 1),
        )
        for index, value in known
    ]
    return {"line": " ".join(f"{x},{y}" for x, y in places), "end": places[-1]}
