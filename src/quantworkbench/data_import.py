"""CSV 导入。

按 LQRW_IMPLEMENTATION_SPEC.md 第 5.1 节：
- 可配置列名映射
- 支持常见日期格式
- 支持 UTF-8 和带 BOM 的 UTF-8
- 对无效数字、空值和格式错误给出明确报告
- 记录原始文件名和文件摘要
- 重复导入不产生重复行情
- 不静默覆盖已有数据

导入分两步：
1. parse_csv —— 只读文件、解析、校验，返回行与问题列表，不碰数据库
2. import_csv —— 调 parse_csv，再写库

这样质量检查能复用 parse 的结果，也不会在解析失败时留下半截数据。
"""
import csv
import hashlib
import os
from datetime import date, datetime

from . import config, database

# 常见日期格式，按顺序试
DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%Y%m%d",
    "%d/%m/%Y",
    "%m/%d/%Y",
)

# 默认列名映射：CSV 表头 → 标准字段
DEFAULT_COLUMN_MAP = {
    "symbol": "symbol",
    "ticker": "symbol",
    "code": "symbol",
    "trade_date": "trade_date",
    "date": "trade_date",
    "datetime": "trade_date",
    "open": "open",
    "o": "open",
    "high": "high",
    "h": "high",
    "low": "low",
    "l": "low",
    "close": "close",
    "c": "close",
    "adj_close": "adjusted_close",
    "adjusted_close": "adjusted_close",
    "volume": "volume",
    "vol": "volume",
    "v": "volume",
}

REQUIRED_FIELDS = ("symbol", "trade_date", "open", "high", "low", "close", "volume")

SEVERITY_ERROR = "error"
SEVERITY_WARNING = "warning"
SEVERITY_INFO = "info"


class ParseIssue:
    """一条解析层的问题。"""

    def __init__(self, issue_type, severity, description, row_ref=None, row=None):
        self.issue_type = issue_type
        self.severity = severity
        self.description = description
        self.row_ref = row_ref
        self.row = row

    def as_dict(self):
        return {
            "issue_type": self.issue_type,
            "severity": self.severity,
            "description": self.description,
            "row_ref": self.row_ref,
        }

    def __repr__(self):
        return f"<ParseIssue {self.issue_type} {self.severity} {self.row_ref}>"


def file_checksum(path):
    """文件 SHA-256，用于追溯。"""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def normalize_date(raw):
    """把原始日期字符串转成 ISO 格式。

    解析不了返回 None，由调用方记 issue。
    """
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    # 去掉可能带的时间部分
    for sep in ("T", " "):
        if sep in text:
            text = text.split(sep)[0]
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def parse_number(raw):
    """把原始价格/数量转成 Decimal 字符串。解析不了返回 None。"""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        from decimal import Decimal, InvalidOperation
        return str(Decimal(text))
    except Exception:
        return None


def _read_with_bom(path):
    """读 CSV，自动处理 BOM。"""
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        fieldnames = reader.fieldnames or []
        rows = list(reader)
    return fieldnames, rows


def detect_column_map(fieldnames, override=None):
    """把 CSV 表头映射到标准字段名。

    返回 {原始表头: 标准字段名}。
    """
    mapping = {}
    used = set()
    for raw in fieldnames:
        key = (raw or "").strip().lower()
        if override and raw in override:
            mapping[raw] = override[raw]
            used.add(override[raw])
            continue
        target = DEFAULT_COLUMN_MAP.get(key)
        if target and target not in used:
            mapping[raw] = target
            used.add(target)
    return mapping


def reverse_map(mapping):
    """{标准字段名: 原始表头名}。

    取值时必须按标准字段名反查原始列——直接用 mapping.get("close") 会取不到，
    因为 mapping 的键是原始表头名。
    """
    return {std: raw for raw, std in mapping.items()}


