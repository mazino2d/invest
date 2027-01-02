import json
from datetime import UTC, date, datetime, timedelta
from typing import get_args

import httpx
import pytest
from conftest import FRIDAY, bars

from invest import cli, notify, signals
from invest.core import DataError, last_final_day, weekdays_after
from invest.notify import NotifyError, Telegram, describe
from invest.store import Store

EVENING = datetime(2026, 1, 9, 11, 37, tzinfo=UTC)  # 18:37 in Vietnam


def test_first_run_introduces_every_stock_then_stays_silent(world):
    result = world.run(EVENING)
    assert result.problems == []
    assert len(world.messages) == 1
    assert "AAA 10.500" in world.messages[0] and "BBB 19.000" in world.messages[0]
    world.run(EVENING)
    assert len(world.messages) == 1


def test_a_new_trend_is_not_news(world):
    world.run(EVENING)
    monday = FRIDAY + timedelta(days=3)
    world.market["BBB"] = bars(20, 20, 20, 19, 19, 19, 21, last=monday)
    world.run(EVENING + timedelta(days=3))
    assert world.store.views("technical", monday)[0]["verdict"] == "positive"
    assert len(world.messages) == 1


def test_reports_a_price_that_became_cheap(world):
    world.market["AAA"] = bars(*[20 * 0.9**i for i in range(4)])
    world.run(EVENING)
    monday = FRIDAY + timedelta(days=3)
    world.market["AAA"] = bars(*[20 * 0.9**i for i in range(12)], last=monday)
    world.store.save_prices("AAA", [])
    world.run(EVENING + timedelta(days=3))
    assert "🟢 Xem kỹ ngay\n• AAA" in world.messages[-1]
    assert "⚠️ giá đang trong xu hướng giảm" in world.messages[-1]
    assert "(trước: " in world.messages[-1]


def test_a_message_that_failed_is_sent_on_the_next_run(world):
    def broken(_):
        raise NotifyError("down")

    with pytest.raises(NotifyError):
        world.run(EVENING, send=broken)
    assert world.store.prices("AAA")  # the data is kept
    world.run(EVENING)
    assert len(world.messages) == 1


def test_bad_data_keeps_stored_prices_and_the_other_stock_goes_on(world):
    world.run(EVENING)
    before = world.store.prices("AAA")
    world.market["AAA"] = bars(10, 10, 10, 5)  # a split the source did not adjust
    result = world.run(EVENING)
    assert result.problems == ["AAA: impossible price move on 2026-01-09"]
    assert list(result.updated) == ["BBB"]
    assert world.store.prices("AAA") == before
    assert "giữ số liệu cũ" in world.messages[-1]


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
    world.run(EVENING)
    world.market["AAA"] = market
    assert problem in world.run(EVENING).problems[0]


def test_ignores_a_day_that_is_still_trading(world):
    result = world.run(datetime(2026, 1, 9, 4, 0, tzinfo=UTC))  # 11:00 in Vietnam
    assert result.updated["AAA"] == FRIDAY - timedelta(days=1)


def test_warns_when_prices_stop_coming(world):
    world.run(EVENING)
    world.run(EVENING + timedelta(days=4))  # Tuesday: two weekdays
    assert len(world.messages) == 1
    world.run(EVENING + timedelta(days=5))
    assert "AAA, BBB chưa có giá mới từ 09/01" in world.messages[-1]


def test_weekly_reports_everything_and_counts_as_notified(world):
    world.run(EVENING, weekly=True)
    world.run(EVENING)
    assert len(world.messages) == 1 and "Tổng kết tuần" in world.messages[0]


def test_a_stored_view_never_changes(world):
    world.run(EVENING)
    first = world.store.views("technical", FRIDAY)
    world.market["AAA"] = bars(10, 10, 10, 9.5)
    world.run(EVENING)
    assert world.store.views("technical", FRIDAY) == first
    assert [view["symbol"] for view in first] == ["AAA", "BBB"]


def test_unreadable_stored_prices_stop_the_stock(world):
    world.run(EVENING)
    (world.store.root / "prices" / "AAA.parquet").write_text("broken")
    assert "cannot read" in world.run(EVENING).problems[0]


def test_reports_are_asked_for_once_a_week(world):
    world.run(EVENING)
    assert "financial_statements" in world.requests
    world.run(EVENING + timedelta(days=1))
    assert "financial_statements" not in world.requests
    world.run(EVENING + timedelta(days=7))
    assert "financial_statements" in world.requests


def test_stored_reports_are_used_when_a_refresh_fails(world):
    world.run(EVENING)
    world.lines["AAA"] = None
    result = world.run(EVENING + timedelta(days=7))
    assert result.problems == ["AAA: financial_statements: HTTP 403"]
    view = world.store.views("value", FRIDAY)[0]
    assert view["verdict"] != "no_data"
    assert "📊" not in "".join(world.messages[1:])  # no verdict changed


