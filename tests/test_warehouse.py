import json
import subprocess
from datetime import UTC, datetime

import duckdb
import httpx
import pytest
from conftest import CONFIG, bars

from invest import warehouse
from invest.core import DataError
from invest.ingest.vndirect import VndirectClient
from invest.store import Store

EVENING = datetime(2026, 1, 9, 11, 37, tzinfo=UTC)  # 18:37 in Vietnam
NAMES = [
    {"modelType": 2.0, "itemCode": 23003.0, "itemVnName": "Lãi sau thuế", "itemEnName": "Profit"},
    {"modelType": 90.0, "itemCode": 1.0, "itemVnName": "Phí", "itemEnName": "Fees"},
]


def source(*answers):
    """A source that gives these answers in turn."""
    left = list(answers)
    return VndirectClient(httpx.MockTransport(lambda _: left.pop(0)), lambda _: None)


def names():
    return httpx.Response(200, json={"data": NAMES, "totalElements": len(NAMES)})


@pytest.fixture
def query(world, tmp_path):
    """Build the database from the world's store and ask it something."""
    out = tmp_path / "it's here"  # a quote in the path must not break the SQL
    world.store = Store(out / warehouse.FILES)

    def ask(sql):
        warehouse.save_lines(source(names()), out / warehouse.LINES)
        warehouse.build(CONFIG, out)
        with duckdb.connect(str(out / warehouse.DATABASE), read_only=True) as database:
            return database.execute(sql).fetchall()

    return ask


def test_stocks_show_the_latest_state(world, query):
    world.market["AAA"] = bars(7, 7, 7, 7)
    world.run(EVENING)
    sql = "select symbol, form, close, state, margin > 0.3, trend is not null from stocks"
    assert query(sql)[0] == ("AAA", "bank", 7000, "act", True, True)
    assert len(query(sql)) == 2


def test_states_from_older_rules_are_left_out(world, query):
    world.run(EVENING)
    for symbol in world.members:
        view = world.store.views("signal", EVENING.date())[0]
        world.store._views_path("signal", EVENING.date()).unlink()
        world.store.save_view({**view, "symbol": symbol, "rule_version": 0})
    assert query("select distinct state from stocks") == [(None,)]


def test_reports_have_names_and_only_the_latest_figures(world, query):
    world.run(EVENING)
    rows = world.store.statements("BBB")
    old = next(r for r in rows if r["item"] == 23003 and r["period"] == "annual")
    fixed = {**old, "value": 1.0, "seen_at": datetime(2026, 2, 1, tzinfo=UTC)}
    world.store.save_statements("BBB", [*rows, fixed])
    where = f"symbol = 'BBB' and item = 23003 and period_end = '{old['period_end']}'"
    where += " and period = 'annual'"
    assert query(f"select name, statement, value from reports where {where}") == [
        ("Lãi sau thuế", "income", 1.0)
    ]
    assert query(f"select count(*) from report_versions where {where}") == [(2,)]


def test_broker_statements_get_their_names(world, query):
    world.run(EVENING)
    row = world.store.statements("BBB")[0]
    world.store.save_statements("BBB", [{**row, "form": "other", "statement": "90.0", "item": 1}])
    assert query("select statement, name from reports where symbol = 'BBB'") == [("income", "Phí")]


def test_every_table_and_column_is_described(world, query):
    world.run(EVENING)
    missing = "select table_name from duckdb_tables() where comment is null"
    missing += " union all select table_name || '.' || column_name from duckdb_columns()"
    assert query(missing + " where not internal and comment is null") == []
    assert all(table in warehouse.guide() for table in warehouse.TABLES)


def test_examples_in_the_guide_work(world, query):
    world.run(EVENING)
    examples = warehouse.NOTES.split("```sql\n")[1].split("```")[0].split(";")
    for example in filter(str.strip, examples):
        query(example)


def test_known_line_names_survive_a_source_that_is_down(tmp_path):
    path = tmp_path / warehouse.LINES
    refused = httpx.Response(403)
    with pytest.raises(DataError):
        warehouse.save_lines(source(refused), path)
    warehouse.save_lines(source(names()), path)
    warehouse.save_lines(source(refused), path)
    assert json.loads(path.read_text())[0]["name"] == "Lãi sau thuế"


def test_copies_the_bucket_one_way(tmp_path):
    commands = []

    def gcloud(command, env):
        commands.append(command)
        return subprocess.CompletedProcess(command, len(commands) - 1)

    warehouse.copy_bucket("bucket", "me", tmp_path, gcloud)
    assert commands[0][3:5] == ["gs://bucket", str(tmp_path)]
    assert "--account=me" in commands[0]
    with pytest.raises(DataError):  # the second call fails
        warehouse.copy_bucket("bucket", None, tmp_path, gcloud)


def test_a_failed_build_keeps_the_old_database(world, query, tmp_path):
    world.run(EVENING)
    query("select 1")
    out = world.store.root.parent
    before = (out / warehouse.DATABASE).read_bytes()
    (world.store.root / "prices" / "AAA.parquet").write_bytes(b"broken")
    with pytest.raises(DataError):
        warehouse.build(CONFIG, out)
    assert (out / warehouse.DATABASE).read_bytes() == before
    assert not list(out.glob(".*.tmp"))