def parse_csv(path, column_map=None):
    """读 CSV 并解析成标准行 + 问题列表。

    返回 dict:
      rows      解析成功的行，键为标准字段名
      issues    ParseIssue 列表
      columns   表头
      mapping   实际使用的列映射
      checksum  文件摘要
      file_name 文件名
    """
    if not os.path.exists(path):
        raise FileNotFoundError(f"文件不存在: {path}")

    fieldnames, raw_rows = _read_with_bom(path)
    mapping = detect_column_map(fieldnames, column_map)
    # 标准字段名 → 原始列名，取值时按这个反查
    col = reverse_map(mapping)

    issues = []
    missing = [f for f in REQUIRED_FIELDS if f not in col]
    if missing:
        issues.append(ParseIssue(
            "missing_columns", SEVERITY_ERROR,
            f"CSV 缺少必需列: {', '.join(missing)}；实际表头: {', '.join(fieldnames)}",
        ))

    rows = []
    for idx, raw in enumerate(raw_rows, start=2):  # 第 1 行是表头
        row_ref = f"line:{idx}"
        symbol = (raw.get(col.get("symbol", ""), "") or "").strip()
        if not symbol:
            issues.append(ParseIssue("missing_symbol", SEVERITY_ERROR,
                                    "symbol 为空", row_ref, raw))
            continue

        trade_date = normalize_date(raw.get(col.get("trade_date", ""), ""))
        if trade_date is None:
            issues.append(ParseIssue(
                "bad_date", SEVERITY_ERROR,
                f"日期无法解析: {raw.get(col.get('trade_date', ''), '')!r}",
                row_ref, raw))
            continue

        parsed = {"symbol": symbol, "trade_date": trade_date, "_line": idx}
        ok = True
        for field in ("open", "high", "low", "close", "volume"):
            value = parse_number(raw.get(col.get(field, ""), ""))
            if value is None:
                issues.append(ParseIssue(
                    "bad_number", SEVERITY_ERROR,
                    f"{field} 无法解析为数值: {raw.get(col.get(field, ''), '')!r}",
                    row_ref, raw))
                ok = False
            else:
                parsed[field] = value
        adj_col = col.get("adjusted_close")
        adj = raw.get(adj_col, "") if adj_col else ""
        parsed["adjusted_close"] = parse_number(adj) if adj and str(adj).strip() else None
        if ok:
            rows.append(parsed)

    return {
        "rows": rows,
        "issues": issues,
        "columns": fieldnames,
        "mapping": mapping,
        "checksum": file_checksum(path),
        "file_name": os.path.basename(path),
    }


