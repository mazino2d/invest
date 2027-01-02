"""The daily run: prices, then views, then a message when something changed."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime

from invest import technical
from invest.core import Config, DataError, last_final_day, weekdays_after
from invest.ingest import prices
from invest.ingest.vndirect import VndirectClient, VndirectError
from invest.notify import describe
from invest.store import Row, Store

# Without a holiday calendar, a few days without prices may be a holiday or a dead source.
QUIET_WEEKDAYS = 3


@dataclass
class Result:
    updated: dict[str, date] = field(default_factory=dict)  # symbol -> last day of prices
    problems: list[str] = field(default_factory=list)  # data that could not be used
    messages: int = 0


def run(
    client: VndirectClient,
    store: Store,
    config: Config,
    send: Callable[[str], None],
    now: datetime,
    weekly: bool = False,
) -> Result:
    result = Result()
    views: list[Row] = []
    for asset in config.assets:
        try:
            rows = prices.fetch(client, asset, now)
            prices.check(rows, store.prices(asset.symbol))
        except (VndirectError, DataError) as error:
            # Keep the stored prices and the last verdict rather than act on bad data.
            result.problems.append(f"{asset.symbol}: {error}")
            continue
        store.save_prices(asset.symbol, rows)
        result.updated[asset.symbol] = rows[-1]["date"]
        view = technical.view(asset.symbol, rows, config.technical, now)
        store.save_view(view)
        views.append(view)

    for text, sent in _messages(result, views, store.notified(), now, weekly):
        send(text)
        result.messages += 1
        # Only after sending: a failed message is tried again on the next run.
        if sent:
            store.save_notified(store.notified() | sent)
    return result


def _messages(
    result: Result, views: list[Row], notified: dict[str, str], now: datetime, weekly: bool
) -> list[tuple[str, dict[str, str]]]:
    """Each message, with the verdicts it tells the reader about."""
    messages: list[tuple[str, dict[str, str]]] = []
    if result.problems:
        text = "⚠️ Không cập nhật được dữ liệu, giữ trạng thái cũ\n"
        messages.append((text + "\n".join(result.problems), {}))

    today = last_final_day(now)
    quiet = [s for s, day in result.updated.items() if weekdays_after(day, today) >= QUIET_WEEKDAYS]
    if quiet:
        oldest = min(result.updated[symbol] for symbol in quiet)
        text = f"⚠️ {', '.join(quiet)} chưa có giá mới từ {oldest:%d/%m}. "
        messages.append((text + "Nếu không phải nghỉ lễ thì nguồn dữ liệu có vấn đề", {}))

    changed = [view for view in views if notified.get(_key(view)) != view["verdict"]]
    shown = views if weekly else changed
    if shown:
        title = "Tổng kết tuần" if weekly else "Thay đổi trạng thái" if notified else "Bắt đầu"
        day = max(view["date"] for view in shown)
        lines = [f"📊 {title}, giá ngày {day:%d/%m/%Y}", *map(describe, shown)]
        messages.append(("\n".join(lines), {_key(view): view["verdict"] for view in shown}))
    return messages


def _key(view: Row) -> str:
    return f"{view['lens']}/{view['symbol']}"
