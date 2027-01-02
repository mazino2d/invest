"""The private data, as files in one directory. The workflow mirrors it to a bucket.

prices/<symbol>.parquet         full daily history, replaced on every run
views/<lens>/<date>.parquet     what each lens said on each day, one row per asset
notified.json                   the last verdict sent to Telegram: {"<lens>/<symbol>": ...}
"""

import json
import os
from datetime import date
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from invest.core import PRICES, VIEWS, DataError

Row = dict[str, Any]


class Store:
    def __init__(self, root: Path):
        self.root = root

    def prices(self, symbol: str) -> list[Row]:
        return _read(self._prices_path(symbol))

    def save_prices(self, symbol: str, rows: list[Row]) -> None:
        _write(self._prices_path(symbol), rows, PRICES)

    def views(self, lens: str, day: date) -> list[Row]:
        return _read(self._views_path(lens, day))

    def save_view(self, view: Row) -> None:
        """Keep the first view of a day: it is what was known, and maybe sent, at the time."""
        path = self._views_path(view["lens"], view["date"])
        rows = _read(path)
        if all(row["symbol"] != view["symbol"] for row in rows):
            _write(path, [*rows, view], VIEWS)

    def notified(self) -> dict[str, str]:
        path = self.root / "notified.json"
        return json.loads(path.read_text()) if path.exists() else {}

    def save_notified(self, verdicts: dict[str, str]) -> None:
        text = json.dumps(verdicts, indent=1, sort_keys=True)
        _replace(self.root / "notified.json", lambda path: path.write_text(text))

    def _prices_path(self, symbol: str) -> Path:
        return self.root / "prices" / f"{symbol}.parquet"

    def _views_path(self, lens: str, day: date) -> Path:
        return self.root / "views" / lens / f"{day}.parquet"


def _read(path: Path) -> list[Row]:
    if not path.exists():
        return []
    try:
        return pq.read_table(path).to_pylist()
    except (pa.ArrowException, OSError) as error:
        raise DataError(f"cannot read {path.name}: {type(error).__name__}") from error


def _write(path: Path, rows: list[Row], schema: pa.Schema) -> None:
    table = pa.Table.from_pylist(rows, schema)
    _replace(path, lambda target: pq.write_table(table, target))


def _replace(path: Path, write) -> None:
    """Never leave a half-written file behind: the workflow uploads whatever is there."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    write(temporary)
    os.replace(temporary, path)
