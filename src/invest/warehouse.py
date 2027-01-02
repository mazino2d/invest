"""The stored data as one DuckDB file, for analysis on a laptop.

`pull` copies the bucket one way and builds the database from the copy, so nothing done
here can reach the bucket. Descriptions are in Vietnamese because their only reader is.
"""

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from invest.core import Config, DataError, read_env_file
from invest.ingest import fundamentals
from invest.ingest.vndirect import VndirectClient, VndirectError

CONFIG_FILE = Path.home() / ".config" / "invest" / "warehouse.env"
BUCKET, ACCOUNT = "DATA_BUCKET", "GCLOUD_ACCOUNT"

DATABASE, GUIDE, FILES, LINES = "invest.duckdb", "TABLES.md", "files", "lines.json"

# What each table holds, and each of its columns.
TABLES: dict[str, tuple[str, dict[str, str]]] = {
    "stocks": (
        "Mỗi mã đang trong VN30 một dòng: trạng thái và định giá mới nhất. Nên xem đầu tiên",
        {
            "symbol": "Mã cổ phiếu",
            "form": "bank (ngân hàng), company (doanh nghiệp) hoặc other (chưa định giá)",
            "date": "Ngày của giá mới nhất",
            "close": "Giá đóng cửa, đồng",
            "state": "act: xem kỹ ngay, watch: theo dõi, expensive: đã đắt, failed: trượt tiêu "
            "chí, no_data: chưa đủ dữ liệu. Trống nếu chưa chấm theo quy tắc hiện tại",
            "state_date": "Ngày của trạng thái",
            "value_low": "Giá trị một cổ phiếu theo kịch bản thận trọng, đồng",
            "value_base": "Giá trị một cổ phiếu theo kịch bản cơ sở, đồng",
            "value_high": "Giá trị một cổ phiếu theo kịch bản lạc quan, đồng",
            "margin": "Rẻ hơn giá trị cơ sở bao nhiêu: 0.3 là rẻ hơn 30%, số âm là đắt hơn",
            "trend": "positive: trên MA200, negative: dưới MA200. Chỉ để tham khảo",
            "report": "Quý báo cáo mới nhất đã dùng để định giá",
        },
    ),
    "prices": (
        "Giá theo ngày, từ 2017",
        {
            "symbol": "Mã cổ phiếu",
            "kind": "Loại tài sản",
            "currency": "Đơn vị tiền",
            "date": "Ngày giao dịch",
            "close": "Giá đóng cửa đúng như đã giao dịch, đồng",
            "adj_open": "Giá mở cửa đã điều chỉnh cổ tức và chia tách, đồng",
            "adj_high": "Giá cao nhất đã điều chỉnh, đồng",
            "adj_low": "Giá thấp nhất đã điều chỉnh, đồng",
            "adj_close": "Giá đóng cửa đã điều chỉnh, đồng. Dùng cột này để tính lãi lỗ",
            "volume": "Khối lượng khớp lệnh, cổ phiếu",
            "source": "Nguồn",
            "fetched_at": "Lúc tải",
        },
    ),
    "reports": (
        "Báo cáo tài chính, số mới nhất của mỗi dòng. Ngân hàng và doanh nghiệp có dòng khác nhau",
        {
            "symbol": "Mã cổ phiếu",
            "form": "bank, company hoặc other",
            "period": "annual (cả năm) hoặc quarter (riêng quý đó)",
            "period_end": "Ngày cuối kỳ",
            "statement": "balance (cân đối), income (kết quả), cash_flow (lưu chuyển tiền)",
            "item": "Mã dòng của VNDIRECT",
            "name": "Tên dòng. Trống ở vài dòng mà VNDIRECT không đặt tên",
            "name_en": "Tên dòng bằng tiếng Anh",
            "value": "Giá trị, đồng",
            "entered_on": "Ngày VNDIRECT nhập số, gần với ngày công bố từ 2020 trở đi",
            "seen_at": "Lúc hệ thống thấy số này lần đầu",
        },
    ),
    "report_versions": (
        "Mọi phiên bản của từng số trong báo cáo, để biết số nào đã bị sửa",
        {
            "symbol": "Mã cổ phiếu",
            "form": "bank, company hoặc other",
            "period": "annual hoặc quarter",
            "period_end": "Ngày cuối kỳ",
            "statement": "Tên báo cáo như lúc lưu. Form other lưu bằng mã số",
            "item": "Mã dòng của VNDIRECT",
            "value": "Giá trị, đồng",
            "entered_on": "Ngày VNDIRECT nhập số",
            "seen_at": "Lúc hệ thống thấy số này lần đầu",
            "source": "Nguồn",
        },
    ),
    "ratios": (
        "Chỉ số do VNDIRECT tính, khoảng 6 năm gần nhất",
        {
            "symbol": "Mã cổ phiếu",
            "ratio": "price_to_book (P/B), price_to_earnings (P/E), shares (số cổ phiếu). Ngân "
            "hàng có thêm bad_debt (nợ xấu), bad_debt_coverage (bao phủ nợ xấu), "
            "interest_margin (NIM)",
            "date": "Ngày của chỉ số",
            "value": "Giá trị. Tỷ lệ ghi dạng thập phân: 0.01 là 1%",
            "source": "Nguồn",
            "fetched_at": "Lúc tải",
        },
    ),
    "views": (
        "Nhận định của từng góc phân tích theo ngày, không bao giờ bị sửa",
        {
            "symbol": "Mã cổ phiếu",
            "date": "Ngày của giá đã dùng",
            "lens": "value (giá trị), technical (MA200) hoặc signal (trạng thái chung)",
            "verdict": "positive, neutral, negative, no_data. Riêng signal: như stocks.state",
            "reason": "Lý do, bằng tiếng Anh",
            "evidence": "Các số đã dùng, dạng JSON. Lấy một số: evidence->>'$.value_base'",
            "rule_version": "Phiên bản quy tắc. Không so các phiên bản khác nhau với nhau",
            "created_at": "Lúc chấm",
        },
    ),
    "index_members": (
        "Thành viên VN30 mỗi lần danh sách đổi, từ khi hệ thống chạy",
        {"since": "Danh sách có từ ngày này", "symbol": "Mã cổ phiếu"},
    ),
}

