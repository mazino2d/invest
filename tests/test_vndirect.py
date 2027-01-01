from datetime import date

import httpx
import pytest

from invest.ingest.vndirect import VndirectClient, VndirectError

SINCE = date(2020, 1, 1)


def make_client(handler, sleeps=None):
    sleep = sleeps.append if sleeps is not None else lambda _: None
    return VndirectClient(httpx.MockTransport(handler), sleep)


def ok(rows, total=None):
    total = len(rows) if total is None else total
    return httpx.Response(200, json={"data": rows, "totalElements": total})


def test_sends_the_filter_and_sorts_oldest_first():
    def handler(request):
        assert b"q=code:AAA~date:gte:2020-01-01&" in request.url.query
        return ok([{"date": "2020-01-03"}, {"date": "2020-01-02"}])

    rows = make_client(handler).prices("AAA", SINCE)
    assert [row["date"] for row in rows] == ["2020-01-02", "2020-01-03"]


def test_refuses_a_history_that_was_cut_short():
    client = make_client(lambda _: ok([{"itemCode": 1}], total=2))
    with pytest.raises(VndirectError, match="got 1 of 2 rows"):
        client.statements("AAA", "ANNUAL", SINCE)


def test_retries_when_busy_or_unreachable():
    answers = [httpx.Response(429), httpx.ConnectTimeout("slow"), ok([])]
    sleeps = []

    def handler(_):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    assert make_client(handler, sleeps).ratio("AAA", "X", SINCE) == []
    assert sleeps == [2, 4]


@pytest.mark.parametrize(("status", "calls_expected"), [(403, 1), (502, 4)])
def test_gives_up(status, calls_expected):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(status, text="<html>")

    with pytest.raises(VndirectError, match=f"HTTP {status}"):
        make_client(handler).prices("AAA", SINCE)
    assert len(calls) == calls_expected


@pytest.mark.parametrize("body", ["<html>", "[]", '{"data": null}'])
def test_rejects_unexpected_answers(body):
    with pytest.raises(VndirectError):
        make_client(lambda _: httpx.Response(200, text=body)).prices("AAA", SINCE)
