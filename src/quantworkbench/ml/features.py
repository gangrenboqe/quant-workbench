"""features.py —— ML 特征管道（61 号工单 2.1）。

纪律：第 t 行的特征只允许使用下标 ≤ t 的数据（收盘价为信号日收盘信息）。
窗口不足 → 该行为 None（不填充、不伪造）。
特征定义（全部为 t 日收盘后可得）：
  ret_1    近 1 日收益 close[t]/close[t-1]-1
  ma_diff  均线差 (SMA5-SMA20)/SMA20
  vola_20  近 20 日日收益样本标准差
  vol_chg  量能变化 volume[t]/mean(volume[t-5:t]) - 1（不含 t 日自身均值基准）
  mom_10   10 日动量 close[t]/close[t-10]-1
  pos_60   60 日收盘区间位置 (close[t]-min)/(max-min)，区间含 t 日
"""
from decimal import Decimal

from quantworkbench.indicators import sma

ZERO = Decimal("0")


def _std(vals):
    n = len(vals)
    if n < 2:
        return None
    mean = sum(vals) / n
    var = sum((v - mean) ** 2 for v in vals) / (n - 1)
    return var.sqrt()


def build_feature_rows(dates, closes, volumes):
    """返回与 dates 等长的列表；每项为 dict（特征名→float）或 None（窗口不足）。
    输出转 float 供逻辑回归使用；Decimal 输入保证计算过程精确。"""
    n = len(dates)
    ma5 = sma(closes, 5)
    ma20 = sma(closes, 20)
    rets = [None] + [closes[i] / closes[i - 1] - 1 for i in range(1, n)
                     if closes[i - 1] != ZERO]
    # rets 与 dates 对齐（close=0 的行会导致错位——数据层已保证正价，防御性重建）
    rets = []
    for i in range(n):
        if i == 0 or closes[i - 1] == ZERO:
            rets.append(None)
        else:
            rets.append(closes[i] / closes[i - 1] - 1)
    rows = []
    for i in range(n):
        ok = (ma5[i] is not None and ma20[i] is not None and ma20[i] != ZERO
              and i >= 20 and rets[i] is not None and closes[i - 10] != ZERO
              and i >= 60 and volumes[i - 5:i] and all(v != ZERO for v in volumes[i - 5:i]))
        if not ok:
            rows.append(None)
            continue
        window_rets = [r for r in rets[i - 19:i + 1] if r is not None]
        v20 = _std(window_rets) if len(window_rets) >= 20 else None
        closes60 = closes[i - 59:i + 1]
        lo, hi = min(closes60), max(closes60)
        vol_base = sum(volumes[i - 5:i]) / 5
        if v20 is None or hi == lo or vol_base == ZERO:
            rows.append(None)
            continue
        rows.append({
            "ret_1": float(rets[i]),
            "ma_diff": float((ma5[i] - ma20[i]) / ma20[i]),
            "vola_20": float(v20),
            "vol_chg": float(volumes[i] / vol_base - 1),
            "mom_10": float(closes[i] / closes[i - 10] - 1),
            "pos_60": float((closes[i] - lo) / (hi - lo)),
        })
    return rows


FEATURE_NAMES = ["ret_1", "ma_diff", "vola_20", "vol_chg", "mom_10", "pos_60"]
