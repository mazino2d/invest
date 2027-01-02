"""Financial reports and the ratios that the reports alone do not give."""

from datetime import date, datetime, timedelta

from invest.core import DataError
from invest.ingest.vndirect import Period, VndirectClient
from invest.store import Row

# Reports change a few times a year, so asking once a week is enough.
REFRESH_AFTER = timedelta(days=6)
ANNUAL_YEARS = 11
QUARTER_YEARS = 6
RATIO_YEARS = 6

FORMS = {1: "company", 101: "bank"}  # by the code of the balance sheet
STATEMENT_NAMES = {1: "balance", 2: "income", 3: "cash_flow"}
# Brokers have the form "other" and their statements are stored under these names.
BROKER_STATEMENTS = {"89.0": "balance", "90.0": "income", "91.0": "cash_flow"}
TOTAL_ASSETS, LIABILITIES, EQUITY = 12700, 13000, 14000

RATIOS = {
    "price_to_book": "PRICE_TO_BOOK",
    "price_to_earnings": "PRICE_TO_EARNINGS",
    "shares": "OUTSTANDING_SHARES",
}
BANK_RATIOS = {
    "bad_debt": "BAD_LOANS_RATIO_AQ",
    "bad_debt_coverage": "PROVISION_BAD_LOANS_AQ",
    "interest_margin": "NET_INTEREST_MARGIN_TR_AVG5Q",
}


def is_due(stored_ratios: list[Row], now: datetime) -> bool:
    return not stored_ratios or now - stored_ratios[0]["fetched_at"] >= REFRESH_AFTER


def fetch_statements(client: VndirectClient, symbol: str, now: datetime) -> list[Row]:
    annual = client.statements(symbol, "ANNUAL", date(now.year - ANNUAL_YEARS, 12, 31))
    codes = {int(row["modelType"]) for row in annual}
    form = next((FORMS[code] for code in FORMS if code in codes), "other")
    rows = _rows(symbol, form, "ANNUAL", annual, now)
    if form != "other":  # the others are not valued, so their quarters have no use yet
        quarters = client.statements(symbol, "QUARTER", date(now.year - QUARTER_YEARS, 1, 1))
        rows += _rows(symbol, form, "QUARTER", quarters, now)
        _check_balance(rows)
    return rows


def merge(stored: list[Row], fetched: list[Row]) -> list[Row]:
    """`stored`, plus a row for every figure that is new or has changed."""
    known = latest(stored)
    return stored + [
        row for row in fetched if (old := known.get(_key(row))) is None or old != row["value"]
    ]


def latest(rows: list[Row]) -> dict[tuple, float]:
    """The last known value of every figure. Versions are stored oldest first."""
    return {_key(row): row["value"] for row in rows}


def fetch_ratios(client: VndirectClient, symbol: str, form: str, now: datetime) -> list[Row]:
    since = date(now.year - RATIO_YEARS, 1, 1)
    wanted = RATIOS | (BANK_RATIOS if form == "bank" else {})
    return [
        {
            "symbol": symbol,
            "ratio": name,
            "date": date.fromisoformat(row["reportDate"]),
            "value": row["value"],
            "source": "vndirect",
            "fetched_at": now,
        }
        for name, code in wanted.items()
        for row in client.ratio(symbol, code, since)
        if row.get("value") is not None
    ]


def fetch_lines(client: VndirectClient) -> list[Row]:
    """The name of every report line, by the form, statement and item it is stored under."""
    models = {
        base + number: (form, name)
        for base, form in ((0, "company"), (100, "bank"))
        for number, name in STATEMENT_NAMES.items()
    } | {int(float(name)): ("other", name) for name in BROKER_STATEMENTS}
    return [
        {
            "form": form,
            "statement": statement,
            "item": int(row["itemCode"]),
            "name": row["itemVnName"],
            "name_en": row["itemEnName"],
        }
        for row in client.statement_lines(sorted(models))
        for form, statement in [models[int(row["modelType"])]]
    ]


def _rows(symbol: str, form: str, period: Period, raw: list[Row], now: datetime) -> list[Row]:
    return [
        {
            "symbol": symbol,
            "form": form,
            "period": period.lower(),
            "period_end": date.fromisoformat(row["fiscalDate"]),
            "statement": STATEMENT_NAMES.get(int(row["modelType"]) % 100, str(row["modelType"])),
            "item": int(row["itemCode"]),
            "value": row["numericValue"],
            "entered_on": date.fromisoformat(row["createdDate"][:10]),
            "seen_at": now,
            "source": "vndirect",
        }
        for row in raw
        if row.get("numericValue") is not None
    ]


def _check_balance(rows: list[Row]) -> None:
    """Assets must equal liabilities plus equity, or some figure is wrong or missing."""
    figures = latest(rows)
    for period, end, statement, item in figures:
        if (statement, item) != ("balance", TOTAL_ASSETS):
            continue
        assets = figures[period, end, statement, item]
        funding = [figures.get((period, end, "balance", i), 0) for i in (LIABILITIES, EQUITY)]
        if abs(assets - sum(funding)) > abs(assets) * 0.001:
            raise DataError(f"balance sheet of {end} does not add up")


def _key(row: Row) -> tuple:
    return row["period"], row["period_end"], row["statement"], row["item"]
