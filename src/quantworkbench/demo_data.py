"""生成三组演示行情 CSV。

按 LQRW_IMPLEMENTATION_SPEC.md 第 5.3 节：
A. 正常行情数据
B. 含重复、空值、乱序和异常价格的数据
C. 含极端波动但数据结构合法的数据

数据是造出来的，但结构与真实日线 OHLCV 一致；B 组覆盖质量检查的各类规则。
不联网。
"""
import csv
import os
import random
import zlib
from decimal import Decimal
from datetime import date, timedelta

from . import config

FIELDS = ["symbol", "trade_date", "open", "high", "low", "close", "volume"]

# 用固定种子，保证每次生成结果一致（spec 第 10 节要求可复现）
SEED = 20261203


def _trading_days(start, count):
    """生成 count 个工作日（周一到周五）。

    这是演示数据的日历，不是真实交易所日历——真实日历要另接。
    """
    days = []
    cur = start
    while len(days) < count:
        if cur.weekday() < 5:
            days.append(cur)
        cur += timedelta(days=1)
    return days


def _price_series(days, start_price, drift, vol, rng):
    """生成收盘价序列，然后由收盘价反推开高低。"""
    closes = []
    price = start_price
    for _ in days:
        change = price * (drift + rng.gauss(0, vol))
        price = max(price + change, 0.5)
        closes.append(round(price, 2))
    return closes


def _rows_from_closes(symbol, days, closes):
    """由收盘价造出规范的 OHLCV 行。

    注意：行内种子必须用确定性哈希（zlib.crc32），不能用内置 hash()——
    str 的 hash() 每个进程随机加盐，会导致同一脚本两次生成的 CSV 不一致，
    破坏 checksum 可复现性。
    """
    rows = []
    for d, close in zip(days, closes):
        rng = random.Random(zlib.crc32(f"{symbol}|{d.isoformat()}".encode("utf-8")))
        open_ = round(max(close * (1 + rng.uniform(-0.006, 0.006)), 0.01), 2)
        high = round(max(open_, close) * (1 + rng.uniform(0.0, 0.012)), 2)
        low = round(min(open_, close) * (1 - rng.uniform(0.0, 0.012)), 2)
        volume = rng.randint(800_000, 5_000_000)
        rows.append({
            "symbol": symbol,
            "trade_date": d.isoformat(),
            "open": f"{open_:.2f}",
            "high": f"{high:.2f}",
            "low": f"{low:.2f}",
            "close": f"{close:.2f}",
            "volume": str(volume),
        })
    return rows


def generate_normal(path, symbol="DEMO_A", days=260, start_price=100.0):
    """A 组：干净数据。"""
    rng = random.Random(SEED)
    ds = _trading_days(date(2025, 1, 2), days)
    closes = _price_series(ds, start_price, 0.0004, 0.014, rng)
    rows = _rows_from_closes(symbol, ds, closes)
    _write_csv(path, rows)
    return rows


def generate_dirty(path, symbol="DEMO_B", days=120, start_price=50.0):
    """B 组：脏数据。覆盖质量检查的多种规则。

    故意造的问题：
    - 重复行（同一 symbol+date 出现两次）
    - 空值（open 与 volume 各一处）
    - 日期乱序（两行交换位置）
    - 异常价格（high < low）
    - 非正价格（close = 0）
    - 负成交量
    - 格式错误（日期写成非法格式、price 写成非数字）
    """
    rng = random.Random(SEED + 1)
    ds = _trading_days(date(2025, 3, 3), days)
    closes = _price_series(ds, start_price, 0.0002, 0.012, rng)
    rows = _rows_from_closes(symbol, ds, closes)

    # 重复行：复制第 3 行
    rows.insert(3, dict(rows[3]))
    # 空值
    rows[10]["open"] = ""
    rows[20]["volume"] = ""
    # 日期乱序：交换第 30、31 行
    rows[30], rows[31] = rows[31], rows[30]
    # 异常价格：high 比 low 还小
    rows[40]["high"] = "1.00"
    rows[40]["low"] = "99.00"
    # 非正价格
    rows[50]["close"] = "0.00"
    # 负成交量
    rows[60]["volume"] = "-500"
    # 格式错误：非法日期
    rows[70]["trade_date"] = "2025-13-45"
    # 格式错误：价格非数字
    rows[80]["close"] = "N/A"
    # 高开低收但仍合法
    rows[90]["open"] = rows[90]["close"]

    _write_csv(path, rows)
    return rows


def generate_extreme(path, symbol="DEMO_C", days=90, start_price=200.0):
    """C 组：极端波动但结构合法。

    用来验证：极端波动只标记、不删除；价格关系自洽。
    注意极端体现在**收盘价跳空**上——质量检查的极端变化规则看的是收盘涨跌幅，
    只改 open/high/low 的话检查不出来。
    """
    rng = random.Random(SEED + 2)
    ds = _trading_days(date(2025, 6, 2), days)
    closes = _price_series(ds, start_price, 0.0, 0.05, rng)
    rows = _rows_from_closes(symbol, ds, closes)
    # 给几行制造大幅跳空：收盘价本身大幅变动，open/high/low 同步跟随，保持自洽
    for idx in (15, 40, 70):
        prev_close = Decimal(rows[idx - 1]["close"])
        close = Decimal(rows[idx]["close"])
        if idx == 40:
            target = prev_close * Decimal("1.55")     # 涨 55%
        elif idx == 70:
            target = prev_close * Decimal("0.45")     # 跌 55%
        else:
            target = prev_close * Decimal("1.45")     # 涨 45%
        open_ = prev_close
        high = max(open_, target) * Decimal("1.005")
        low = min(open_, target) * Decimal("0.995")
        rows[idx]["open"] = f"{open_:.2f}"
        rows[idx]["high"] = f"{high:.2f}"
        rows[idx]["low"] = f"{low:.2f}"
        rows[idx]["close"] = f"{target:.2f}"
    _write_csv(path, rows)
    return rows


def _write_csv(path, rows):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def generate_all(fixtures_dir=None):
    """生成三组文件，返回 {key: path}。"""
    target = fixtures_dir or config.FIXTURES_DIR
    os.makedirs(target, exist_ok=True)
    paths = {
        "normal": os.path.join(target, "demo_normal.csv"),
        "dirty": os.path.join(target, "demo_dirty.csv"),
        "extreme": os.path.join(target, "demo_extreme.csv"),
    }
    generate_normal(paths["normal"])
    generate_dirty(paths["dirty"])
    generate_extreme(paths["extreme"])
    return paths


if __name__ == "__main__":
    result = generate_all()
    for key, path in result.items():
        with open(path, "r", encoding="utf-8") as fh:
            count = sum(1 for _ in fh) - 1
        print(f"{key}: {path} ({count} 行)")