def test_follows_the_index(world):
    world.run(EVENING)
    world.members = ["AAA", "CCC"]
    world.market["CCC"], world.lines["CCC"] = world.market["BBB"], world.lines["BBB"]
    world.ratios["CCC"] = world.ratios["BBB"]
    result = world.run(EVENING)
    assert (result.joined, result.left) == (["CCC"], ["BBB"])
    assert "VN30 thêm CCC, bỏ BBB" in world.messages[1]
    assert world.store.prices("BBB")  # history stays


def test_keeps_the_known_index_when_the_source_sends_part_of_it(world):
    world.run(EVENING)
    world.members = ["AAA"]
    result = world.run(EVENING)
    assert list(result.updated) == ["AAA", "BBB"]
    assert result.problems == ["VN30: 1 members instead of 2"]


def test_an_unknown_index_stops_the_run(world):
    world.members = []
    with pytest.raises(DataError, match="0 members"):
        world.run(EVENING)


def test_market_clock():
    assert last_final_day(datetime(2026, 1, 9, 8, 29, tzinfo=UTC)) == date(2026, 1, 8)
    assert last_final_day(datetime(2026, 1, 9, 8, 30, tzinfo=UTC)) == FRIDAY
    assert weekdays_after(FRIDAY, FRIDAY + timedelta(days=3)) == 1


def test_message_lines():
    technical = {
        "verdict": "negative",
        "evidence": '{"average": 59490, "average_days": 200, "distance": -0.2595}',
    }

    def line(verdict, state="skip", previous=None, **evidence):
        evidence = json.dumps({"price": 44050, **evidence})
        view = {"symbol": "AAA", "verdict": verdict, "evidence": evidence}
        signal = {"verdict": state, "evidence": json.dumps({"previous": previous})}
        return describe({"value": view, "technical": technical, "signal": signal})

    values = {"value_low": 44245, "value_base": 53351, "value_high": 68928}
    assert line("neutral", margin=0.1743, **values) == (
        "• AAA 44.050: giá trị 53.351 (44.245–68.928), rẻ hơn 17%. Xu hướng gãy, -26% so với MA200"
    )
    moved = line("neutral", state="expensive", previous="watch", margin=-0.05, **values)
    assert moved.startswith("• AAA 44.050 (trước: theo dõi): ")
    assert "(trước" not in line("neutral", previous="skip", margin=0.1, **values)
    assert "đắt hơn 5%" in line("neutral", margin=-0.05, **values)
    assert line("negative", failed=["roe", "bad_debt"]) == "• AAA 44.050: trượt ROE, nợ xấu"
    assert line("negative", failed=["roe"], warnings=["accrued_interest"]).endswith(
        "trượt ROE. ⚠️ lãi dự thu"
    )
    assert line("no_data").startswith("• AAA 44.050: chưa định giá được")


def test_a_state_from_an_older_rule_is_replaced_without_naming_it(world):
    world.store.save_notified({"signal/AAA": "wait", "signal/BBB": "watch"})
    world.run(EVENING)
    assert "• AAA 10.500: " in world.messages[0] and "BBB" not in world.messages[0]


def test_every_state_has_a_name_for_the_reader():
    assert tuple(notify.STATES) == get_args(signals.State)


def test_every_filter_has_a_name_for_the_reader(world):
    world.run(EVENING)
    used = {
        check["name"]
        for view in world.store.views("value", FRIDAY)
        for check in json.loads(view["evidence"])["filters"]
    }
    assert used == set(notify.FILTERS)


def test_long_messages_are_split_between_lines():
    lines = [f"{i} " + "x" * 90 for i in range(100)]
    parts = notify.split("\n".join(lines))
    assert len(parts) == 3 and all(len(part) <= notify.MAX_LENGTH for part in parts)
    assert "\n".join(parts).splitlines() == lines


def test_each_stock_in_a_message_links_to_its_page(world):
    sent = []

    def telegram(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True})

    transport = httpx.MockTransport(telegram)
    world.run(EVENING, send=Telegram("SECRET", "1", transport, "https://site.test/").send)
    text = sent[0]["text"].encode("utf-16-le")  # the units Telegram counts in
    linked = {
        text[2 * e["offset"] : 2 * (e["offset"] + e["length"])].decode("utf-16-le"): e["url"]
        for e in sent[0]["entities"]
    }
    assert linked == {s: f"https://site.test/stocks/{s}" for s in ("AAA", "BBB")}

    Telegram("SECRET", "1", transport).send("• AAA 10.500")
    assert sent[1]["entities"] == []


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
    for name in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "DASHBOARD_URL"):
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