NOTES = """\
## Cần nhớ

- Mọi số tiền tính bằng đồng, không phải nghìn hay tỷ đồng.
- So giá giữa các ngày thì dùng `adj_close`, so với giá trị hôm nay thì dùng `close`.
- Chỉ có mã từng ở trong VN30 từ khi hệ thống chạy, nên kiểm định trên quá khứ sẽ bị lệch.
- Mã có form `other` không có số theo quý.
- FPT thôi hợp nhất toàn bộ FPT Telecom từ 01/01/2026, nên quý trước và sau mốc này không so
  trực tiếp được.

## Ví dụ

```sql
-- Mã nào đang rẻ nhất so với giá trị?
select symbol, state, close, value_base, margin from stocks order by margin desc nulls last;

-- Lợi nhuận sau thuế từng quý của một mã, tỷ đồng
select period_end, value / 1e9 as profit from reports
where symbol = 'FPT' and period = 'quarter' and statement = 'income' and item = 23003
order by period_end;

-- Một mã có những dòng báo cáo nào?
select distinct statement, item, name from reports where symbol = 'VCB' order by all;
```
"""


def pull(client: VndirectClient, config: Config, out: Path) -> dict[str, int]:
    """Copy the bucket to `out`, build the database there and return its rows per table."""
    values = read_env_file(CONFIG_FILE)
    bucket, account = (os.environ.get(name) or values.get(name) for name in (BUCKET, ACCOUNT))
    if not bucket:
        raise DataError(f"set {BUCKET}, in the environment or in {CONFIG_FILE}")
    copy_bucket(bucket, account, out / FILES)
    save_lines(client, out / LINES)
    return build(config, out)


def copy_bucket(
    bucket: str, account: str | None, target: Path, run: Callable = subprocess.run
) -> None:
    target.mkdir(parents=True, exist_ok=True)
    command = ["gcloud", "storage", "rsync", f"gs://{bucket.removeprefix('gs://')}", str(target)]
    command += ["--recursive", "--checksums-only", "--no-user-output-enabled"]
    if account:
        command.append(f"--account={account}")
    # gcloud breaks on the newest Python versions, and this one is known to work.
    settings = {"CLOUDSDK_PYTHON": sys.executable, "PYTHONWARNINGS": "ignore"}
    try:
        done = run(command, env=settings | dict(os.environ))
    except FileNotFoundError:
        raise DataError("gcloud is not installed") from None
    if done.returncode:
        raise DataError("gcloud could not copy the bucket, see its message above")


