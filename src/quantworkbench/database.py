"""数据库建表与访问。

只用 sqlite3。表结构按 LQRW_IMPLEMENTATION_SPEC.md 第 4.2 节。
价格与金额用 TEXT 存十进制字符串，避免浮点误差（spec 第 4.2 节要求明确数值表示方式）。

连接生命周期（本项目规矩，P2a 教训）：业务代码一律用 session() 上下文管理器，
禁止裸 connect 不关。session 语义：yield → commit；异常 → rollback + raise；
finally → close。connect() 只作为 session 的内部实现保留。
"""
import os
import re
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import date as _date
from decimal import Decimal

from . import config

SCHEMA_VERSION = 2

# daily_bars 唯一键（12-03 用户裁决）：三字段键，支持多数据源/复权口径/版本并存比较。
BARS_UNIQUE_COLS = ("dataset_id", "instrument_id", "trade_date")

# 价格、金额统一存十进制字符串，精度由调用方保证
DECIMAL_FIELDS = (
    "open", "high", "low", "close", "adjusted_close",
)

DDL = """
CREATE TABLE IF NOT EXISTS schema_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS instruments (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol     TEXT NOT NULL UNIQUE,
    name       TEXT,
    asset_type TEXT NOT NULL DEFAULT 'equity',
    market     TEXT,
    currency   TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS datasets (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset_name     TEXT NOT NULL,
    source_name      TEXT NOT NULL,
    source_reference TEXT,
    source_file      TEXT,
    frequency        TEXT NOT NULL DEFAULT '1d',
    adjustment_basis TEXT NOT NULL DEFAULT 'unknown',
    start_date       TEXT,
    end_date         TEXT,
    row_count        INTEGER NOT NULL DEFAULT 0,
    imported_at      TEXT NOT NULL,
    checksum         TEXT
);

CREATE TABLE IF NOT EXISTS daily_bars (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    instrument_id  INTEGER NOT NULL REFERENCES instruments(id),
    trade_date     TEXT NOT NULL,
    open           TEXT NOT NULL,
    high           TEXT NOT NULL,
    low            TEXT NOT NULL,
    close          TEXT NOT NULL,
    volume         TEXT NOT NULL,
    adjusted_close TEXT,
    dataset_id     INTEGER NOT NULL REFERENCES datasets(id),
    UNIQUE (dataset_id, instrument_id, trade_date)
);

CREATE TABLE IF NOT EXISTS backtest_runs (
    run_id          TEXT PRIMARY KEY,
    strategy_name   TEXT NOT NULL,
    strategy_version TEXT NOT NULL,
    dataset_id      INTEGER REFERENCES datasets(id),
    start_date      TEXT,
    end_date        TEXT,
    initial_cash    TEXT NOT NULL,
    commission_rate TEXT NOT NULL,
    slippage_rate   TEXT NOT NULL,
    position_limit  TEXT NOT NULL,
    config_json     TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'created',
    result_checksum TEXT
);

CREATE TABLE IF NOT EXISTS orders_simulated (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id             TEXT NOT NULL REFERENCES backtest_runs(run_id),
    trade_date         TEXT NOT NULL,
    symbol             TEXT NOT NULL,
    side               TEXT NOT NULL,
    requested_quantity TEXT NOT NULL,
    filled_quantity    TEXT NOT NULL,
    reference_price    TEXT NOT NULL,
    fill_price         TEXT,
    commission         TEXT,
    slippage_cost      TEXT,
    status             TEXT NOT NULL,
    reject_reason      TEXT
);

CREATE TABLE IF NOT EXISTS portfolio_snapshots (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id           TEXT NOT NULL REFERENCES backtest_runs(run_id),
    trade_date       TEXT NOT NULL,
    cash             TEXT NOT NULL,
    market_value     TEXT NOT NULL,
    total_equity     TEXT NOT NULL,
    daily_return     TEXT,
    position_quantity TEXT NOT NULL DEFAULT '0',
    UNIQUE (run_id, trade_date)
);

CREATE TABLE IF NOT EXISTS metrics (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id       TEXT NOT NULL REFERENCES backtest_runs(run_id),
    metric_name  TEXT NOT NULL,
    metric_value TEXT,
    metric_status TEXT NOT NULL DEFAULT 'ok',
    note         TEXT,
    UNIQUE (run_id, metric_name)
);

CREATE TABLE IF NOT EXISTS quality_issues (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset_id INTEGER NOT NULL REFERENCES datasets(id),
    symbol      TEXT,
    trade_date  TEXT,
    issue_type  TEXT NOT NULL,
    severity    TEXT NOT NULL,
    description TEXT NOT NULL,
    row_ref     TEXT,
    detected_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_bars_dataset_date ON daily_bars(dataset_id, trade_date);
CREATE INDEX IF NOT EXISTS idx_bars_instrument_date ON daily_bars(instrument_id, trade_date);
CREATE INDEX IF NOT EXISTS idx_issues_dataset ON quality_issues(dataset_id);
CREATE INDEX IF NOT EXISTS idx_orders_run ON orders_simulated(run_id);
CREATE INDEX IF NOT EXISTS idx_snapshots_run ON portfolio_snapshots(run_id);
"""


