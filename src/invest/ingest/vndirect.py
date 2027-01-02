"""VNDIRECT market data, from the public API behind its own web pages.

The API needs no account, but it is undocumented and may change or close without notice.
Keep requests few, and keep the data private.
"""

import time
from collections.abc import Callable
from datetime import date
from typing import Any, Literal, Self

import httpx

BASE_URL = "https://api-finfo.vndirect.com.vn/v4"
USER_AGENT = "invest/0.1 (personal research)"
MAX_RETRIES = 3
MAX_ROWS = 9000

Period = Literal["ANNUAL", "QUARTER"]
Row = dict[str, Any]


class VndirectError(Exception):
    """The API refused a request, could not be reached or sent an unexpected answer."""


class VndirectClient:
    def __init__(
        self,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self._http = httpx.Client(
            headers={"User-Agent": USER_AGENT}, timeout=30, transport=transport
        )
        self._sleep = sleep

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self._http.close()

    def prices(self, symbol: str, since: date) -> list[Row]:
        """Daily bars, oldest first, in thousands of VND.

        `close` is the price of the day and `adClose` is adjusted for corporate actions.
        `basicPrice` is the exchange's reference price, which is wrong on a few days.
        """
        rows = self._get("stock_prices", f"code:{symbol}~date:gte:{since}")
        return sorted(rows, key=lambda row: row["date"])

    def statements(self, symbol: str, period: Period, since: date) -> list[Row]:
        """One row per figure, in VND: `modelType` is the statement, `itemCode` the line.

        There is no publication date. `createdDate` is when VNDIRECT entered the figure,
        which is close to it from 2020 on; older periods were loaded in bulk in 2019.
        """
        query = f"code:{symbol}~reportType:{period}~fiscalDate:gte:{since}"
        return self._get("financial_statements", query)

    def statement_lines(self, models: list[int]) -> list[Row]:
        """The name of every line of these statements."""
        return self._get("financial_models", f"modelType:{','.join(map(str, models))}")

    def index_members(self, index: str) -> list[str]:
        """Symbols in the index today. The API keeps no history of them."""
        return sorted(row["code"] for row in self._get("stocks", f"indexCode:{index}"))

    def ratio(self, symbol: str, code: str, since: date) -> list[Row]:
        """One ratio over time, as computed by VNDIRECT, oldest first."""
        query = f"code:{symbol}~ratioCode:{code}~reportDate:gte:{since}"
        return sorted(self._get("ratios", query), key=lambda row: row["reportDate"])

    def _get(self, path: str, query: str) -> list[Row]:
        # Built by hand: the API's filter syntax uses ":" and "~" unescaped.
        url = f"{BASE_URL}/{path}?q={query}&size={MAX_ROWS}"
        body = self._fetch(path, url)
        rows = body.get("data") if isinstance(body, dict) else None
        if not isinstance(rows, list):
            raise VndirectError(f"{path}: unexpected answer")
        # The API drops rows over the limit silently. Never work with part of a history.
        if body.get("totalElements") != len(rows):
            raise VndirectError(f"{path}: got {len(rows)} of {body.get('totalElements')} rows")
        return rows

    def _fetch(self, path: str, url: str) -> Any:
        for attempt in range(MAX_RETRIES + 1):
            if attempt:
                self._sleep(2**attempt)
            try:
                response = self._http.get(url)
            except httpx.TransportError as error:
                problem = type(error).__name__
                continue
            problem = f"HTTP {response.status_code}"
            if response.status_code == 200:
                try:
                    return response.json()
                except ValueError:
                    raise VndirectError(f"{path}: answer is not JSON") from None
            if response.status_code != 429 and response.status_code < 500:
                break
        raise VndirectError(f"{path}: {problem}")
