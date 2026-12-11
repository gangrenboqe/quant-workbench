"""数据质量检查。

按 LQRW_IMPLEMENTATION_SPEC.md 第 5.2 节，实现 12 类规则。

关键原则：
- 没有可靠交易日历时，缺失交易日只标"待确认"，不判为错误
- 极端价格变化只标记，不删除数据
- 每条问题保留原始位置
"""
from datetime import datetime
from decimal import Decimal, InvalidOperation

from . import database

SEVERITY_ERROR = "error"
SEVERITY_WARNING = "warning"
SEVERITY_INFO = "info"
SEVERITY_PENDING = "pending"   # 需要人工确认，不算错误

# issue_type 常量
DUP_DATE = "duplicate_date"
OUT_OF_ORDER = "date_out_of_order"
MISSING_TRADING_DAY = "missing_trading_day"
NULL_FIELD = "null_field"
NON_POSITIVE_PRICE = "non_positive_price"
HIGH_TOO_LOW = "high_below_lows"
LOW_TOO_HIGH = "low_above_highs"
NEGATIVE_VOLUME = "negative_volume"
EXTREME_CHANGE = "extreme_price_change"
FREQ_INCONSISTENT = "frequency_inconsistent"
ADJUSTMENT_MIXED = "adjustment_basis_mixed"
DATASET_OVERLAP = "dataset_overlap"


class Issue:
    def __init__(self, issue_type, severity, description, symbol=None,
                 trade_date=None, row_ref=None):
        self.issue_type = issue_type
        self.severity = severity
        self.description = description
        self.symbol = symbol
        self.trade_date = trade_date
        self.row_ref = row_ref

    def as_dict(self):
        return {
            "issue_type": self.issue_type,
            "severity": self.severity,
            "description": self.description,
            "symbol": self.symbol,
            "trade_date": self.trade_date,
            "row_ref": self.row_ref,
        }

    def __repr__(self):
        return f"<Issue {self.issue_type} {self.severity} {self.symbol} {self.trade_date}>"


def _dec(value):
    """把库里的十进制字符串转 Decimal，失败返回 None。"""
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def check_bars(conn, dataset_id, symbol=None, extreme_threshold=0.35,
               trading_calendar=None):
    """对某个数据集的行做质量检查，返回 Issue 列表。

    规则里"缺失交易日"需要交易日历：没有日历时只标 pending。
    """
    issues = []
    params = [dataset_id]
    sql = ("SELECT b.id, b.trade_date, b.open, b.high, b.low, b.close, b.volume,"
           " b.adjusted_close, i.symbol FROM daily_bars b JOIN instruments i ON i.id = b.instrument_id"
           " WHERE b.dataset_id = ?")
    if symbol:
        sql += " AND i.symbol = ?"
        params.append(symbol)
    sql += " ORDER BY i.symbol, b.trade_date, b.id"

    rows = [dict(r) for r in conn.execute(sql, params)]

    # 按 symbol 分组
    by_symbol = {}
    for r in rows:
        by_symbol.setdefault(r["symbol"], []).append(r)

    # 规则 2：日期乱序。必须按插入顺序（= 文件行序）检查——
    # 上面的查询按 trade_date 排序，在排好序的数据上永远测不出乱序。
    by_symbol_id_order = {}
    for r in conn.execute(sql.replace("ORDER BY i.symbol, b.trade_date, b.id",
                                      "ORDER BY i.symbol, b.id"), params):
        by_symbol_id_order.setdefault(r["symbol"], []).append(dict(r))
    for sym, bars in by_symbol_id_order.items():
        prev = None
        for bar in bars:
            d = bar["trade_date"]
            if prev is not None and d < prev[0]:
                issues.append(Issue(
                    OUT_OF_ORDER, SEVERITY_WARNING,
                    f"交易日期逆序：{d} 在文件中出现在 {prev[0]} 之前"
                    f"（文件行序 bar_id:{prev[1]} → {bar['id']}）",
                    sym, d, f"bar_id:{bar['id']}"))
            prev = (d, bar["id"])

    for sym, bars in by_symbol.items():
        seen_dates = {}
        prev_close = None
        for idx, bar in enumerate(bars):
            d = bar["trade_date"]
            ref = f"bar_id:{bar['id']}"

            # 规则 1：重复日期
            if d in seen_dates:
                issues.append(Issue(
                    DUP_DATE, SEVERITY_ERROR,
                    f"重复交易日期 {d}（先前记录 bar_id:{seen_dates[d]}）",
                    sym, d, ref))
            else:
                seen_dates[d] = bar["id"]

            # 规则 4：空值（正常情况下导入阶段已挡掉，这里兜底）
            for field in ("open", "high", "low", "close", "volume"):
                if bar.get(field) in (None, ""):
                    issues.append(Issue(
                        NULL_FIELD, SEVERITY_ERROR,
                        f"{field} 为空", sym, d, ref))

            o = _dec(bar["open"])
            h = _dec(bar["high"])
            low = _dec(bar["low"])
            c = _dec(bar["close"])
            v = _dec(bar["volume"])

            # 规则 5：价格 <= 0
            for name, value in (("open", o), ("high", h), ("low", low), ("close", c)):
                if value is not None and value <= 0:
                    issues.append(Issue(
                        NON_POSITIVE_PRICE, SEVERITY_ERROR,
                        f"{name} 价格非正数: {value}", sym, d, ref))

            # 规则 6/7：high/low 与 open/close 关系
            if None not in (o, h, low, c):
                if h < max(o, c, low):
                    issues.append(Issue(
                        HIGH_TOO_LOW, SEVERITY_ERROR,
                        f"high({h}) 小于 open/close/low 的最大值", sym, d, ref))
                if low > min(o, c, h):
                    issues.append(Issue(
                        LOW_TOO_HIGH, SEVERITY_ERROR,
                        f"low({low}) 大于 open/close/high 的最小值", sym, d, ref))

            # 规则 8：成交量为负
            if v is not None and v < 0:
                issues.append(Issue(
                    NEGATIVE_VOLUME, SEVERITY_ERROR,
                    f"成交量为负: {v}", sym, d, ref))

            # 规则 9：极端价格变化（只标记不删除）
            if prev_close is not None and c is not None and prev_close > 0:
                change = abs((c - prev_close) / prev_close)
                if change > extreme_threshold:
                    issues.append(Issue(
                        EXTREME_CHANGE, SEVERITY_WARNING,
                        f"单日涨跌幅 {change:.2%} 超过阈值 {extreme_threshold:.0%}，"
                        f"已标记未删除", sym, d, ref))

            prev_close = c

        # 规则 3：缺失交易日
        if trading_calendar:
            missing = _missing_trading_days(bars, trading_calendar)
            for d in missing:
                issues.append(Issue(
                    MISSING_TRADING_DAY, SEVERITY_ERROR,
                    f"缺失交易日 {d}（交易日历判断）", sym, d, None))
        else:
            issues.append(Issue(
                MISSING_TRADING_DAY, SEVERITY_PENDING,
                "未配置交易日历，缺失交易日无法判定，需人工确认", sym, None, None))

    # 规则 10：数据频率不一致
    freq = _check_frequency(rows)
    if freq:
        issues.append(freq)

    # 规则 11：复权口径混用
    issues.extend(_check_adjustment_mixed(conn, dataset_id, rows))

    # 规则 12：数据集时间区间重叠
    overlap = _check_dataset_overlap(conn, dataset_id)
    if overlap:
        issues.extend(overlap)

    return issues