def connect(db_path=None):
    """打开数据库连接。仅供 session() 内部使用；业务代码禁止裸用。
    父目录不存在会先建。"""
    path = db_path or config.DB_PATH
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def session(db_path=None):
    """统一连接生命周期（P2a 教训）：yield → commit；异常 → rollback + raise；
    finally → close。业务代码一律 `with database.session(path) as conn:`。"""
    conn = connect(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _bars_unique_cols(conn):
    """读当前 daily_bars 的 UNIQUE 列集合；表不存在返回 None。"""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='daily_bars'").fetchone()
    if not row or not row[0]:
        return None
    m = re.search(r"UNIQUE\s*\(([^)]*)\)", row[0], re.IGNORECASE)
    if not m:
        return None
    return tuple(c.strip().lower() for c in m.group(1).split(","))


def _needs_bars_rebuild(conn):
    """唯一键不是规范三字段 (dataset_id, instrument_id, trade_date) 就要重建。
    覆盖两种历史形态：三字段旧顺序、以及上轮误收敛的两字段键。"""
    cols = _bars_unique_cols(conn)
    return cols is not None and cols != BARS_UNIQUE_COLS


def backup_database(db_path):
    """迁移前备份。目标名 <db>.bak-YYYYMMDD；已存在则不覆盖（保护更早的备份）。"""
    target = db_path + ".bak-" + _date.today().strftime("%Y%m%d")
    if not os.path.exists(target):
        shutil.copy2(db_path, target)
    return target


def _rebuild_daily_bars(conn):
    """重建 daily_bars 为三字段唯一键。放宽约束不丢行（INSERT 全量照搬）；
    仅当存在同 (dataset_id, instrument_id, trade_date) 重复（理论不可能）才跳过多余行。"""
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        conn.execute(
            "CREATE TABLE daily_bars_migrated ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT,"
            "instrument_id INTEGER NOT NULL REFERENCES instruments(id),"
            "trade_date TEXT NOT NULL,"
            "open TEXT NOT NULL, high TEXT NOT NULL, low TEXT NOT NULL,"
            "close TEXT NOT NULL, volume TEXT NOT NULL,"
            "adjusted_close TEXT,"
            "dataset_id INTEGER NOT NULL REFERENCES datasets(id),"
            "UNIQUE (dataset_id, instrument_id, trade_date))")
        conn.execute(
            "INSERT OR IGNORE INTO daily_bars_migrated"
            "(id, instrument_id, trade_date, open, high, low, close, volume,"
            " adjusted_close, dataset_id)"
            " SELECT id, instrument_id, trade_date, open, high, low, close, volume,"
            " adjusted_close, dataset_id FROM daily_bars ORDER BY id")
        conn.execute("DROP TABLE daily_bars")
        conn.execute("ALTER TABLE daily_bars_migrated RENAME TO daily_bars")
        # 旧索引随 DROP 消失，重建
        conn.execute("CREATE INDEX IF NOT EXISTS idx_bars_dataset_date"
                     " ON daily_bars(dataset_id, trade_date)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_bars_instrument_date"
                     " ON daily_bars(instrument_id, trade_date)")
    finally:
        conn.execute("PRAGMA foreign_keys = ON")


def _migrate(conn, needs_rebuild=None):
    """老库升级（幂等）：
    1. datasets 缺 source_file 列 → ALTER 补列。
    2. daily_bars 唯一键非三字段规范 → 重建为 (dataset_id, instrument_id, trade_date)。
    重建前先由 init_db 完成文件备份。
    """
    cols = [r[1] for r in conn.execute("PRAGMA table_info(datasets)")]
    if cols and "source_file" not in cols:
        conn.execute("ALTER TABLE datasets ADD COLUMN source_file TEXT")

    if needs_rebuild is None:
        needs_rebuild = _needs_bars_rebuild(conn)
    if needs_rebuild:
        _rebuild_daily_bars(conn)


def init_db(db_path=None):
    """建表 + 迁移。可重复执行，不清空已有数据。

    唯一键迁移属破坏性结构变更：重建 daily_bars 前先把库文件备份为
    <db>.bak-YYYYMMDD（已存在则不覆盖）。

    返回 dict：{schema_version, tables, already_initialized, migrated, backup_file}
    """
    resolved = db_path or config.DB_PATH
    with session(resolved) as conn:
        existing = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='schema_meta'"
        ).fetchone()
        already = existing is not None
        needs_rebuild = _needs_bars_rebuild(conn)
        backup_file = None
        if needs_rebuild and os.path.exists(resolved):
            backup_file = backup_database(resolved)
        conn.executescript(DDL)
        _migrate(conn, needs_rebuild=needs_rebuild)
        conn.execute(
            "INSERT OR REPLACE INTO schema_meta(key, value) VALUES('schema_version', ?)",
            (str(SCHEMA_VERSION),),
        )
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )]
        return {
            "schema_version": SCHEMA_VERSION,
            "tables": tables,
            "already_initialized": already,
            "migrated": needs_rebuild,
            "backup_file": backup_file,
        }


def to_dec_text(value):
    """把数值转成十进制字符串存库。"""
    if value is None:
        return None
    return str(Decimal(str(value)))


def table_counts(db_path=None):
    """各表行数，用于体检和演示。"""
    with session(db_path) as conn:
        out = {}
        for t in ("instruments", "datasets", "daily_bars", "backtest_runs",
                  "orders_simulated", "portfolio_snapshots", "metrics",
                  "quality_issues"):
            out[t] = conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        return out
