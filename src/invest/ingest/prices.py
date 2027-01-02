"""Turn a source's daily bars into the prices table, and refuse bars that look wrong."""

from datetime import date, datetime
from itertools import pairwise

from invest.core import DataError, last_final_day
from invest.ingest.vndirect import VndirectClient
from invest.store import Row

HISTORY_FROM = date(2017, 1, 1)  # VNDIRECT's first bars
# Each exchange limits a day's move: HOSE 7%, HNX 10%, UPCOM 15%. A move well beyond the
# widest limit is a split the source did not adjust for.
MAX_DAILY_MOVE = 0.20
VND = 1000  # VNDIRECT quotes in thousands


def fetch(client: VndirectClient, symbol: str, now: datetime) -> list[Row]:
    """The full history, every time: one dividend changes all earlier adjusted prices."""
    final = last_final_day(now)
    rows = []
    for bar in client.prices(symbol, HISTORY_FROM):
        day = date.fromisoformat(bar["date"])
        if day > final:
            continue  # still trading
        try:
            rows.append(
                {
                    "symbol": symbol,
                    "kind": "stock",
                    "currency": "VND",
                    "date": day,
                    "close": bar["close"] * VND,
                    "adj_open": bar["adOpen"] * VND,
                    "adj_high": bar["adHigh"] * VND,
                    "adj_low": bar["adLow"] * VND,
                    "adj_close": bar["adClose"] * VND,
                    "volume": bar["nmVolume"],
                    "source": "vndirect",
                    "fetched_at": now,
                }
            )
        except (KeyError, TypeError) as error:
            raise DataError(f"incomplete bar on {day}") from error
    return rows


def check(rows: list[Row], stored: list[Row]) -> None:
    """Raise DataError when `rows` must not replace `stored`."""
    if not rows:
        raise DataError("no prices")
    for before, after in pairwise(rows):
        if before["date"] >= after["date"]:
            raise DataError(f"two bars on {after['date']}")
    for row in rows:
        if not (row["close"] > 0 and row["adj_close"] > 0):
            raise DataError(f"price is not positive on {row['date']}")
    for before, after in pairwise(rows):
        if abs(after["adj_close"] / before["adj_close"] - 1) > MAX_DAILY_MOVE:
            raise DataError(f"impossible price move on {after['date']}")

    days = {row["date"] for row in rows}
    lost = [row["date"] for row in stored if row["date"] not in days]
    if lost:
        raise DataError(f"{len(lost)} known days are missing, first {min(lost)}")
