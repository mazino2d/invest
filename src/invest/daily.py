"""The daily run: data, then views, then a message when something worth knowing changed."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime

from invest import signals, technical, value
from invest.core import Config, DataError, last_final_day, weekdays_after
from invest.ingest import fundamentals, prices
from invest.ingest.vndirect import VndirectClient, VndirectError
from invest.notify import report
from invest.store import Row, Store

# Without a holiday calendar, a few days without prices may be a holiday or a dead source.
QUIET_WEEKDAYS = 3
MAX_PROBLEMS_SHOWN = 5

Views = dict[str, Row]  # lens -> view, for one stock


@dataclass
class Result:
    updated: dict[str, date] = field(default_factory=dict)  # symbol -> last day of prices
    problems: list[str] = field(default_factory=list)  # data that could not be used
    joined: list[str] = field(default_factory=list)  # index members since the last run
    left: list[str] = field(default_factory=list)


def run(
    client: VndirectClient,
    store: Store,
    config: Config,
    send: Callable[[str], None],
    now: datetime,
    weekly: bool = False,
) -> Result:
    result = Result()
    views: dict[str, Views] = {}
    notified = store.notified()
    for symbol in _members(client, store, config, now, result):
        try:
            # Keep the stored prices and the last verdict rather than act on bad data.
            rows = prices.fetch(client, symbol, now)
            prices.check(rows, store.prices(symbol))
            store.save_prices(symbol, rows)
            result.updated[symbol] = rows[-1]["date"]
            _refresh_fundamentals(client, store, symbol, now, result)
            lenses = {
                technical.LENS: technical.view(symbol, rows, config.technical, now),
                value.LENS: value.view(
                    symbol,
                    rows,
                    store.statements(symbol),
                    store.ratios(symbol),
                    config.value,
                    now,
                ),
            }
            signal = signals.view(
                lenses[value.LENS],
                notified.get(f"{signals.LENS}/{symbol}"),
                config.value.margin_of_safety,
                config.signal,
                now,
            )
            views[symbol] = {**lenses, signals.LENS: signal}
        except (VndirectError, DataError) as error:
            result.problems.append(f"{symbol}: {error}")
            continue
        for view in views[symbol].values():
            store.save_view(view)

    store.save_run(now, result.problems)
    for text, sent in _messages(result, views, notified, now, weekly):
        send(text)
        # Only after sending: a failed message is tried again on the next run.
        if sent:
            store.save_notified(store.notified() | sent)
    return result


def _members(
    client: VndirectClient, store: Store, config: Config, now: datetime, result: Result
) -> list[str]:
    """The index today, or as last known when the source's answer cannot be right."""
    known = store.members()
    try:
        members = client.index_members(config.index)
        if len(set(members)) != config.index_size:
            raise DataError(f"{len(set(members))} members instead of {config.index_size}")
    except (VndirectError, DataError) as error:
        if not known:
            raise DataError(f"{config.index}: {error}") from error
        result.problems.append(f"{config.index}: {error}")
        return known
    if members != known:
        store.save_members(last_final_day(now), members)
        if known:
            result.joined = sorted(set(members) - set(known))
            result.left = sorted(set(known) - set(members))
    return members


def _refresh_fundamentals(
    client: VndirectClient, store: Store, symbol: str, now: datetime, result: Result
) -> None:
    """Weekly. A failure is reported, and the stored reports are still good to use."""
    if not fundamentals.is_due(store.ratios(symbol), now):
        return
    try:
        fetched = fundamentals.fetch_statements(client, symbol, now)
        if not fetched:
            raise DataError("no financial reports")
        ratios = fundamentals.fetch_ratios(client, symbol, fetched[0]["form"], now)
    except (VndirectError, DataError) as error:
        result.problems.append(f"{symbol}: {error}")
        return
    store.save_statements(symbol, fundamentals.merge(store.statements(symbol), fetched))
    store.save_ratios(symbol, ratios)  # last: its age says when the next refresh is due


def _messages(
    result: Result, views: dict[str, Views], notified: dict[str, str], now: datetime, weekly: bool
) -> list[tuple[str, dict[str, str]]]:
    """Each message, with the states it tells the reader about."""
    messages: list[tuple[str, dict[str, str]]] = []
    if result.problems:
        lines = result.problems[:MAX_PROBLEMS_SHOWN]
        if hidden := len(result.problems) - len(lines):
            lines.append(f"và {hidden} lỗi khác")
        text = "⚠️ Không cập nhật được một số dữ liệu, giữ số liệu cũ\n"
        messages.append((text + "\n".join(lines), {}))

    today = last_final_day(now)
    quiet = [s for s, day in result.updated.items() if weekdays_after(day, today) >= QUIET_WEEKDAYS]
    if quiet:
        oldest = min(result.updated[symbol] for symbol in quiet)
        text = f"⚠️ {', '.join(quiet)} chưa có giá mới từ {oldest:%d/%m}. "
        messages.append((text + "Nếu không phải nghỉ lễ thì nguồn dữ liệu có vấn đề", {}))

    if result.joined or result.left:
        text = f"🔁 VN30 thêm {', '.join(result.joined)}, bỏ {', '.join(result.left)}"
        messages.append((text, {}))

    states = {_key(v[signals.LENS]): v[signals.LENS]["verdict"] for v in views.values()}
    news = {key: state for key, state in states.items() if notified.get(key) != state}
    shown = [v for v in views.values() if weekly or _key(v[signals.LENS]) in news]
    if shown:
        known = any(key.startswith(f"{signals.LENS}/") for key in notified)
        title = "Tổng kết tuần" if weekly else "Thay đổi trạng thái" if known else "Bắt đầu"
        day = max(v[signals.LENS]["date"] for v in shown)
        text = f"📊 {title}, giá ngày {day:%d/%m/%Y}\n\n{report(shown)}"
        messages.append((text, states if weekly else news))
    return messages


def _key(view: Row) -> str:
    return f"{view['lens']}/{view['symbol']}"
