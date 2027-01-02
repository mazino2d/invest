"""A made-up market: one bank and one company, with round figures that are easy to check."""

from dataclasses import replace
from datetime import date, timedelta

import httpx
import pytest

from invest import daily
from invest.core import TechnicalRule, load_config
from invest.ingest.vndirect import VndirectClient
from invest.store import Store

FRIDAY = date(2026, 1, 9)
CONFIG = replace(
    load_config(),
    index_size=2,
    technical=TechnicalRule(version=1, average_days=3, buffer=0.02, confirm_days=5),
)
YEAR_ENDS = [date(year, 12, 31) for year in range(2019, 2025)]
QUARTER_ENDS = [
    date(year, month, day)
    for year in (2023, 2024, 2025)
    for month, day in ((3, 31), (6, 30), (9, 30), (12, 31))
][:-1]

# Income is per year; quarters get a fourth of it. Equity stays flat, so ROE is 20%.
BANK = {
    101: {12700: 10_000e9, 13000: 9_000e9, 14000: 1_000e9, 412100: 7_000e9, 412520: 50e9},
    102: {23000: 200e9, 23003: 200e9},
    103: {32000: 100e9},
}
COMPANY = {
    1: {12700: 1_500e9, 13000: 500e9, 14000: 1_000e9, 11100: 300e9, 13110: 200e9},
    2: {
        21001: 2_000e9,
        23100: 600e9,
        22110: 200e9,
        22200: 100e9,
        22510: 10e9,
        23000: 200e9,
        23003: 200e9,
    },
    3: {32000: 250e9, 22230: 50e9},
}
RATIOS = {
    "OUTSTANDING_SHARES": 100e6,
    "PRICE_TO_BOOK": 2.0,
    "PRICE_TO_EARNINGS": 10.0,
    "BAD_LOANS_RATIO_AQ": 0.01,
    "PROVISION_BAD_LOANS_AQ": 1.5,
    "NET_INTEREST_MARGIN_TR_AVG5Q": 0.03,
}


def bars(*closes, last=FRIDAY):
    """One bar a day, ending on `last`, in thousands of VND."""
    return [
        {
            "date": str(last - timedelta(days=len(closes) - 1 - i)),
            "close": close,
            "nmVolume": 1000.0,
            **{field: close for field in ("adOpen", "adHigh", "adLow", "adClose")},
        }
        for i, close in enumerate(closes)
    ]


def reports(lines, period, ends):
    share = {"ANNUAL": 1, "QUARTER": 1 / 4}[period]
    return [
        {
            "fiscalDate": str(end),
            "modelType": float(model),
            "itemCode": float(item),
            "numericValue": figure * (share if model % 100 == 2 else 1),
            "createdDate": f"{end + timedelta(days=30)} 00:00:00",
        }
        for end in ends
        for model, items in lines.items()
        for item, figure in items.items()
    ]


class World:
    """A source that answers like VNDIRECT, a store and a phone."""

    def __init__(self, root):
        self.store = Store(root)
        self.members = ["AAA", "BBB"]
        self.market = {"AAA": bars(10, 10, 10, 10.5), "BBB": bars(20, 20, 20, 19)}
        self.lines = {"AAA": BANK, "BBB": COMPANY}
        self.ratios = {"AAA": dict(RATIOS), "BBB": dict(RATIOS)}
        self.messages = []
        self.requests = []

    def client(self):
        return VndirectClient(httpx.MockTransport(self._serve), lambda _: None)

    def run(self, now, send=None, **options):
        self.requests = []
        send = send or self.messages.append
        return daily.run(self.client(), self.store, CONFIG, send, now, **options)

    def _serve(self, request):
        table = request.url.path.rsplit("/", 1)[1]
        query = dict(part.split(":", 1) for part in request.url.params["q"].split("~"))
        self.requests.append(table)
        symbol = query.get("code")
        if table == "stocks":
            rows = [{"code": member} for member in self.members]
        elif table == "stock_prices":
            rows = self.market[symbol]
        elif table == "financial_statements":
            ends = YEAR_ENDS if query["reportType"] == "ANNUAL" else QUARTER_ENDS
            lines = self.lines[symbol]
            rows = lines if lines is None else reports(lines, query["reportType"], ends)
        else:
            figure = self.ratios[symbol].get(query["ratioCode"])
            rows = [{"reportDate": str(end), "value": figure} for end in QUARTER_ENDS]
        if rows is None:
            return httpx.Response(403)
        return httpx.Response(200, json={"data": rows, "totalElements": len(rows)})


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)
