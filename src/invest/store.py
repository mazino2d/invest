"""The private data, as files in one directory. The workflow mirrors it to a bucket.

prices/<symbol>.parquet         full daily history, replaced on every run
statements/<symbol>.parquet     every version of every reported figure
ratios/<symbol>.parquet         ratios from the source, replaced when refreshed
index.json                      members of the index, one entry per change
views/<lens>/<date>.parquet     what each lens said on each day, one row per asset
notified.json                   the last state sent to Telegram: {"<lens>/<symbol>": ...}
run.json                        when the last run was, and what went wrong in it
"""

import json
import os
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from invest.core import PRICES, RATIOS, STATEMENTS, VIEWS, DataError

Row = dict[str, Any]


class Store:
    def __init__(self, root: Path):
        self.root = root

    def prices(self, symbol: str) -> list[Row]:
        return _read(self._path("prices", symbol))

    def save_prices(self, symbol: str, rows: list[Row]) -> None:
        _write(self._path("prices", symbol), rows, PRICES)

    def statements(self, symbol: str) -> list[Row]:
        return _read(self._path("statements", symbol))

    def save_statements(self, symbol: str, rows: list[Row]) -> None:
        _write(self._path("statements", symbol), rows, STATEMENTS)

    def ratios(self, symbol: str) -> list[Row]:
        return _read(self._path("ratios", symbol))

    def save_ratios(self, symbol: str, rows: list[Row]) -> None:
        _write(self._path("ratios", symbol), rows, RATIOS)

    def members(self) -> list[str]:
        history = self._json("index.json", [])
        return history[-1]["members"] if history else []

    def save_members(self, day: date, members: list[str]) -> None:
        history = self._json("index.json", [])
        self._save_json("index.json", [*history, {"from": str(day), "members": members}])

    def views(self, lens: str, day: date) -> list[Row]:
        return _read(self._views_path(lens, day))

    def view_days(self, lens: str) -> list[date]:
        """Every day with a view, oldest first."""
        paths = (self.root / "views" / lens).glob("[0-9]*.parquet")
        return sorted(date.fromisoformat(path.stem) for path in paths)

    def save_view(self, view: Row) -> None:
        """Keep the first view of a day: it is what was known, and maybe sent, at the time."""
        path = self._views_path(view["lens"], view["date"])
        rows = _read(path)
        if all(row["symbol"] != view["symbol"] for row in rows):
            _write(path, [*rows, view], VIEWS)

    def notified(self) -> dict[str, str]:
        return self._json("notified.json", {})

    def save_notified(self, verdicts: dict[str, str]) -> None:
        self._save_json("notified.json", verdicts)

    def last_run(self) -> dict[str, Any]:
        return self._json("run.json", {})

    def save_run(self, at: datetime, problems: list[str]) -> None:
        self._save_json("run.json", {"at": at.isoformat(), "problems": problems})

    def _json(self, name: str, default: Any) -> Any:
        path = self.root / name
        return json.loads(path.read_text()) if path.exists() else default

    def _save_json(self, name: str, content: Any) -> None:
        text = json.dumps(content, indent=1, sort_keys=True)
        _replace(self.root / name, lambda path: path.write_text(text))

    def _path(self, table: str, symbol: str) -> Path:
        return self.root / table / f"{symbol}.parquet"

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
