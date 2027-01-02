"""The value lens: is this a good business, and is it cheap?

A stock must pass every quality filter before its price matters; some only warn. Banks are valued by
residual income (what they earn above their cost of equity) because debt is their raw
material. Companies are valued by discounted cash flow. Everything here is an estimate:
the three scenarios show how far apart reasonable assumptions land.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime
from itertools import pairwise
from statistics import mean, median

from invest.core import Scenario, ValueRule, Verdict
from invest.ingest.fundamentals import latest
from invest.store import Row

LENS = "value"
YEARS = 5
MAX_REPORT_AGE_DAYS = 200  # a quarter, its reporting deadline and some slack

# Line codes. Income
NET_PROFIT, EQUITY_HOLDERS_PROFIT = 23003, 23000
SALES, GROSS_PROFIT, SELLING, ADMIN, INTEREST = 21001, 23100, 22110, 22200, 22510
# Balance sheet
EQUITY, MINORITY = 14000, 14240
LOANS, ACCRUED_INTEREST = 412100, 412520
CASH, SHORT_INVESTMENTS, LONG_INVESTMENTS = 11100, 11200, 12500
SHORT_DEBT, LONG_DEBT = 13110, 13340
# Cash flow
DEPRECIATION, OPERATING_CASH = 22230, 32000


class MissingError(Exception):
    """A figure the valuation cannot do without is not there."""


@dataclass(frozen=True)
class Filter:
    name: str
    value: float | None  # None when the ratio has no meaning, such as cover without debt
    limit: float
    ok: bool
    warns_only: bool = False  # shown to the reader, but does not fail the stock


class Reports:
    """The latest version of a stock's reports."""

    def __init__(self, rows: list[Row]):
        self._figures = latest(rows)
        ends = {(period, end) for period, end, _, _ in self._figures}
        self.years = sorted(end for period, end in ends if period == "annual")
        self.quarters = sorted(end for period, end in ends if period == "quarter")

    def get(self, period: str, end: date, statement: str, item: int) -> float:
        value = self._figures.get((period, end, statement, item))
        if value is None:
            raise MissingError(f"{statement} line {item} of {end}")
        return value

    def optional(self, period: str, end: date, statement: str, item: int) -> float:
        """For lines that a company without them leaves out."""
        return self._figures.get((period, end, statement, item), 0.0)

    def last_year(self, item: int) -> float:
        """Income over the last four quarters."""
        ends = self.quarters[-4:]
        if len(ends) < 4 or (ends[-1] - ends[0]).days > 280:
            raise MissingError("four quarters in a row")
        return sum(self.get("quarter", end, "income", item) for end in ends)

    def owners_equity(self, period: str, end: date) -> float:
        """What belongs to the shareholders of the parent company."""
        minority = self.optional(period, end, "balance", MINORITY)
        return self.get(period, end, "balance", EQUITY) - minority


def view(
    symbol: str,
    prices: list[Row],
    statements: list[Row],
    ratios: list[Row],
    rule: ValueRule,
    now: datetime,
) -> Row:
    """The verdict at the last price. `prices` must be oldest first and not empty."""
    price, day = prices[-1]["close"], prices[-1]["date"]
    form = statements[0]["form"] if statements else "unknown"
    verdict: Verdict = "no_data"
    evidence: dict = {"price": price, "form": form}
    try:
        if form not in ("bank", "company"):
            raise MissingError(f"a valuation method for this kind of business ({form})")
        reports = Reports(statements)
        if len(reports.years) < YEARS + 1 or not reports.quarters:
            raise MissingError(f"{YEARS + 1} years of reports")
        if (day - reports.quarters[-1]).days > MAX_REPORT_AGE_DAYS:
            raise MissingError(f"reports after {reports.quarters[-1]}")
        shares = _last(ratios, "shares")
        assess = _bank if form == "bank" else _company
        filters, values = assess(reports, ratios, rule)
    except MissingError as missing:
        reason = f"missing {missing}"
    else:
        low, base, high = (max(value, 0) / shares for value in values)
        margin = 1 - price / base if base > 0 else None
        failed = [check.name for check in filters if not check.ok and not check.warns_only]
        warnings = [check.name for check in filters if not check.ok and check.warns_only]
        if failed:
            verdict, reason = "negative", "fails " + ", ".join(failed)
        elif margin is not None and margin >= rule.margin_of_safety:
            verdict, reason = "positive", f"good and {margin:.0%} below its value"
        else:
            verdict, reason = "neutral", "good, but not cheap enough"
        equity = reports.owners_equity("quarter", reports.quarters[-1])
        evidence |= {
            "value_low": round(low),
            "value_base": round(base),
            "value_high": round(high),
            "margin": None if margin is None else round(margin, 4),
            "price_to_book": round(price * shares / equity, 2),
            "price_to_book_median": _median(ratios, "price_to_book", day),
            "price_to_earnings_median": _median(ratios, "price_to_earnings", day),
            "report": str(reports.quarters[-1]),
            "filters": [vars(check) for check in filters],
            "failed": failed,
            "warnings": warnings,
        }
    return {
        "symbol": symbol,
        "date": day,
        "lens": LENS,
        "verdict": verdict,
        "reason": reason,
        "evidence": json.dumps(evidence),
        "rule_version": rule.version,
        "created_at": now,
    }