def import_csv(path, source_name=None, source_reference=None,
               dataset_name=None, frequency="1d",
               adjustment_basis="unknown", column_map=None,
               db_path=None, dry_run=False):
    """导入 CSV 到库。

    唯一键 = (dataset_id, instrument_id, trade_date)（12-03 用户裁决，支持多数据源并存）：
    - 同一 dataset（按文件 checksum 复用）重复导入 → 幂等，值相同的行计入 skipped；
    - 同一 dataset 同标的同日期但值不同 → 冲突：保留既有行不覆盖，
      记入 quality_issues(import_value_conflict) 并返回 conflicts 计数；
    - 不同 dataset 的同日行情 → 允许并存（多份数据源/复权口径/版本比较的基础）。
    原始文件名与 sha256 一并落库（source_file / checksum），保证可追溯。
    """
    parsed = parse_csv(path, column_map=column_map)
    rows = parsed["rows"]
    issues = parsed["issues"]

    src = source_name or config.DEFAULT_CONFIG["import"]["default_source_name"]
    ds_name = dataset_name or os.path.splitext(parsed["file_name"])[0]

    if dry_run:
        return {
            "dry_run": True,
            "parsed_rows": len(rows),
            "issues": [i.as_dict() for i in issues],
            "checksum": parsed["checksum"],
        }

    with database.session(db_path) as conn:
        now = datetime.now().isoformat(timespec="seconds")
        src_ref = source_reference or parsed["file_name"]

        # 同 checksum 视为同一份数据：复用已有 dataset_id，重复导入只更新 imported_at，
        # 不产生新数据集、不产生重复行情行。
        existing = conn.execute(
            "SELECT id FROM datasets WHERE checksum = ?", (parsed["checksum"],)).fetchone()
        if existing:
            dataset_id = existing["id"]
            reused = True
            # 老库补记：复用数据集时回填缺失的追溯字段，不覆盖已有值
            conn.execute(
                "UPDATE datasets SET imported_at = ?,"
                " source_file = COALESCE(source_file, ?),"
                " source_reference = COALESCE(source_reference, ?) WHERE id = ?",
                (now, parsed["file_name"], src_ref, dataset_id))
        else:
            cur = conn.execute(
                "INSERT INTO datasets(dataset_name, source_name, source_reference, source_file,"
                " frequency, adjustment_basis, row_count, imported_at, checksum)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (ds_name, src, src_ref, parsed["file_name"], frequency, adjustment_basis,
                 0, now, parsed["checksum"]),
            )
            dataset_id = cur.lastrowid
            reused = False

        instrument_ids = {}
        inserted = 0
        skipped = 0
        conflicts = 0
        conflict_rows = []
        for row in rows:
            symbol = row["symbol"]
            if symbol not in instrument_ids:
                # 先查后插：INSERT OR IGNORE 未插入时 lastrowid 是上一条的 id，
                # 直接用 lastrowid 会拿到错误的 instrument_id 并触发外键失败。
                found = conn.execute(
                    "SELECT id FROM instruments WHERE symbol = ?", (symbol,)).fetchone()
                if found:
                    instrument_ids[symbol] = found[0]
                else:
                    cur2 = conn.execute(
                        "INSERT INTO instruments(symbol, name, created_at) VALUES(?,?,?)",
                        (symbol, None, now))
                    instrument_ids[symbol] = cur2.lastrowid
            iid = instrument_ids[symbol]
            c = conn.execute(
                "INSERT OR IGNORE INTO daily_bars(instrument_id, trade_date, open, high, low,"
                " close, volume, adjusted_close, dataset_id) VALUES(?,?,?,?,?,?,?,?,?)",
                (iid, row["trade_date"], row["open"], row["high"], row["low"],
                 row["close"], row["volume"], row["adjusted_close"], dataset_id))
            if c.rowcount:
                inserted += 1
            else:
                # 同 dataset + 同标的 + 同日期已有一行。冲突策略（用户裁决）：
                # 值完全相同 → 重复，幂等跳过；值不同 → 冲突，保留既有行不覆盖，
                # 记入 quality_issues 并计数上报。绝不 INSERT OR REPLACE。
                old = conn.execute(
                    "SELECT open, high, low, close, volume, adjusted_close FROM daily_bars"
                    " WHERE dataset_id=? AND instrument_id=? AND trade_date=?",
                    (dataset_id, iid, row["trade_date"])).fetchone()
                new_vals = (row["open"], row["high"], row["low"], row["close"],
                            row["volume"], row["adjusted_close"])
                if old is not None and tuple(old) != new_vals:
                    conflicts += 1
                    conflict_rows.append((symbol, row["trade_date"],
                                          "与既有行值冲突(既有 %s / 新值 %s)，保留既有行未覆盖"
                                          % (tuple(old), new_vals),
                                          "line:%s" % row.get("_line")))
                else:
                    skipped += 1

        for issue in issues:
            conn.execute(
                "INSERT INTO quality_issues(dataset_id, symbol, trade_date, issue_type,"
                " severity, description, row_ref, detected_at) VALUES(?,?,?,?,?,?,?,?)",
                (dataset_id, None, None, issue.issue_type, issue.severity,
                 issue.description, issue.row_ref, now))
        for sym, d, desc, row_ref in conflict_rows:
            conn.execute(
                "INSERT INTO quality_issues(dataset_id, symbol, trade_date, issue_type,"
                " severity, description, row_ref, detected_at) VALUES(?,?,?,?,?,?,?,?)",
                (dataset_id, sym, d, "import_value_conflict", "error", desc, row_ref, now))

        if rows:
            dates = sorted(r["trade_date"] for r in rows)
            conn.execute(
                "UPDATE datasets SET start_date = ?, end_date = ? WHERE id = ?",
                (dates[0], dates[-1], dataset_id))
        # row_count 以库内实际归属本数据集的行数为准（重导入不会归零）
        conn.execute(
            "UPDATE datasets SET row_count = (SELECT COUNT(*) FROM daily_bars"
            " WHERE dataset_id = ?) WHERE id = ?", (dataset_id, dataset_id))

        return {
            "dry_run": False,
            "dataset_id": dataset_id,
            "dataset_name": ds_name,
            "dataset_reused": reused,
            "parsed_rows": len(rows),
            "inserted": inserted,
            "skipped_duplicate": skipped,
            "conflicts": conflicts,
            "parse_issues": len(issues),
            "checksum": parsed["checksum"],
            "source_file": parsed["file_name"],
            "source_name": src,
            "adjustment_basis": adjustment_basis,
        }


def list_datasets(db_path=None):
    """列出所有数据集。"""
    with database.session(db_path) as conn:
        return [dict(r) for r in conn.execute(
            "SELECT id, dataset_name, source_name, source_file, frequency, adjustment_basis,"
            " start_date, end_date, row_count, imported_at, checksum"
            " FROM datasets ORDER BY id")]