def _check_adjustment_mixed(conn, dataset_id, rows):
    """规则 11：不同复权口径混用。

    三层判定：
    a) 数据集内部 adjusted_close 有的有值有的没有 → error（同口径不应出现半截复权列）；
    b) 数据集 adjustment_basis = 'unknown' → pending（无法判定口径，需人工确认）；
    c) 同一 symbol 出现在另一个 adjustment_basis 不同的数据集 → warning
       （规范 4.1：不得把不同复权口径的数据直接拼接）。
    """
    issues = []
    total = len(rows)
    with_adj = sum(1 for r in rows if r.get("adjusted_close") not in (None, ""))
    if total and 0 < with_adj < total:
        issues.append(Issue(
            ADJUSTMENT_MIXED, SEVERITY_ERROR,
            f"数据集内 adjusted_close 部分行有值部分行缺失（{with_adj}/{total}），"
            f"疑似复权口径混用", None, None, None))

    ds = conn.execute(
        "SELECT adjustment_basis, dataset_name FROM datasets WHERE id = ?",
        (dataset_id,)).fetchone()
    if ds is None:
        return issues
    if ds["adjustment_basis"] == "unknown":
        issues.append(Issue(
            ADJUSTMENT_MIXED, SEVERITY_PENDING,
            f"数据集 {ds['dataset_name']} 复权口径为 unknown，"
            f"是否复权无法判定，需人工确认", None, None, None))
        return issues

    symbols = sorted({r["symbol"] for r in rows})
    if not symbols:
        return issues
    placeholders = ",".join("?" * len(symbols))
    others = conn.execute(
        "SELECT DISTINCT i.symbol, d.id, d.dataset_name, d.adjustment_basis"
        " FROM daily_bars b"
        " JOIN instruments i ON i.id = b.instrument_id"
        " JOIN datasets d ON d.id = b.dataset_id"
        f" WHERE i.symbol IN ({placeholders}) AND d.id != ?"
        " AND d.adjustment_basis != ?", symbols + [dataset_id, ds["adjustment_basis"]]).fetchall()
    for o in others:
        issues.append(Issue(
            ADJUSTMENT_MIXED, SEVERITY_WARNING,
            f"{o['symbol']} 同时存在于数据集 {ds['dataset_name']}"
            f"(口径={ds['adjustment_basis']}) 与 {o['dataset_name']}"
            f"(口径={o['adjustment_basis']})，不同复权口径不得直接拼接",
            o["symbol"], None, None))
    return issues