def yearly(statements: list[Row]) -> list[dict]:
    """Sales, profit and return on equity of the last years, newest first, for the reader.

    A figure that is not known is None. Banks report no sales.
    """
    if not statements or statements[0]["form"] not in ("bank", "company"):
        return []
    reports = Reports(statements)

    def known(figure: Callable[[], float]) -> float | None:
        try:
            return figure()
        except MissingError:
            return None

    return [
        {
            "year": end.year,
            "sales": known(lambda end=end: reports.get("annual", end, "income", SALES)),
            "profit": known(
                lambda end=end: reports.get("annual", end, "income", EQUITY_HOLDERS_PROFIT)
            ),
            "roe": known(lambda before=before, end=end: _roe(reports, before, end)),
        }
        for before, end in reversed(list(pairwise(reports.years))[-YEARS:])
    ]


def _bank(reports: Reports, ratios: list[Row], rule: ValueRule) -> tuple[list[Filter], list]:
    limits = rule.filters
    roes = _yearly_roe(reports)
    margins = [row["value"] for row in _series(ratios, "interest_margin")][-4 * YEARS :]
    if not margins:
        raise MissingError("interest_margin")
    filters = [
        _roe_filter(roes, rule),
        _at_most("bad_debt", _last(ratios, "bad_debt"), limits.bad_debt),
        _at_least(
            "bad_debt_coverage", _last(ratios, "bad_debt_coverage"), limits.bad_debt_coverage
        ),
        _at_least("interest_margin", margins[-1] / median(margins), limits.margin_kept),
        # A warning: it tends to move for all banks at once, so it cannot tell them apart.
        replace(
            _at_most(
                "accrued_interest",
                _growth(reports, ACCRUED_INTEREST) - _growth(reports, LOANS),
                limits.accrued_interest_excess,
            ),
            warns_only=True,
        ),
    ]
    book = reports.owners_equity("quarter", reports.quarters[-1])
    usual, recent = mean(roes), _recent_roe(reports)
    starts = (min(usual, recent), (usual + recent) / 2, max(usual, recent))
    values = [
        residual_income(book, roe, scenario, rule.bank_retention, rule.forecast_years)
        for roe, scenario in zip(starts, (rule.low, rule.base, rule.high), strict=True)
    ]
    return filters, values


def _company(reports: Reports, ratios: list[Row], rule: ValueRule) -> tuple[list[Filter], list]:
    limits = rule.filters
    years, last = reports.years[-YEARS:], reports.quarters[-1]
    debt = _debt(reports, "quarter", last)
    cash = sum(reports.optional("quarter", last, "balance", i) for i in (CASH, SHORT_INVESTMENTS))
    sales, operating = reports.last_year(SALES), _operating_profit(reports.last_year)
    depreciation = reports.get("annual", years[-1], "cash_flow", DEPRECIATION)
    interest = reports.last_year(INTEREST)
    ebitda = operating + depreciation
    returns = [_return_on_capital(reports, end, rule.tax_rate) for end in years]
    earned = sum(reports.get("annual", end, "income", NET_PROFIT) for end in years)
    received = sum(reports.get("annual", end, "cash_flow", OPERATING_CASH) for end in years)

    def ratio(top: float, bottom: float) -> float:
        return top / bottom if bottom > 0 else float("-inf")

    leverage = Filter(
        "net_debt",
        round((debt - cash) / ebitda, 4) if ebitda > 0 else None,
        limits.net_debt_to_ebitda,
        debt <= cash or (ebitda > 0 and (debt - cash) / ebitda <= limits.net_debt_to_ebitda),
    )
    cover = Filter(
        "interest_cover",
        round(operating / interest, 4) if interest > 0 else None,
        limits.interest_cover,
        interest <= 0 or operating / interest >= limits.interest_cover,
    )
    filters = [
        _roe_filter(_yearly_roe(reports), rule),
        _at_least("return_on_capital", mean(returns), rule.base.cost_of_capital),
        leverage,
        cover,
        _at_least("cash_conversion", ratio(received, earned), limits.cash_conversion),
    ]

    usual = mean(
        _operating_profit(lambda item, end=end: reports.get("annual", end, "income", item))
        / reports.get("annual", end, "income", SALES)
        for end in years
    )
    recent = operating / sales
    margins = (min(usual, recent), (usual + recent) / 2, max(usual, recent))
    first = reports.get("annual", reports.years[-YEARS - 1], "income", SALES)
    past_growth = (reports.get("annual", years[-1], "income", SALES) / first) ** (1 / YEARS) - 1
    other = (
        cash
        + reports.optional("quarter", last, "balance", LONG_INVESTMENTS)
        - debt
        - reports.optional("quarter", last, "balance", MINORITY)
    )
    values = [
        other
        + cash_flow_value(
            sales * margin * (1 - rule.tax_rate),
            min(max(past_growth, 0), scenario.growth_cap),
            mean(returns),
            scenario,
            rule.forecast_years,
        )
        for margin, scenario in zip(margins, (rule.low, rule.base, rule.high), strict=True)
    ]
    return filters, values


