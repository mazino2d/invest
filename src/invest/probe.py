"""Does the source have what the analysis needs? Reports counts and field names only."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from invest.ingest.finhay import FinhayClient, FinhayError, Row

SYMBOLS = {"VCB": True, "FPT": False, "HPG": False}  # symbol -> is a bank
STATEMENTS = ("income-statement", "balance-sheet", "cash-flow")
YEARS_NEEDED = 5
BARS_NEEDED = 5 * 240  # about five years of trading days
MAX_GAP_DAYS = 15  # the Tet holiday closes the market for up to about ten days
MAX_AGE_DAYS = 15

# Finhay does not document its bank fields, so these are guesses at the names. When one is
# not found, read the full field list in the saved responses before giving up on it.
BANK_FIELDS = {
    "net interest margin": ("nim",),
    "bad debt": ("noxau", "npl"),
    "bad debt coverage": ("baophu", "llr", "coverage"),
}


@dataclass(frozen=True)
class Check:
    symbol: str
    name: str
    ok: bool
    detail: str


def run(client: FinhayClient, now: datetime, save_to: Path | None = None) -> list[Check]:
    checks: list[Check] = []
    for symbol, is_bank in SYMBOLS.items():

        def fetch(name: str, call, symbol=symbol) -> list[Row] | None:
            try:
                rows = call()
            except FinhayError as error:
                if error.code.startswith("AUTH_"):
                    raise  # every other request would fail the same way
                # The message comes from the server, so only the code is reported.
                checks.append(Check(symbol, name, False, f"request failed: {error.code}"))
                return None
            if save_to:
                save_to.mkdir(parents=True, exist_ok=True)
                target = save_to / f"{symbol}-{name.replace(' ', '-')}.json"
                target.write_text(json.dumps(rows, ensure_ascii=False, indent=1))
            return rows

        start = now - timedelta(days=365 * 10)
        bars = fetch("prices", lambda s=symbol, f=start: client.price_history(s, f, now))
        if bars is not None:
            checks.append(check_prices(symbol, bars, now))

        for kind in STATEMENTS:
            for period in ("annual", "quarterly"):
                name = f"{kind} {period}"
                rows = fetch(name, lambda s=symbol, k=kind, p=period: client.statements(s, k, p))
                if rows is not None:
                    checks.append(check_periods(symbol, name, rows, period))

        for period in ("annual", "quarterly"):
            name = f"ratios {period}"
            rows = fetch(name, lambda s=symbol, p=period: client.ratios(s, p))
            if rows is None:
                continue
            checks.append(check_periods(symbol, name, rows, period))
            if is_bank:
                checks.extend(check_bank_fields(symbol, rows, period))
    return checks


def check_prices(symbol: str, bars: list[Row], now: datetime) -> Check:
    days = sorted(
        datetime.fromtimestamp(bar["t"], UTC).date()
        for bar in bars
        if bar.get("t") is not None and bar.get("c") is not None
    )
    if not days:
        return Check(symbol, "prices", False, "no bars")
    gap = max(((b - a).days for a, b in zip(days, days[1:], strict=False)), default=0)
    age = (now.astimezone(UTC).date() - days[-1]).days
    ok = (
        len(days) >= BARS_NEEDED
        and len(set(days)) == len(days)
        and gap <= MAX_GAP_DAYS
        and age <= MAX_AGE_DAYS
    )
    detail = (
        f"{len(days)} bars, {len(days) - len(set(days))} duplicates, "
        f"{days[0]} to {days[-1]}, longest gap {gap} days"
    )
    return Check(symbol, "prices", ok, detail)


def check_periods(symbol: str, name: str, rows: list[Row], period: str) -> Check:
    found = {_period(row) for row in rows if _fields(row) and row.get("year")}
    needed = YEARS_NEEDED * (4 if period == "quarterly" else 1)
    fields = {field for row in rows for field in _fields(row)}
    span = f", {_label(min(found))} to {_label(max(found))}" if found else ""
    detail = f"{len(found)} of {needed} periods{span}, {len(fields)} fields"
    return Check(symbol, name, len(found) >= needed, detail)


def check_bank_fields(symbol: str, rows: list[Row], period: str) -> list[Check]:
    needed = YEARS_NEEDED * (4 if period == "quarterly" else 1)
    checks = []
    for label, hints in BANK_FIELDS.items():
        counts: dict[str, int] = {}
        for row in rows:
            for field in _fields(row):
                if any(hint in field.lower().replace("_", "") for hint in hints):
                    counts[field] = counts.get(field, 0) + 1
        detail = ", ".join(f"{field} in {n} periods" for field, n in sorted(counts.items()))
        ok = max(counts.values(), default=0) >= needed
        checks.append(Check(symbol, f"{label} {period}", ok, detail or "no matching field"))
    return checks


def _fields(row: Row) -> set[str]:
    return {k for k, v in row.items() if v is not None and k not in ("year", "quarter")}


def _period(row: Row) -> tuple[int, int]:
    return int(row["year"]), int(row.get("quarter") or 0)


def _label(period: tuple[int, int]) -> str:
    year, quarter = period
    return f"{year}Q{quarter}" if quarter else str(year)