def _missing_trading_days(bars, calendar):
    """用给定交易日历找缺失日。

    calendar 是一个可调用对象，接收日期返回 True 表示是交易日。
    """
    have = {b["trade_date"] for b in bars}
    if not have:
        return []
    dates = sorted(have)
    from datetime import date as _date
    start = _date.fromisoformat(dates[0])
    end = _date.fromisoformat(dates[-1])
    missing = []
    cur = start
    one = _date.fromordinal(start.toordinal() + 1)
    while one <= end:
        iso = one.isoformat()
        if calendar(one) and iso not in have:
            missing.append(iso)
        one = _date.fromordinal(one.toordinal() + 1)
    return missing


def _check_frequency(rows):
    """检查日期间隔是否一致（规则 10）。

    日线数据的正常间隔是连续日历日：1 天（工作日接续）、3 天（跨周末）、
    4 天及以上（跨节假日）。间隔超出这个范围才说明数据缺了一段或频率真的变了。
    """
    if len(rows) < 3:
        return None
    from datetime import date as _date
    dates = []
    for r in rows:
        try:
            dates.append(_date.fromisoformat(r["trade_date"]))
        except ValueError:
            continue
    gaps = []
    for a, b in zip(dates, dates[1:]):
        gaps.append((b - a).days)
    if not gaps:
        return None
    # 正常范围：连续日历日 1–11 天
    abnormal = sorted({g for g in gaps if g < 1 or g > 11})
    if abnormal:
        return Issue(
            FREQ_INCONSISTENT, SEVERITY_WARNING,
            f"日期间隔超出连续日历日范围（1–11 天）：出现 {abnormal}，"
            f"可能缺数据或频率不一致",
            None, None, None)
    return None


def _check_dataset_overlap(conn, dataset_id):
    """检查同一 symbol 的不同数据集时间区间是否重叠（规则 12）。

    按 symbol 分别比较——不同标的的时间区间相同不算重叠。
    """
    issues = []
    target_rows = conn.execute(
        "SELECT i.symbol, MIN(b.trade_date) AS start_date, MAX(b.trade_date) AS end_date"
        " FROM daily_bars b JOIN instruments i ON i.id = b.instrument_id"
        " WHERE b.dataset_id = ? GROUP BY i.symbol", (dataset_id,)).fetchall()
    if not target_rows:
        return issues

    others = conn.execute(
        "SELECT d.id, d.dataset_name, i.symbol,"
        " MIN(b.trade_date) AS start_date, MAX(b.trade_date) AS end_date"
        " FROM datasets d"
        " JOIN daily_bars b ON b.dataset_id = d.id"
        " JOIN instruments i ON i.id = b.instrument_id"
        " WHERE d.id != ? GROUP BY d.id, i.symbol", (dataset_id,)).fetchall()

    target_name = conn.execute(
        "SELECT dataset_name FROM datasets WHERE id = ?", (dataset_id,)).fetchone()
    tname = target_name["dataset_name"] if target_name else f"dataset {dataset_id}"

    for t in target_rows:
        for o in others:
            if o["symbol"] != t["symbol"]:
                continue
            if not (t["start_date"] and t["end_date"] and o["start_date"] and o["end_date"]):
                continue
            if t["start_date"] <= o["end_date"] and o["start_date"] <= t["end_date"]:
                issues.append(Issue(
                    DATASET_OVERLAP, SEVERITY_WARNING,
                    f"数据集 {tname} 与 {o['dataset_name']} 在 {t['symbol']} 上"
                    f"时间区间重叠（{t['start_date']}~{t['end_date']} vs "
                    f"{o['start_date']}~{o['end_date']}）",
                    t["symbol"], None, None))
    return issues


def check_dataset(dataset_id, db_path=None, extreme_threshold=0.35,
                  trading_calendar=None, persist=True):
    """跑质量检查。persist=True 时把结果写进 quality_issues 表。"""
    with database.session(db_path) as conn:
        issues = check_bars(conn, dataset_id, extreme_threshold=extreme_threshold,
                            trading_calendar=trading_calendar)
        if persist:
            now = datetime.now().isoformat(timespec="seconds")
            for i in issues:
                conn.execute(
                    "INSERT INTO quality_issues(dataset_id, symbol, trade_date, issue_type,"
                    " severity, description, row_ref, detected_at) VALUES(?,?,?,?,?,?,?,?)",
                    (dataset_id, i.symbol, i.trade_date, i.issue_type, i.severity,
                     i.description, i.row_ref, now))
        return issues


def summarize(issues):
    """按类型和严重度汇总。"""
    by_type = {}
    by_sev = {}
    for i in issues:
        by_type[i.issue_type] = by_type.get(i.issue_type, 0) + 1
        by_sev[i.severity] = by_sev.get(i.severity, 0) + 1
    return {"by_type": by_type, "by_severity": by_sev, "total": len(issues)}
