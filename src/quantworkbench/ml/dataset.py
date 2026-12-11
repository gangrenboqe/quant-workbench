"""dataset.py —— 标签定义与样本对齐（61 号工单 2.1）。

标签（写全五要素）：
- 预测起点：t 日收盘（特征窗口止于 t，含 t）
- 预测期限：H = 5 个交易日（t+1 .. t+5）
- 收益口径：close[t+5]/close[t] - 1（收盘价对收盘价，前复权数据）
- 中性区间：|收益| < 0.5% → 丢弃该样本（不强行二分类）
- 时间关系：特征只用 ≤t；标签用 t..t+5。共享基准点 close[t] 是 t 日已收盘
  的已知信息，不是未来数据；标签的"未来部分"从 t+1 起，与特征窗口不重叠。
  最后 H 行无标签（未来数据不存在，不虚构）。
"""
from decimal import Decimal

NEUTRAL_BAND = Decimal("0.005")   # ±0.5%
HORIZON = 5


def make_labels(dates, closes, horizon=HORIZON, band=NEUTRAL_BAND):
    """返回与 dates 等长的标签列表：1=涨 0=跌 None=中性/无未来数据。"""
    n = len(dates)
    out = [None] * n
    for t in range(n - horizon):
        if closes[t] == 0:
            continue
        r = closes[t + horizon] / closes[t] - 1
        if r > band:
            out[t] = 1
        elif r < -band:
            out[t] = 0
        # 中性区间 → 保持 None（丢弃）
    return out


def align_samples(feature_rows, labels):
    """特征与标签对齐，丢弃任一为 None 的行。返回 (X, y, idxs)。"""
    X, y, idxs = [], [], []
    for i, (f, lab) in enumerate(zip(feature_rows, labels)):
        if f is None or lab is None:
            continue
        X.append(f)
        y.append(lab)
        idxs.append(i)
    return X, y, idxs


# ── embargo（62 号工单 1.1：标签窗口跨段边界的样本剔除） ──

def label_end_date(dates, row_idx, horizon=HORIZON):
    """样本（行情行号 row_idx）标签窗口的最后一天日期；越界返回 None。"""
    j = row_idx + horizon
    return dates[j] if j < len(dates) else None


def embargo_sample_idxs(sample_idxs, dates, row_idxs, seg_end, horizon=HORIZON):
    """从段内样本下标中剔除标签窗口伸过 seg_end 的样本。

    sample_idxs: 段内样本在 X 列表中的下标；
    row_idxs:    每个样本对应的行情行号（align_samples 的 idxs）；
    seg_end:     段末日期（None 表示不设限）。
    返回 (kept_idxs, n_removed)。
    """
    kept, removed = [], 0
    for i in sample_idxs:
        le = label_end_date(dates, row_idxs[i], horizon)
        if le is None or (seg_end is not None and le > seg_end):
            removed += 1
        else:
            kept.append(i)
    return kept, removed


def count_label_spillover(sample_idxs, dates, row_idxs, seg_end, horizon=HORIZON):
    """自检：段内还有多少样本的标签窗口伸过 seg_end（embargo 后应为 0）。"""
    n = 0
    for i in sample_idxs:
        le = label_end_date(dates, row_idxs[i], horizon)
        if le is None or (seg_end is not None and le > seg_end):
            n += 1
    return n
