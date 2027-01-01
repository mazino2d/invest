from datetime import date, timedelta

import httpx
import pytest

from invest import cli, probe
from invest.ingest.vndirect import VndirectClient

TODAY = date(2026, 1, 5)
SECRET_FIGURE = 987654.25
QUARTER_ENDS = [
    f"{year}-{end}" for year in range(2020, 2026) for end in ("03-31", "06-30", "09-30", "12-31")
][:-1]
YEAR_ENDS = [f"{year}-12-31" for year in range(2020, 2025)]


def bars(count, skip=()):
    price = {"close": SECRET_FIGURE, "adClose": SECRET_FIGURE, "basicPrice": SECRET_FIGURE}
    days = [(i, TODAY - timedelta(days=i)) for i in reversed(range(count))]
    return [{"date": str(day), **price} for i, day in days if i not in skip]


def server(request):
    """A made-up source that has everything."""
    query = request.url.query.decode()
    if "stock_prices" in request.url.path:
        rows = bars(1300)
    elif "ratios" in request.url.path:
        rows = [{"reportDate": day, "value": SECRET_FIGURE} for day in QUARTER_ENDS]
    else:
        base = 100 if "code:VCB" in query else 0
        rows = [
            {"fiscalDate": day, "modelType": float(base + kind), "numericValue": SECRET_FIGURE}
            for day in (YEAR_ENDS if "ANNUAL" in query else QUARTER_ENDS)
            for kind in (1, 2, 3)
        ]
    return httpx.Response(200, json={"data": rows, "totalElements": len(rows)})


def test_price_check_finds_short_stale_and_broken_history():
    assert probe.check_prices("AAA", bars(1300), TODAY).ok
    assert not probe.check_prices("AAA", [], TODAY).ok
    assert not probe.check_prices("AAA", bars(100), TODAY).ok
    assert not probe.check_prices("AAA", bars(1300, skip=range(500, 530)), TODAY).ok
    assert not probe.check_prices("AAA", bars(1300), TODAY + timedelta(days=60)).ok


@pytest.mark.parametrize(("adjusted", "ok"), [(50, True), (100, False)])
def test_adjustment_check_follows_a_two_for_one_split(adjusted, ok):
    before = {"close": 100, "adClose": adjusted, "basicPrice": 100}
    after = {"close": 51, "adClose": 51, "basicPrice": 50}
    check = probe.check_adjustment("AAA", [before, after])
    assert check.ok is ok
    assert check.detail.startswith("1 corporate actions")


def test_adjustment_check_tolerates_a_slightly_wrong_reference_price():
    before = {"close": 106.7, "adClose": 106.7, "basicPrice": 106}
    after = {"close": 104.9, "adClose": 104.9, "basicPrice": 104.9}
    check = probe.check_adjustment("AAA", [before, after])
    assert check.ok
    assert check.detail.endswith("1 small differences")


def test_statement_check_finds_missing_and_stale_periods():
    def rows(days, value=1):
        return [
            {"fiscalDate": day, "modelType": kind, "numericValue": value}
            for day in days
            for kind in (1, 2, 3)
        ]

    def passes(rows, today=TODAY):
        return all(c.ok for c in probe.check_statements("AAA", rows, "ANNUAL", today))

    assert passes(rows(YEAR_ENDS))
    assert not passes(rows(YEAR_ENDS[1:]))
    assert not passes(rows(YEAR_ENDS, value=None))
    assert not passes(rows(YEAR_ENDS), today=date(2026, 12, 31))


def test_run_passes_prints_no_figures_and_saves_raw_data(tmp_path):
    client = VndirectClient(httpx.MockTransport(server), lambda _: None)
    checks = probe.run(client, TODAY, tmp_path / "raw")
    assert len(checks) == 3 * (2 + 6) + 3
    assert all(check.ok for check in checks)
    assert not any("987654" in check.detail for check in checks)
    assert (tmp_path / "raw" / "VCB-bad-debt.json").exists()


def test_run_reports_every_failure_instead_of_stopping():
    client = VndirectClient(httpx.MockTransport(lambda _: httpx.Response(403)), lambda _: None)
    checks = probe.run(client, TODAY)
    assert len(checks) == 3 * 3 + 3
    assert not any(check.ok for check in checks)


def test_refuses_to_save_inside_a_git_repo(tmp_path, capsys):
    (tmp_path / ".git").mkdir()
    with pytest.raises(SystemExit):
        cli.main(["probe", "--save", str(tmp_path / "data")])
    assert "outside a git repo" in capsys.readouterr().err