def residual_income(
    book: float, roe: float, scenario: Scenario, retention: float, years: int
) -> float:
    """Book value plus the present value of profit above the cost of equity.

    The return on equity moves in a straight line to its final level. After that, the
    excess profit grows at the terminal rate for ever.
    """
    cost = scenario.cost_of_equity
    final_roe = cost + scenario.terminal_roe_spread
    value, discount = book, 1.0
    for year in range(1, years + 1):
        current = roe + (final_roe - roe) * (year - 1) / years
        discount /= 1 + cost
        value += (current - cost) * book * discount
        book *= 1 + current * retention
    forever = scenario.terminal_roe_spread * book / (cost - scenario.terminal_growth)
    return value + forever * discount


def cash_flow_value(
    profit: float, growth: float, return_on_capital: float, scenario: Scenario, years: int
) -> float:
    """Present value of after-tax operating profit, less what growth needs reinvested.

    Growth moves in a straight line to the terminal rate. Reinvestment is growth divided
    by the return on capital, so growth is worth little to a business that earns little.
    After the forecast, new investment earns only its cost and adds no value.
    """
    if profit <= 0:
        return 0.0
    cost = scenario.cost_of_capital
    earned = max(return_on_capital, cost)
    value, discount = 0.0, 1.0
    for year in range(1, years + 1):
        current = growth + (scenario.terminal_growth - growth) * (year - 1) / years
        profit *= 1 + current
        discount /= 1 + cost
        value += profit * (1 - current / earned) * discount
    return value + profit * (1 + scenario.terminal_growth) / cost * discount


def _operating_profit(line: Callable[[int], float]) -> float:
    """Profit from the business itself, without interest, investments and one-offs."""
    return line(GROSS_PROFIT) - abs(line(SELLING)) - abs(line(ADMIN))


def _debt(reports: Reports, period: str, end: date) -> float:
    return sum(reports.optional(period, end, "balance", item) for item in (SHORT_DEBT, LONG_DEBT))


def _return_on_capital(reports: Reports, end: date, tax_rate: float) -> float:
    """After-tax operating profit on equity and debt, averaged over the year."""
    before = reports.years[reports.years.index(end) - 1]
    capital = mean(
        reports.get("annual", day, "balance", EQUITY) + _debt(reports, "annual", day)
        for day in (before, end)
    )
    profit = _operating_profit(lambda item: reports.get("annual", end, "income", item))
    return profit * (1 - tax_rate) / capital


def _yearly_roe(reports: Reports) -> list[float]:
    return [
        _roe(reports, before, end)
        for before, end in zip(reports.years[-YEARS - 1 : -1], reports.years[-YEARS:], strict=True)
    ]


def _roe(reports: Reports, before: date, end: date) -> float:
    equity = mean((reports.owners_equity("annual", before), reports.owners_equity("annual", end)))
    return reports.get("annual", end, "income", EQUITY_HOLDERS_PROFIT) / equity


def _recent_roe(reports: Reports) -> float:
    now = reports.owners_equity("quarter", reports.quarters[-1])
    before = reports.owners_equity("quarter", _year_earlier(reports))
    return reports.last_year(EQUITY_HOLDERS_PROFIT) / mean((before, now))


def _growth(reports: Reports, item: int) -> float:
    before = reports.get("quarter", _year_earlier(reports), "balance", item)
    return reports.get("quarter", reports.quarters[-1], "balance", item) / before - 1


def _year_earlier(reports: Reports) -> date:
    last = reports.quarters[-1]
    earlier = last.replace(year=last.year - 1)
    if earlier not in reports.quarters:
        raise MissingError(f"the quarter of {earlier}")
    return earlier


def _roe_filter(roes: list[float], rule: ValueRule) -> Filter:
    years = sum(roe >= rule.filters.roe for roe in roes)
    return Filter("roe", years, rule.filters.roe_years, years >= rule.filters.roe_years)


def _at_most(name: str, value: float, limit: float) -> Filter:
    return Filter(name, round(value, 4), limit, value <= limit)


def _at_least(name: str, value: float, limit: float) -> Filter:
    shown = None if value == float("-inf") else round(value, 4)
    return Filter(name, shown, limit, value >= limit)


def _series(ratios: list[Row], name: str) -> list[Row]:
    return sorted((row for row in ratios if row["ratio"] == name), key=lambda row: row["date"])


def _last(ratios: list[Row], name: str) -> float:
    rows = _series(ratios, name)
    if not rows:
        raise MissingError(name)
    return rows[-1]["value"]


def _median(ratios: list[Row], name: str, day: date) -> float | None:
    """Over the last five years."""
    start = date(day.year - YEARS, day.month, 1)
    values = [row["value"] for row in _series(ratios, name) if row["date"] >= start]
    return round(median(values), 2) if values else None
