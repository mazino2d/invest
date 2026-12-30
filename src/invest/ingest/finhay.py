"""Finhay (FHSC) market data. Docs: https://developers.fhsc.com.vn

Only read endpoints that need the API key alone. Account and order endpoints also need
the API secret, which this project never asks for.
"""

import random
import re
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any, Literal, Self

import httpx

BASE_URL = "https://open-api.fhsc.com.vn"
MAX_RETRIES = 3
STATEMENT_PAGE_SIZE = 5
MAX_PAGES = 40

Period = Literal["annual", "quarterly"]
Statement = Literal["income-statement", "balance-sheet", "cash-flow"]
Row = dict[str, Any]


class FinhayError(Exception):
    """The API refused a request, could not be reached or sent an unexpected answer."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


class FinhayClient:
    def __init__(
        self,
        api_key: str | None,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        headers = {"X-FH-APIKEY": api_key} if api_key else {}
        self._http = httpx.Client(
            base_url=BASE_URL, headers=headers, timeout=30, transport=transport
        )
        self._sleep = sleep

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self._http.close()

    def price_history(self, symbol: str, start: datetime, end: datetime) -> list[Row]:
        """Daily bars. o/h/l/c are adjusted for corporate actions, reference is not."""
        params = {
            "resolution": "1D",
            "from": int(start.timestamp()),
            "to": int(end.timestamp()),
        }
        data = self._get(f"/market/quotes/stocks/{symbol}/history", params)
        series = data.get("series") if isinstance(data, dict) else None
        return _rows(series)

    def statements(self, symbol: str, kind: Statement, period: Period) -> list[Row]:
        """Every available period, latest first."""
        params = {"symbol": symbol, "type": kind, "period": period, "limit": STATEMENT_PAGE_SIZE}
        return self._pages("/market/v2/financial-statement/statement", params, STATEMENT_PAGE_SIZE)

    def ratios(self, symbol: str, period: Period) -> list[Row]:
        """Every available period, latest first. Which ratios exist depends on the industry."""
        size = 10 if period == "annual" else 12
        params = {"symbol": symbol, "period": period}
        return self._pages("/market/company-financial/analysis", params, size)

    def ping(self) -> None:
        """Raise unless the API answers. Being refused for lack of a key is an answer."""
        try:
            self._get("/market/company-financial/overview", {"symbol": "VCB"})
        except FinhayError as error:
            if not error.code.startswith("AUTH_"):
                raise

    def _pages(self, path: str, params: Row, size: int) -> list[Row]:
        rows: list[Row] = []
        for page in range(1, MAX_PAGES + 1):
            batch = _rows(self._get(path, {**params, "page": page}))
            if batch and batch[0] in rows:
                raise FinhayError("BAD_RESPONSE", f"{path} repeats rows on page {page}")
            rows += batch
            if len(batch) < size:
                return rows
        raise FinhayError("BAD_RESPONSE", f"{path} has more than {MAX_PAGES} pages")

    def _get(self, path: str, params: Row) -> Any:
        for attempt in range(MAX_RETRIES + 1):
            last = attempt == MAX_RETRIES
            try:
                response = self._http.get(path, params=params)
            except httpx.TransportError as error:
                if last:
                    raise FinhayError("UNREACHABLE", type(error).__name__) from error
                self._sleep(2**attempt)
                continue

            try:
                body = response.json()
            except ValueError:
                body = None
            if not isinstance(body, dict):
                body = {}
            code = str(body.get("error_code", f"HTTP_{response.status_code}"))
            message = str(body.get("message", "no message"))

            if response.status_code == 200 and code == "0":
                return body.get("data")
            if code == "RATE_LIMIT_EXCEEDED" and not last:
                self._sleep(_retry_after(message) + random.uniform(0.05, 0.5))
            elif response.status_code >= 500 and not last:
                self._sleep(2**attempt)
            else:
                raise FinhayError(code, message)
        raise AssertionError("unreachable")


def _rows(data: Any) -> list[Row]:
    if data is None:
        return []
    if not isinstance(data, list) or not all(isinstance(row, dict) for row in data):
        raise FinhayError("BAD_RESPONSE", "expected a list of rows")
    return data


def _retry_after(message: str) -> int:
    """The wait is only given in the message text; the docs say to default to 60 seconds."""
    match = re.search(r"after (\d+) second", message, re.IGNORECASE)
    return int(match[1]) if match else 60
