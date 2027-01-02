"""What every module shares: rules, the market clock and the table layouts."""

import tomllib
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from importlib.resources import files
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

import pyarrow as pa

MARKET_TZ = ZoneInfo("Asia/Ho_Chi_Minh")
DAY_FINAL_AT = time(15, 30)  # trading ends at 15:00; leave time for the last figures

# What a lens says. The signal lens writes its own states instead: see signals.py.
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

# One figure of a financial report. A figure that changes gets a new row, so that it stays
# known what the reports said at any time.
STATEMENTS = pa.schema(
    [
        ("symbol", pa.string()),
        ("form", pa.string()),  # bank, company or other: each reports different lines
        ("period", pa.string()),  # annual or quarter
        ("period_end", pa.date32()),
        ("statement", pa.string()),  # balance, income or cash_flow
        ("item", pa.int64()),  # the source's code of the line
        ("value", pa.float64()),  # VND
        ("entered_on", pa.date32()),  # when the source entered it: near publication
        ("seen_at", pa.timestamp("us", tz="UTC")),  # when this project first saw it
        ("source", pa.string()),
    ]
)

# Ratios worked out by the source, kept where the reports alone do not give them.
RATIOS = pa.schema(
    [
        ("symbol", pa.string()),
        ("ratio", pa.string()),
        ("date", pa.date32()),
        ("value", pa.float64()),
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
class TechnicalRule:
    version: int
    average_days: int
    buffer: float
    confirm_days: int


@dataclass(frozen=True)
class Filters:
    roe: float
    roe_years: int
    bad_debt: float
    bad_debt_coverage: float
    margin_kept: float
    accrued_interest_excess: float
    net_debt_to_ebitda: float
    interest_cover: float
    cash_conversion: float


@dataclass(frozen=True)
class Scenario:
    cost_of_equity: float
    cost_of_capital: float
    growth_cap: float
    terminal_growth: float
    terminal_roe_spread: float


@dataclass(frozen=True)
class ValueRule:
    version: int
    margin_of_safety: float
    tax_rate: float
    forecast_years: int
    bank_retention: float
    filters: Filters
    low: Scenario
    base: Scenario
    high: Scenario


@dataclass(frozen=True)
class SignalRule:
    version: int
    price_buffer: float


@dataclass(frozen=True)
class Config:
    index: str
    index_size: int
    technical: TechnicalRule
    value: ValueRule
    signal: SignalRule


def load_config() -> Config:
    raw = tomllib.loads(files("invest").joinpath("config.toml").read_text())
    value = raw["value"]
    filters = Filters(**value.pop("filters"))
    scenarios = {name: Scenario(**rates) for name, rates in value.pop("scenarios").items()}
    return Config(
        index=raw["index"],
        index_size=raw["index_size"],
        technical=TechnicalRule(**raw["technical"]),
        value=ValueRule(filters=filters, **scenarios, **value),
        signal=SignalRule(**raw["signal"]),
    )


def last_final_day(now: datetime) -> date:
    """The latest day whose prices can no longer change. It may not be a trading day."""
    local = now.astimezone(MARKET_TZ)
    return local.date() if local.time() >= DAY_FINAL_AT else local.date() - timedelta(days=1)


def weekdays_after(start: date, end: date) -> int:
    """Weekdays after `start`, up to and including `end`. Holidays are not known here."""
    days = (start + timedelta(days=i) for i in range(1, (end - start).days + 1))
    return sum(day.weekday() < 5 for day in days)


def read_env_file(path: Path) -> dict[str, str]:
    """Settings of this machine, as NAME=value lines."""
    if not path.exists():
        return {}
    lines = [line for line in path.read_text().splitlines() if "=" in line]
    pairs = (line.strip().removeprefix("export ").partition("=") for line in lines)
    return {name.strip(): value.strip().strip("\"'") for name, _, value in pairs}
