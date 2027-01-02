"""What every module shares: assets, rules, the market clock and the table layouts."""

import tomllib
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from importlib.resources import files
from typing import Literal
from zoneinfo import ZoneInfo

import pyarrow as pa

MARKET_TZ = ZoneInfo("Asia/Ho_Chi_Minh")
DAY_FINAL_AT = time(15, 30)  # trading ends at 15:00; leave time for the last figures

Verdict = Literal["positive", "neutral", "negative", "no_data"]

PRICES = pa.schema(
    [
        ("symbol", pa.string()),
        ("kind", pa.string()),
        ("currency", pa.string()),
        ("date", pa.date32()),
        ("close", pa.float64()),  # as traded
        ("adj_open", pa.float64()),  # adjusted for dividends, splits and rights
        ("adj_high", pa.float64()),
        ("adj_low", pa.float64()),
        ("adj_close", pa.float64()),
        ("volume", pa.float64()),
        ("source", pa.string()),
        ("fetched_at", pa.timestamp("us", tz="UTC")),
    ]
)

# One opinion about one asset. Every kind of analysis (a "lens") writes this same table.
VIEWS = pa.schema(
    [
        ("symbol", pa.string()),
        ("date", pa.date32()),  # the last day of data the view is based on
        ("lens", pa.string()),
        ("verdict", pa.string()),
        ("reason", pa.string()),
        ("evidence", pa.string()),  # JSON: the figures behind the verdict
        ("rule_version", pa.int64()),
        ("created_at", pa.timestamp("us", tz="UTC")),
    ]
)


class DataError(Exception):
    """Data that must not be used."""


@dataclass(frozen=True)
class Asset:
    symbol: str
    kind: str
    currency: str


@dataclass(frozen=True)
class TechnicalRule:
    version: int
    average_days: int
    buffer: float
    confirm_days: int


@dataclass(frozen=True)
class Config:
    assets: tuple[Asset, ...]
    technical: TechnicalRule


def load_config() -> Config:
    raw = tomllib.loads(files("invest").joinpath("config.toml").read_text())
    return Config(
        assets=tuple(Asset(**asset) for asset in raw["assets"]),
        technical=TechnicalRule(**raw["technical"]),
    )


def last_final_day(now: datetime) -> date:
    """The latest day whose prices can no longer change. It may not be a trading day."""
    local = now.astimezone(MARKET_TZ)
    return local.date() if local.time() >= DAY_FINAL_AT else local.date() - timedelta(days=1)


def weekdays_after(start: date, end: date) -> int:
    """Weekdays after `start`, up to and including `end`. Holidays are not known here."""
    days = (start + timedelta(days=i) for i in range(1, (end - start).days + 1))
    return sum(day.weekday() < 5 for day in days)
