"""The private pages: what the stored data says, as static files. Nothing is decided here.

The pages are in Vietnamese because their only reader is, and hold private data: they may
only be published behind a login.
"""

import json
import shutil
from datetime import date, datetime, timedelta
from importlib.resources import as_file, files
from itertools import pairwise
from pathlib import Path

from jinja2 import Environment, PackageLoader, StrictUndefined

from invest import signals, technical, value
from invest.core import MARKET_TZ, Config, DataError
from invest.dashboard import charts, words
from invest.notify import FILTERS, trend, warnings
from invest.store import Row, Store

LENSES = (signals.LENS, value.LENS, technical.LENS)
PRICED = ("act", "watch", "expensive")  # good stocks, where the price decides
RECENT_CHANGES = timedelta(days=14)
BANK_QUARTERS = 8
BANK_RATIOS = ("bad_debt", "bad_debt_coverage", "interest_margin")


def build(store: Store, config: Config, out: Path) -> int:
    """Write every page to `out` and return how many there are."""
    members = store.members()
    if not members:
        raise DataError("no stored data to show")
    history = _history(store, config)
    stocks = [_stock(store, config, symbol, history) for symbol in sorted(members)]
    newest = max((stock["price_day"] for stock in stocks if stock["price_day"]), default=None)
    run = store.last_run()
    shared = {
        "newest": newest,
        "run_at": datetime.fromisoformat(run["at"]).astimezone(MARKET_TZ) if run else None,
        "problems": run.get("problems", []),
        "names": words.NAMES,
        "outcomes": words.OUTCOMES,
    }
    pages = {
        "index.html": {
            "groups": _groups(stocks),
            "changes": _recent(stocks, newest),
            "total": len(stocks),
        },
        "data.html": {"stocks": stocks, "max_report_age": value.MAX_REPORT_AGE_DAYS},
        "404.html": {},
    }

    templates = Environment(
        loader=PackageLoader("invest.dashboard"),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    templates.filters |= words.FORMATS
    # A stock that left the index must not keep an old page.
    shutil.rmtree(out / "stocks", ignore_errors=True)
    (out / "stocks").mkdir(parents=True)
    with as_file(files("invest.dashboard") / "static") as static:
        shutil.copytree(static, out, dirs_exist_ok=True)
    for name, content in pages.items():
        (out / name).write_text(
            templates.get_template(name).render(
                shared | content, root="/" if name == "404.html" else ""
            )
        )
    page = templates.get_template("stock.html")
    for stock in stocks:
        path = out / "stocks" / f"{stock['symbol']}.html"
        path.write_text(page.render(shared, stock=stock, root="../"))
    return len(pages) + len(stocks)


def _history(store: Store, config: Config) -> dict[str, list[Row]]:
    """The signals of every stock, oldest first. Older rules meant other things: left out."""
    history: dict[str, list[Row]] = {}
    for day in store.view_days(signals.LENS):
        for view in store.views(signals.LENS, day):
            if view["rule_version"] == config.signal.version:
                history.setdefault(view["symbol"], []).append(view)
    return history


def _stock(store: Store, config: Config, symbol: str, history: dict[str, list[Row]]) -> dict:
    prices, ratios = store.prices(symbol), store.ratios(symbol)
    statements = store.statements(symbol)
    quarters = [row["period_end"] for row in statements if row["period"] == "quarter"]
    stock = {
        "symbol": symbol,
        "state": None,  # until the current rule has judged the stock
        "price": prices[-1]["close"] if prices else None,
        "price_day": prices[-1]["date"] if prices else None,
        "moved": _moved(prices),
        "charts": charts.prices(prices, config.technical.average_days),
        "years": value.yearly(statements),
        "quarters": (bank := _bank_quarters(ratios)),
        "sparks": {
            name: charts.spark([row[name] for row in reversed(bank)]) for name in BANK_RATIOS
        },
        "report": max(quarters, default=None),
        "fetched": ratios[0]["fetched_at"].astimezone(MARKET_TZ) if ratios else None,
        "warnings": [],
        "changes": [],
    }
    views = history.get(symbol)
    if not views:
        return stock

    latest = views[-1]
    day = latest["date"]
    found = {lens: _find(store, lens, day, symbol) for lens in LENSES}
    figures = json.loads(found[value.LENS]["evidence"])
    closes = {row["date"]: row["close"] for row in prices}
    valued = "value_base" in figures
    limit = figures["value_base"] * (1 - config.value.margin_of_safety) if valued else None
    changes = _changes(views, closes)
    return stock | {
        "state": latest["verdict"],
        "price": figures["price"],
        "price_day": day,
        "figures": figures,
        "valued": valued,
        "buy_below": limit,
        "scale": _scale(figures, limit),
        "reason": words.reason(latest["verdict"], found[value.LENS], figures),
        "failed": [FILTERS[name] for name in figures.get("failed", [])],
        "warnings": warnings(found),
        "checks": [words.check(check, config) for check in figures.get("filters", [])],
        "trend": trend(found[technical.LENS]),
        "since": changes[0]["day"],
        "changes": changes,
    }


def _find(store: Store, lens: str, day: date, symbol: str) -> Row:
    for view in store.views(lens, day):
        if view["symbol"] == symbol:
            return view
    raise DataError(f"{symbol}: no {lens} view on {day}")


def _changes(views: list[Row], closes: dict[date, float]) -> list[dict]:
    """The first state and every later change, newest first."""
    first = {"day": views[0]["date"], "state": views[0]["verdict"], "before": None}
    later = [
        {"day": view["date"], "state": view["verdict"], "before": old["verdict"]}
        for old, view in pairwise(views)
        if old["verdict"] != view["verdict"]
    ]
    return [change | {"price": closes.get(change["day"])} for change in reversed([first, *later])]


def _recent(stocks: list[dict], newest: date | None) -> list[dict]:
    changes = [
        change | {"symbol": stock["symbol"]}
        for stock in stocks
        for change in stock["changes"]
        if change["before"] and change["day"] >= newest - RECENT_CHANGES
    ]
    return sorted(changes, key=lambda change: change["day"], reverse=True)


def _moved(prices: list[Row]) -> float | None:
    """How far the last session moved the price, with dividends and splits left out."""
    if len(prices) < 2:
        return None
    return prices[-1]["adj_close"] / prices[-2]["adj_close"] - 1


def _scale(figures: dict, limit: float | None) -> dict | None:
    if not limit or limit <= 0:
        return None
    return charts.value_scale(figures, limit, charts.scale_ends([(figures, limit)]))


def _groups(stocks: list[dict]) -> list[tuple[str | None, list[dict]]]:
    """Like a message: by state, the cheapest first, or by name where no value is shown."""

    def dearness(stock: dict) -> tuple[float, str]:
        margin = stock["figures"].get("margin") if stock["state"] else None
        if margin is None or stock["state"] == "failed":
            margin = float("-inf")
        return -margin, stock["symbol"]

    # One scale for every stock whose price matters, so that their rows compare.
    priced = [s for s in stocks if s["state"] in PRICED and s["scale"]]
    if priced:
        ends = charts.scale_ends([(s["figures"], s["buy_below"]) for s in priced])
        for stock in priced:
            stock["shared_scale"] = charts.value_scale(stock["figures"], stock["buy_below"], ends)
    groups = [
        (state, sorted((s for s in stocks if s["state"] == state), key=dearness))
        for state in (*words.NAMES, None)
    ]
    return [(state, members) for state, members in groups if members]


def _bank_quarters(ratios: list[Row]) -> list[dict]:
    """The ratios only banks have, by quarter, newest first."""
    days: dict[date, dict] = {}
    for row in ratios:
        if row["ratio"] in BANK_RATIOS:
            days.setdefault(row["date"], dict.fromkeys(BANK_RATIOS))[row["ratio"]] = row["value"]
    return [{"end": day, **days[day]} for day in sorted(days, reverse=True)[:BANK_QUARTERS]]