def save_lines(client: VndirectClient, path: Path) -> None:
    """The names of the report lines. They hardly change, so an old copy will do."""
    try:
        path.write_text(json.dumps(fundamentals.fetch_lines(client), ensure_ascii=False))
    except VndirectError as error:
        if not path.exists():
            raise DataError(f"names of the report lines: {error}") from error


def build(config: Config, out: Path) -> dict[str, int]:
    """Write the database and its guide from the files in `out`."""
    try:
        import duckdb
    except ImportError:
        raise DataError("DuckDB is missing: pip install -e '.[warehouse]'") from None

    temporary = out / f".{DATABASE}.tmp"
    temporary.unlink(missing_ok=True)
    try:
        with duckdb.connect(str(temporary)) as database:
            database.execute(_tables(config, out))
            for table, (about, columns) in TABLES.items():
                database.execute(f"comment on table {table} is {_text(about)}")
                for column, meaning in columns.items():
                    database.execute(f"comment on column {table}.{column} is {_text(meaning)}")
            counts = {
                table: database.execute(f"select count(*) from {table}").fetchone()[0]
                for table in TABLES
            }
    except duckdb.Error as error:
        temporary.unlink(missing_ok=True)
        raise DataError(f"cannot build the database: {error}") from error
    os.replace(temporary, out / DATABASE)
    (out / GUIDE).write_text(guide())
    return counts


def guide() -> str:
    """Every table and column, for a person or an assistant who has not seen the data."""
    parts = [f"# Kho dữ liệu invest\n\nMở `{DATABASE}` bằng DuckDB. File này do `invest pull` tạo."]
    for table, (about, columns) in TABLES.items():
        rows = "\n".join(f"| `{name}` | {meaning} |" for name, meaning in columns.items())
        parts.append(f"## {table}\n\n{about}.\n\n| Cột | Ý nghĩa |\n| --- | --- |\n{rows}")
    return "\n\n".join([*parts, NOTES])


def _tables(config: Config, out: Path) -> str:
    files = out / FILES

    def parquet(pattern: str) -> str:
        return f"read_parquet({_text(files / pattern)})"

    def latest(lens: str, version: int) -> str:
        """The last view of each stock. Views made by older rules are not comparable."""
        return f"""(
            select * from views where lens = '{lens}' and rule_version = {version}
            qualify row_number() over (partition by symbol order by date desc) = 1)"""

    brokers = " ".join(
        f"when {_text(name)} then {_text(kind)}"
        for name, kind in fundamentals.BROKER_STATEMENTS.items()
    )
    return f"""
    create table prices as select * from {parquet("prices/*.parquet")} order by symbol, date;
    create table ratios as
        select * from {parquet("ratios/*.parquet")} order by symbol, ratio, date;
    create table views as
        select * from {parquet("views/*/*.parquet")} order by date, lens, symbol;
    create table report_versions as
        select * from {parquet("statements/*.parquet")}
        order by symbol, period, period_end, statement, item, seen_at;
    create table index_members as
        select "from"::date as since, unnest(members) as symbol
        from read_json({_text(files / "index.json")}) order by all;

    create table reports as
        select v.symbol, v.form, v.period, v.period_end,
            case v.statement {brokers} else v.statement end as statement,
            v.item, l.name, l.name_en, v.value, v.entered_on, v.seen_at
        from (
            select * from report_versions qualify row_number() over (
                partition by symbol, period, period_end, statement, item order by seen_at desc
            ) = 1
        ) v
        left join read_json({_text(out / LINES)}) l using (form, statement, item)
        order by v.symbol, v.period, v.period_end, statement, v.item;

    create table stocks as
        select m.symbol, f.form, p.date, p.close, s.verdict as state, s.date as state_date,
            (v.evidence->>'$.value_low')::double as value_low,
            (v.evidence->>'$.value_base')::double as value_base,
            (v.evidence->>'$.value_high')::double as value_high,
            (v.evidence->>'$.margin')::double as margin,
            t.verdict as trend,
            (v.evidence->>'$.report')::date as report
        from index_members m
        left join (select symbol, any_value(form) as form from report_versions group by all) f
            using (symbol)
        left join (
            select * from prices
            qualify row_number() over (partition by symbol order by date desc) = 1
        ) p using (symbol)
        left join {latest("signal", config.signal.version)} s using (symbol)
        left join {latest("value", config.value.version)} v using (symbol)
        left join {latest("technical", config.technical.version)} t using (symbol)
        where m.since = (select max(since) from index_members)
        order by m.symbol;
    """


def _text(value: object) -> str:
    return "'" + str(value).replace("'", "''") + "'"
