"""validation.py —— 时间切分（规范 9.1，Gate 3）。

纪律（全部硬性）：
- 只按时间顺序切分，禁止随机打乱时间序列——输入日期必须严格升序，
  否则直接报错（不做静默排序，排序本身就是对"打乱"的纵容）。
- 三段互不重叠且边界明确：train_end < validate_start ≤ validate_end < test_start。
- 样本外（test）区间在参数选择阶段不可见：调用方只把 train 区间交给策略/调参，
  test 区间仅用于最终评估。本模块负责给出并校验边界。

API 归属（12-03 用户裁决，两套不再各自持有规则）：
- **正式 API（唯一实现）**：make_split / validate_split / split_dates / in_range /
  SplitError。全部切分与校验规则只在这里实现一次。
  归属 LQRW 主实现会话；其他会话不得另建验证规则，只能加适配层。
- **兼容入口（薄适配层）**：time_split / check_split / segment_dates / Split
  （B4 骨架签名，tests/test_validation.py 依赖）。只做数据结构转换
  （dict ↔ Split namedtuple、抛错 ↔ 问题列表），内部全部委托正式实现。
"""
from collections import namedtuple


class SplitError(ValueError):
    """切分不合法（乱序/重复/比例越界/样本不足/边界不在数据中）。

    正式 API 与兼容入口抛同一类型；因是 ValueError 子类，
    按 ValueError 断言的既有测试同样成立。
    """


# ── 正式 API（唯一规则实现） ────────────────────────────

def make_split(dates, train_ratio=0.7, validate_ratio=0.15, min_each=2):
    """按时间顺序切分 train / validate / test，返回边界 dict（正式 API）。

    dates: 升序 ISO 日期列表（数据集内全部交易日）。
    切分点按索引取整：train = dates[:i1]，validate = dates[i1:i2]，test = dates[i2:]。
    规则（全部在本函数及 validate_split 内实现，适配层不得复制）：
    - 严格升序无重复，否则 SplitError（禁止打乱时间序列）；
    - 0<train_ratio<1、0<=validate_ratio<1、train_ratio+validate_ratio<1；
    - train 与 test 各至少 min_each 天；validate_ratio>0 时 validate 段同样
      至少 min_each 天；validate_ratio=0 → 不设验证段（边界为 None）。
    违规抛 SplitError。
    """
    ds = list(dates)
    for a, b in zip(ds, ds[1:]):
        if b <= a:
            raise SplitError("日期必须严格升序且无重复（禁止打乱时间序列）："
                             "%s 后出现 %s" % (a, b))
    if not (0 < train_ratio < 1 and 0 <= validate_ratio < 1
            and train_ratio + validate_ratio < 1):
        raise SplitError("比例非法：需 0<train_ratio<1、0<=validate_ratio<1、"
                         "train_ratio+validate_ratio<1，收到 %s / %s"
                         % (train_ratio, validate_ratio))
    n = len(ds)
    i1 = int(n * train_ratio)
    i2 = int(n * (train_ratio + validate_ratio))
    if i1 < min_each:
        raise SplitError("train 段不足：共 %d 天，train=%d，至少需 %d 天"
                         % (n, i1, min_each))
    if n - i2 < min_each:
        raise SplitError("test 段不足：共 %d 天，test=%d，至少需 %d 天"
                         % (n, n - i2, min_each))
    if validate_ratio > 0 and i2 - i1 < min_each:
        raise SplitError("validate 段不足：共 %d 天，validate=%d，至少需 %d 天"
                         % (n, i2 - i1, min_each))
    split = {
        "train_start": ds[0], "train_end": ds[i1 - 1],
        "validate_start": ds[i1] if validate_ratio > 0 else None,
        "validate_end": ds[i2 - 1] if validate_ratio > 0 else None,
        "test_start": ds[i2], "test_end": ds[-1],
        "ratios": {"train": train_ratio, "validate": validate_ratio,
                   "test": 1 - train_ratio - validate_ratio},
        "counts": {"train": i1,
                   "validate": i2 - i1 if validate_ratio > 0 else 0,
                   "test": n - i2},
        "min_each": min_each,
    }
    problems = validate_split(split, ds)
    if problems:
        raise SplitError("切分自检未通过：" + "；".join(problems))
    return split


