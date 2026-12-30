from datetime import UTC, datetime, timedelta

import httpx
import pytest

from invest import cli, probe
from invest.config import ConfigError, finhay_api_key
from invest.ingest.finhay import FinhayClient, FinhayError

NOW = datetime(2026, 1, 5, tzinfo=UTC)
SECRET_FIGURE = 987654321


def bars(count, skip=()):
    return [
        {"t": int((NOW - timedelta(days=i)).timestamp()), "c": SECRET_FIGURE}
        for i in range(count)
        if i not in skip
    ]


def server(request):
    """A made-up source that has everything."""
    params = request.url.params
    if request.url.path.endswith("/history"):
        data = {"series": bars(1300)}
    elif params["page"] != "1" and "limit" not in params:
        data = []
    else:
        quarterly = params["period"] == "quarterly"
        size = 5 if "limit" in params else 12 if quarterly else 10
        first = (int(params["page"]) - 1) * size
        rows = range(first, min(first + size, 20 if quarterly else 6))
        data = [
            {
                "year": 2025 - (i // 4 if quarterly else i),
                "quarter": 4 - i % 4 if quarterly else None,
                "nim": SECRET_FIGURE,
                "tyle_noxau": SECRET_FIGURE,
                "baophu_noxau": SECRET_FIGURE,
            }
            for i in rows
        ]
    return httpx.Response(200, json={"error_code": "0", "data": data})


def test_price_check_finds_short_stale_and_broken_history():
    assert probe.check_prices("AAA", bars(1300), NOW).ok
    assert not probe.check_prices("AAA", [], NOW).ok
    assert not probe.check_prices("AAA", bars(100), NOW).ok
    assert not probe.check_prices("AAA", bars(1300, skip=range(500, 530)), NOW).ok
    assert not probe.check_prices("AAA", bars(1300), NOW + timedelta(days=60)).ok


def test_periods_without_figures_do_not_count():
    rows = [{"year": 2025 - i, "x": 1 if i < 4 else None} for i in range(5)]
    assert not probe.check_periods("AAA", "ratios annual", rows, "annual").ok


def test_missing_bank_fields_are_reported():
    rows = [{"year": 2025 - i, "nim": 1} for i in range(5)]
    result = {c.name: c.ok for c in probe.check_bank_fields("AAA", rows, "annual")}
    assert result == {
        "net interest margin annual": True,
        "bad debt annual": False,
        "bad debt coverage annual": False,
    }


def test_run_reports_no_figures_and_saves_raw_data(tmp_path):
    client = FinhayClient("k", httpx.MockTransport(server), lambda _: None)
    checks = probe.run(client, NOW, tmp_path / "raw")
    assert not any(str(SECRET_FIGURE) in check.detail for check in checks)
    assert all(check.ok for check in checks if check.name == "prices")
    assert all(check.ok for check in checks if "statement annual" in check.name)
    assert (tmp_path / "raw" / "VCB-ratios-annual.json").exists()


def test_run_stops_when_the_key_is_refused():
    refused = httpx.Response(401, json={"error_code": "AUTH_KEY_EXPIRED", "message": "old"})
    with pytest.raises(FinhayError, match="AUTH_KEY_EXPIRED"):
        probe.run(FinhayClient("k", httpx.MockTransport(lambda _: refused)), NOW)


def test_refuses_to_save_inside_a_git_repo(tmp_path, capsys):
    (tmp_path / ".git").mkdir()
    assert cli.main(["probe", "--save", str(tmp_path / "data")]) == 1
    assert "outside a git repo" in capsys.readouterr().err


def test_key_comes_from_the_environment_then_the_file(tmp_path, monkeypatch):
    monkeypatch.delenv("FINHAY_API_KEY", raising=False)
    file = tmp_path / "finhay.env"
    with pytest.raises(ConfigError):
        finhay_api_key(file)
    file.write_text('OTHER=1\nexport FINHAY_API_KEY="from-file"\n')
    assert finhay_api_key(file) == "from-file"
    monkeypatch.setenv("FINHAY_API_KEY", "from-env")
    assert finhay_api_key(file) == "from-env"
