"""Does the source have what the analysis needs? Reports counts and dates only."""

import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import pairwise
from pathlib import Path

from invest.ingest.vndirect import Row, VndirectClient, VndirectError

SYMBOLS = {"VCB": True, "FPT": False, "HPG": False}  # symbol -> is a bank
YEARS_NEEDED = 5
BARS_NEEDED = YEARS_NEEDED * 240
MAX_GAP_DAYS = 15  # the Tet holiday closes the market for up to about ten days
MAX_PRICE_AGE_DAYS = 15
MAX_ADJUSTMENT_ERROR = 0.03
MAX_REPORT_AGE_DAYS = {"ANNUAL": 480, "QUARTER": 150}  # period end to the next report

# Banks use 101, 102 and 103 for the same three statements.
STATEMENTS = {1: "balance sheet", 2: "income statement", 3: "cash flow"}
BANK_RATIOS = {
    "bad debt": "BAD_LOANS_RATIO_AQ",
    "bad debt coverage": "PROVISION_BAD_LOANS_AQ",
    "net interest margin": "NET_INTEREST_MARGIN_TR_AVG5Q",
}


@dataclass(frozen=True)
class Check:
    symbol: str
    name: str
    ok: bool
    detail: str


def run(client: VndirectClient, today: date, save_to: Path | None = None) -> list[Check]:
    checks: list[Check] = []
    since = date(today.year - YEARS_NEEDED - 1, 1, 1)

    def fetch(symbol: str, name: str, call) -> list[Row] | None:
        try:
            rows = call()
        except VndirectError as error:
            checks.append(Check(symbol, name, False, str(error)))
            return None
        if save_to:
            save_to.mkdir(parents=True, exist_ok=True)
            target = save_to / f"{symbol}-{name.replace(' ', '-')}.json"
            target.write_text(json.dumps(rows, ensure_ascii=False, indent=1))
        return rows

    for symbol, is_bank in SYMBOLS.items():
        bars = fetch(symbol, "prices", lambda s=symbol: client.prices(s, since))
        if bars is not None:
            checks += [check_prices(symbol, bars, today), check_adjustment(symbol, bars)]
        for period in ("ANNUAL", "QUARTER"):
            name = f"statements {period.lower()}"
            rows = fetch(symbol, name, lambda s=symbol, p=period: client.statements(s, p, since))
            if rows is not None:
                checks += check_statements(symbol, rows, period, today)
        for label, code in BANK_RATIOS.items() if is_bank else ():
            rows = fetch(symbol, label, lambda s=symbol, c=code: client.ratio(s, c, since))
            if rows is not None:
                dates = {row["reportDate"] for row in rows if row.get("value") is not None}
                checks.append(_periods(symbol, label, dates, "QUARTER", today))
    return checks


def check_prices(symbol: str, bars: list[Row], today: date) -> Check:
    days = [date.fromisoformat(bar["date"]) for bar in bars if bar.get("adClose")]
    if not days:
        return Check(symbol, "prices", False, "no bars")
    gap = max(((b - a).days for a, b in pairwise(days)), default=0)
    duplicates = len(days) - len(set(days))
    ok = (
        len(days) >= BARS_NEEDED
        and duplicates == 0
        and gap <= MAX_GAP_DAYS
        and (today - days[-1]).days <= MAX_PRICE_AGE_DAYS
    )
    detail = (
        f"{len(days)} bars, {duplicates} duplicates, {days[0]} to {days[-1]}, "
        f"longest gap {gap} days"
    )
    return Check(symbol, "prices", ok, detail)


def check_adjustment(symbol: str, bars: list[Row]) -> Check:
    """Adjusted prices must move by the same factor as the exchange's reference price.

    On an ex-date the exchange sets the reference below the previous close. The adjusted
    series has to absorb exactly that drop, or moving averages would see a false crash.

    A small difference is reported but passes: VNDIRECT recorded a wrong reference price on
    2021-06-04 and 2022-08-24, by up to 1.7%, while its adjusted price was right.
    """
    events = small = wrong = 0
    for before, after in pairwise(bars):
        values = [before.get("close"), before.get("adClose"), after.get("close")]
        values += [after.get("adClose"), after.get("basicPrice")]
        if not all(values):
            continue
        close, ad_close, next_close, next_ad_close, reference = values
        expected = reference / close
        actual = (ad_close / close) / (next_ad_close / next_close)
        if abs(expected - 1) > 0.005 or abs(actual - 1) > 0.005:
            events += 1
            difference = abs(actual - expected)
            wrong += difference > MAX_ADJUSTMENT_ERROR
            small += 0.005 < difference <= MAX_ADJUSTMENT_ERROR
    detail = f"{events} corporate actions, {wrong} adjusted wrongly, {small} small differences"
    return Check(symbol, "adjusted prices", bool(bars) and wrong == 0, detail)


def check_statements(symbol: str, rows: list[Row], period: str, today: date) -> list[Check]:
    dates: dict[int, set[str]] = defaultdict(set)
    for row in rows:
        if row.get("numericValue") is not None:
            dates[int(row["modelType"]) % 100].add(row["fiscalDate"])
    return [
        _periods(symbol, f"{label} {period.lower()}", dates[kind], period, today)
        for kind, label in STATEMENTS.items()
    ]


def _periods(symbol: str, name: str, dates: set[str], period: str, today: date) -> Check:
    needed = YEARS_NEEDED * (4 if period == "QUARTER" else 1)
    if not dates:
        return Check(symbol, name, False, "no periods")
    latest = date.fromisoformat(max(dates))
    fresh = today - latest <= timedelta(days=MAX_REPORT_AGE_DAYS[period])
    detail = f"{len(dates)} of {needed} periods, {min(dates)} to {latest}"
    return Check(symbol, name, len(dates) >= needed and fresh, detail)