def validate_split(split, dates=None):
    """正式自检（唯一校验规则实现）：返回问题列表，空 = 合法。

    检查：段边界顺序（train_end < validate_start；validate_end < test_start；
    无验证段时 train_end < test_start）、test 区间非空、
    给定 dates 时边界值必须存在于数据中。
    """
    problems = []
    te, vs = split["train_end"], split["validate_start"]
    ve, ts = split["validate_end"], split["test_start"]
    if dates is not None:
        dset = set(dates)
        for key in ("train_start", "train_end", "validate_start",
                    "validate_end", "test_start", "test_end"):
            if split[key] is not None and split[key] not in dset:
                problems.append("%s 边界 %s 不在数据中" % (key, split[key]))
    if vs is not None:
        if not (te < vs):
            problems.append("train 与 validate 重叠或乱序：%s !< %s" % (te, vs))
        if not (ve < ts):
            problems.append("validate 与 test 重叠或乱序：%s !< %s" % (ve, ts))
    else:
        if not (te < ts):
            problems.append("train 与 test 重叠：%s !< %s" % (te, ts))
    if not (ts <= split["test_end"]):
        problems.append("test 区间反向：%s > %s" % (ts, split["test_end"]))
    return problems


def in_range(d, start, end):
    """日期 d 是否落在闭区间 [start, end]（None 表示不设限）。"""
    return (start is None or d >= start) and (end is None or d <= end)


def split_dates(dates, split, segment):
    """取某一段（train/validate/test）内的日期列表（正式 API）。"""
    key = {"train": ("train_start", "train_end"),
           "validate": ("validate_start", "validate_end"),
           "test": ("test_start", "test_end")}[segment]
    s, e = split[key[0]], split[key[1]]
    if s is None:
        return []
    return [d for d in dates if in_range(d, s, e)]


# ── 兼容入口（薄适配层：只转数据结构，规则全部委托正式 API） ──

Split = namedtuple("Split", ["train", "validation", "out_of_sample"])


def _dict_to_split_obj(split):
    """正式 dict → B4 namedtuple。无验证段时 validation=(None, None)。"""
    return Split(train=(split["train_start"], split["train_end"]),
                 validation=(split["validate_start"], split["validate_end"]),
                 out_of_sample=(split["test_start"], split["test_end"]))


def _split_obj_to_dict(s):
    """B4 namedtuple → 正式 dict（供 validate_split 复用同一套规则）。"""
    vs, ve = s.validation
    return {
        "train_start": s.train[0], "train_end": s.train[1],
        "validate_start": vs, "validate_end": ve,
        "test_start": s.out_of_sample[0], "test_end": s.out_of_sample[1],
    }


def time_split(dates, train_ratio=0.7, validation_ratio=0.15, min_each=1):
    """兼容入口（B4 签名）：委托正式 make_split，返回 Split namedtuple。

    默认 min_each=1 保持 B4 骨架语义；规则与报错全部来自正式实现，
    同一输入与 make_split 得到相同边界、相同 SplitError。
    """
    split = make_split(dates, train_ratio, validation_ratio, min_each=min_each)
    return _dict_to_split_obj(split)


def segment_dates(split, dates):
    """兼容入口：委托正式 split_dates 按段取日期。"""
    d = _split_obj_to_dict(split)
    return {"train": split_dates(dates, d, "train"),
            "validation": split_dates(dates, d, "validate"),
            "out_of_sample": split_dates(dates, d, "test")}


def check_split(split, dates):
    """兼容入口：委托正式 validate_split，返回问题列表（空 = 合法）。"""
    return validate_split(_split_obj_to_dict(split), dates)
