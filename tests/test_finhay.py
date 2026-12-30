import httpx
import pytest

from invest.ingest.finhay import FinhayClient, FinhayError


def make_client(handler, sleeps=None):
    sleep = sleeps.append if sleeps is not None else lambda _: None
    return FinhayClient("test-key", httpx.MockTransport(handler), sleep)


def ok(data):
    return httpx.Response(200, json={"error_code": "0", "message": "ok", "data": data})


def test_reads_every_page_and_sends_the_key():
    def handler(request):
        assert request.headers["X-FH-APIKEY"] == "test-key"
        page = int(request.url.params["page"])
        count = {1: 5, 2: 2}[page]
        return ok([{"year": 2000 - 10 * page - i, "x": 1} for i in range(count)])

    assert len(make_client(handler).statements("AAA", "cash-flow", "annual")) == 7


def test_stops_when_the_server_ignores_the_page_number():
    client = make_client(lambda _: ok([{"year": 2000 - i} for i in range(5)]))
    with pytest.raises(FinhayError, match="repeats rows"):
        client.statements("AAA", "cash-flow", "annual")


def test_waits_as_long_as_the_rate_limit_message_says():
    limited = {"error_code": "RATE_LIMIT_EXCEEDED", "message": "Retry after 7 seconds."}
    answers = [httpx.Response(429, json=limited), ok([])]
    sleeps = []
    assert make_client(lambda _: answers.pop(0), sleeps).ratios("AAA", "annual") == []
    assert len(sleeps) == 1 and 7 < sleeps[0] < 8


@pytest.mark.parametrize(
    ("status", "code"), [(401, "AUTH_KEY_EXPIRED"), (429, "AUTH_KEY_COOLDOWN")]
)
def test_does_not_retry_key_errors(status, code):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(status, json={"error_code": code, "message": "no"})

    with pytest.raises(FinhayError) as caught:
        make_client(handler).ratios("AAA", "annual")
    assert caught.value.code == code
    assert len(calls) == 1


def test_gives_up_on_server_errors_that_are_not_json():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(502, text="<html>")

    with pytest.raises(FinhayError, match="HTTP_502"):
        make_client(handler).ratios("AAA", "annual")
    assert len(calls) == 4


def test_ping_accepts_a_refusal_but_not_a_block():
    refused = {"error_code": "AUTH_MISSING", "message": "Missing"}
    make_client(lambda _: httpx.Response(401, json=refused)).ping()
    with pytest.raises(FinhayError, match="HTTP_403"):
        make_client(lambda _: httpx.Response(403, text="blocked")).ping()
