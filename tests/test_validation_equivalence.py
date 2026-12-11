"""两套 Validation API 等价性测试（12-03 用户裁决：统一实现，适配层纯委托）。

证明：正式 API（make_split/validate_split/split_dates）与兼容入口
（time_split/check_split/segment_dates）对同一切分描述——
1. 合法输入 → 边界完全相同、分段日期完全相同；
2. 非法输入 → 抛同一异常类型（SplitError）、错误消息完全相同；
3. 自检结果一致：正式 validate_split 与兼容 check_split 对同一边界给出
   完全相同的问题列表。
适配层若复制/漂移规则，本文件会失败。
"""
import os
import sys
import unittest

_here = os.path.dirname(os.path.abspath(__file__))
if _here not in sys.path:
    sys.path.insert(0, _here)

from quantworkbench.evaluation import validation
from quantworkbench.evaluation.validation import (
    SplitError, check_split, make_split, segment_dates, split_dates,
    time_split, validate_split,
)


def business_days(n, start_year=2025, start_month=1, start_day=1):
    """生成 n 个工作日（跳过周末），严格升序无重复。"""
    from datetime import date, timedelta
    cur = date(start_year, start_month, start_day)
    out = []
    while len(out) < n:
        if cur.weekday() < 5:
            out.append(cur.isoformat())
        cur += timedelta(days=1)
    return out


class TestApiEquivalenceValid(unittest.TestCase):
    """合法输入：边界与分段完全一致。"""

    CASES = [
        (business_days(100), 0.7, 0.15, 2),
        (business_days(100), 0.6, 0.2, 1),
        (business_days(250), 0.8, 0.1, 2),
        (business_days(60), 0.5, 0.25, 3),
        (business_days(40), 0.75, 0.1, 1),
    ]

    def test_boundaries_identical(self):
        for dates, tr, vr, me in self.CASES:
            with self.subTest(ratio=(tr, vr), min_each=me, n=len(dates)):
                d = make_split(dates, tr, vr, min_each=me)
                s = time_split(dates, tr, vr, min_each=me)
                self.assertEqual(s.train, (d["train_start"], d["train_end"]))
                self.assertEqual(s.validation,
                                 (d["validate_start"], d["validate_end"]))
                self.assertEqual(s.out_of_sample,
                                 (d["test_start"], d["test_end"]))

    def test_segments_identical(self):
        for dates, tr, vr, me in self.CASES:
            with self.subTest(ratio=(tr, vr), min_each=me):
                d = make_split(dates, tr, vr, min_each=me)
                s = time_split(dates, tr, vr, min_each=me)
                seg = segment_dates(s, dates)
                self.assertEqual(seg["train"], split_dates(dates, d, "train"))
                self.assertEqual(seg["validation"],
                                 split_dates(dates, d, "validate"))
                self.assertEqual(seg["out_of_sample"],
                                 split_dates(dates, d, "test"))

    def test_selfcheck_identical(self):
        """正式 validate_split 与兼容 check_split 对同一边界问题列表一致。"""
        dates = business_days(80)
        d = make_split(dates)
        s = time_split(dates)
        self.assertEqual(validate_split(d, dates), check_split(s, dates))
        self.assertEqual(validate_split(d, dates), [])


class TestApiEquivalenceErrors(unittest.TestCase):
    """非法输入：异常类型与消息完全一致（适配层不得改写规则或文案）。"""

    BAD_CASES = [
        # (dates, train_ratio, validate_ratio, min_each)
        (["2025-01-03", "2025-01-01", "2025-01-02"], 0.7, 0.15, 2),  # 乱序
        (["2025-01-01", "2025-01-01", "2025-01-02"], 0.7, 0.15, 2),  # 重复
        (business_days(100), 0.9, 0.2, 2),                            # 比例越界
        (business_days(100), 0.0, 0.2, 2),                            # train=0
        (business_days(100), -0.1, 0.2, 2),                           # 负比例
        (business_days(10), 0.7, 0.15, 5),                            # 样本不足
        (business_days(30), 0.95, 0.02, 2),                           # test 太小
    ]

    def _error_of(self, fn):
        try:
            fn()
            return None
        except Exception as e:  # noqa: BLE001 —— 就是要捕获后比对
            return e

    def test_same_error_type_and_message(self):
        for dates, tr, vr, me in self.BAD_CASES:
            with self.subTest(ratio=(tr, vr), min_each=me, n=len(dates)):
                e1 = self._error_of(
                    lambda: make_split(dates, tr, vr, min_each=me))
                e2 = self._error_of(
                    lambda: time_split(dates, tr, vr, min_each=me))
                self.assertIsNotNone(e1, "make_split 应报错")
                self.assertIsNotNone(e2, "time_split 应报错")
                self.assertIsInstance(e1, SplitError)
                self.assertIsInstance(e2, SplitError)
                self.assertEqual(type(e1), type(e2))
                self.assertEqual(str(e1), str(e2),
                                 "两套 API 对同一非法输入必须给出相同错误")


class TestAdapterPurity(unittest.TestCase):
    """适配层结构转换的边界行为与正式 API 一致。"""

    def test_no_validation_segment_consistent(self):
        """validate_ratio=0：正式 API 边界为 None，兼容入口 validation=(None,None)。"""
        dates = business_days(50)
        d = make_split(dates, 0.7, 0.0, min_each=2)
        s = time_split(dates, 0.7, 0.0, min_each=2)
        self.assertIsNone(d["validate_start"])
        self.assertIsNone(d["validate_end"])
        self.assertEqual(s.validation, (None, None))
        # 分段：正式侧 validate 空列表；兼容侧 (None,None) 经 in_range 语义为空
        self.assertEqual(split_dates(dates, d, "validate"), [])
        self.assertEqual(segment_dates(s, dates)["validation"], [])
        # 自检一致
        self.assertEqual(validate_split(d, dates), check_split(s, dates))
        self.assertEqual(validate_split(d, dates), [])

    def test_check_split_flags_same_problems(self):
        """手工破坏边界：两套自检报出同一问题（规则只在正式实现里有一份）。"""
        dates = business_days(60)
        d = make_split(dates)
        broken_dict = dict(d)
        broken_dict["validate_end"] = "2099-12-31"
        s = time_split(dates)
        broken = type(s)(train=s.train, validation=(s.validation[0], "2099-12-31"),
                         out_of_sample=s.out_of_sample)
        p1 = validate_split(broken_dict, dates)
        p2 = check_split(broken, dates)
        self.assertTrue(any("不在数据中" in p for p in p1))
        self.assertEqual(p1, p2)


if __name__ == "__main__":
    unittest.main()
