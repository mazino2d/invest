from datetime import UTC, date, datetime, timedelta

import httpx
import pytest

from invest import cli, daily
from invest.core import Asset, Config, DataError, TechnicalRule, last_final_day, weekdays_after
from invest.ingest.vndirect import VndirectClient
from invest.notify import NotifyError, Telegram, describe
from invest.store import Store

CONFIG = Config(
    assets=(Asset("AAA", "stock", "VND"), Asset("BBB", "stock", "VND")),
    technical=TechnicalRule(version=1, average_days=3, buffer=0.02, confirm_days=5),
)
FRIDAY = date(2026, 1, 9)
EVENING = datetime(2026, 1, 9, 11, 37, tzinfo=UTC)  # 18:37 in Vietnam


def bars(*closes, last=FRIDAY):
    """One bar a day, ending on `last`."""
    return [
        {
            "date": str(last - timedelta(days=len(closes) - 1 - i)),
            "close": close,
            "nmVolume": 1000.0,
            **{field: close for field in ("adOpen", "adHigh", "adLow", "adClose")},
        }
        for i, close in enumerate(closes)
    ]


class World:
    """A made-up market, a store and a phone."""

    def __init__(self, root):
        self.store = Store(root)
        self.market = {"AAA": bars(10, 10, 10, 10.5), "BBB": bars(20, 20, 20, 19)}
        self.messages = []

    def run(self, now=EVENING, send=None, **options):
        client = VndirectClient(httpx.MockTransport(self._serve), lambda _: None)
        send = send or self.messages.append
        return daily.run(client, self.store, CONFIG, send, now, **options)

    def _serve(self, request):
        rows = next(v for k, v in self.market.items() if f"code:{k}" in str(request.url))
        if rows is None:
            return httpx.Response(403)
        return httpx.Response(200, json={"data": rows, "totalElements": len(rows)})


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def test_first_run_introduces_every_asset_then_stays_silent(world):
    world.run()
    assert len(world.messages) == 1
    assert "AAA: 🟢" in world.messages[0] and "BBB: 🔴" in world.messages[0]
    world.run()
    assert len(world.messages) == 1


def test_reports_only_what_changed(world):
    world.run()
    world.market["AAA"] = bars(10, 10, 10, 10.5, 10.5, 10.5, 9.6, last=FRIDAY + timedelta(days=3))
    world.market["BBB"] = bars(20, 20, 20, 19, 19, 19, 19, last=FRIDAY + timedelta(days=3))
    world.run(now=EVENING + timedelta(days=3))
    assert len(world.messages) == 2
    assert "AAA: 🔴" in world.messages[1] and "BBB" not in world.messages[1]


def test_a_message_that_failed_is_sent_on_the_next_run(world):
    def broken(_):
        raise NotifyError("down")

    with pytest.raises(NotifyError):
        world.run(send=broken)
    assert world.store.prices("AAA")  # the data is kept
    world.run()
    assert len(world.messages) == 1


def test_bad_data_keeps_stored_prices_and_the_other_asset_goes_on(world):
    world.run()
    before = world.store.prices("AAA")
    world.market["AAA"] = bars(10, 10, 10, 5)  # a split the source did not adjust
    result = world.run()
    assert result.problems == ["AAA: impossible price move on 2026-01-09"]
    assert list(result.updated) == ["BBB"]
    assert world.store.prices("AAA") == before
    assert "giữ trạng thái cũ" in world.messages[-1]


@pytest.mark.parametrize(
    ("market", "problem"),
    [
        (None, "HTTP 403"),
        ([], "no prices"),
        (bars(10, 10), "known days are missing"),
        (bars(10, 10, 10, 0), "not positive"),
        (bars(10, 10, 10, 10) * 2, "two bars"),
        ([{**bars(10)[0], "adClose": None}], "incomplete bar"),
    ],
)
def test_refuses_bad_data(world, market, problem):
    world.run()
    world.market["AAA"] = market
    assert problem in world.run().problems[0]


def test_ignores_a_day_that_is_still_trading(world):
    result = world.run(now=datetime(2026, 1, 9, 4, 0, tzinfo=UTC))  # 11:00 in Vietnam
    assert result.updated["AAA"] == FRIDAY - timedelta(days=1)


def test_warns_when_prices_stop_coming(world):
    world.run()
    world.run(now=EVENING + timedelta(days=4))  # Tuesday: two weekdays
    assert len(world.messages) == 1
    world.run(now=EVENING + timedelta(days=5))
    assert "AAA, BBB chưa có giá mới từ 09/01" in world.messages[-1]


def test_weekly_reports_everything_and_counts_as_notified(world):
    world.run(weekly=True)
    world.run()
    assert len(world.messages) == 1 and "Tổng kết tuần" in world.messages[0]


def test_a_stored_view_never_changes(world):
    world.run()
    first = world.store.views("technical", FRIDAY)
    world.market["AAA"] = bars(10, 10, 10, 9.5)
    world.run()
    assert world.store.views("technical", FRIDAY) == first
    assert [view["symbol"] for view in first] == ["AAA", "BBB"]


def test_unreadable_stored_prices_stop_the_asset(world):
    world.run()
    (world.store.root / "prices" / "AAA.parquet").write_text("broken")
    assert "cannot read" in world.run().problems[0]


def test_market_clock():
    assert last_final_day(datetime(2026, 1, 9, 8, 29, tzinfo=UTC)) == date(2026, 1, 8)
    assert last_final_day(datetime(2026, 1, 9, 8, 30, tzinfo=UTC)) == FRIDAY
    assert weekdays_after(FRIDAY, FRIDAY + timedelta(days=3)) == 1


def test_message_line():
    view = {
        "symbol": "AAA",
        "verdict": "negative",
        "evidence": '{"adj_close": 44050, "average": 59490, "average_days": 200,'
        ' "distance": -0.2595}',
    }
    assert describe(view) == "AAA: 🔴 Xu hướng gãy. Giá 44.050, MA200 59.490 (-25,9%)"


def test_telegram_errors_never_show_the_token():
    def unreachable(request):
        raise httpx.ConnectError(f"no route to {request.url}")

    for handler in (unreachable, lambda _: httpx.Response(401, text="bot SECRET")):
        with pytest.raises(NotifyError) as caught:
            Telegram("SECRET", "1", httpx.MockTransport(handler)).send("hi")
        assert "SECRET" not in str(caught.value)
        assert caught.value.__suppress_context__ or caught.value.__context__ is None


def test_telegram_refusal_says_why():
    answer = httpx.Response(400, json={"ok": False, "description": "Bad Request: chat not found"})
    with pytest.raises(NotifyError, match="chat not found"):
        Telegram("SECRET", "1", httpx.MockTransport(lambda _: answer)).send("hi")


def test_telegram_config_comes_from_the_environment_or_a_file(tmp_path, monkeypatch):
    for name in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
        monkeypatch.delenv(name, raising=False)
    file = tmp_path / "telegram.env"
    with pytest.raises(NotifyError):
        Telegram.from_config(file)
    file.write_text("TELEGRAM_BOT_TOKEN='a'\n\nTELEGRAM_CHAT_ID=1\n")
    Telegram.from_config(file)


def test_print_is_refused_in_ci(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CI", "true")
    with pytest.raises(SystemExit):
        cli.main(["daily", "--print", "--data", str(tmp_path)])
    assert "CI log" in capsys.readouterr().err


def test_store_refuses_corrupt_files(tmp_path):
    (tmp_path / "prices").mkdir()
    (tmp_path / "prices" / "AAA.parquet").write_text("x")
    with pytest.raises(DataError):
        Store(tmp_path).prices("AAA")
