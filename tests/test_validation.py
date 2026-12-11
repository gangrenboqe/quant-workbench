"""B4 · 时间切分骨架测试（tests/test_validation.py）。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from quantworkbench.evaluation.validation import time_split, check_split, segment_dates, SplitError


def business_days(n, start="2025-01-01"):
    """生成 n 个工作日字符串（跳过周末，保证升序且唯一）。"""
    from datetime import date, timedelta
    cur = date(2025, 1, 1)
    out = []
    while len(out) < n:
        if cur.weekday() < 5:
            out.append(cur.isoformat())
        cur += timedelta(days=1)
    return out


class TestTimeSplit(unittest.TestCase):

    def test_basic_split_ordered_and_contiguous(self):
        dates = business_days(100)
        s = time_split(dates)
        self.assertEqual(s.train[0], dates[0])
        self.assertEqual(s.out_of_sample[1], dates[-1])
        # 顺序与不重叠
        self.assertLess(s.train[1], s.validation[0])
        self.assertLess(s.validation[1], s.out_of_sample[0])
        # 三段并起来应该覆盖全部
        seg = segment_dates(s, dates)
        total = sum(len(v) for v in seg.values())
        self.assertEqual(total, len(dates))

    def test_ratios_respected(self):
        dates = business_days(100)
        s = time_split(dates, train_ratio=0.6, validation_ratio=0.2)
        seg = segment_dates(s, dates)
        self.assertEqual(len(seg["train"]), 60)
        self.assertEqual(len(seg["validation"]), 20)
        self.assertEqual(len(seg["out_of_sample"]), 20)

    def test_shuffled_dates_rejected(self):
        dates = business_days(100)
        shuffled = dates[50:] + dates[:50]  # 故意乱序
        with self.assertRaises(SplitError):
            time_split(shuffled)

    def test_duplicate_dates_rejected(self):
        dates = business_days(50)
        with self.assertRaises(SplitError):
            time_split(dates + [dates[-1]])

    def test_insufficient_data_rejected(self):
        with self.assertRaises(SplitError):
            time_split(business_days(10), min_each=5)

    def test_bad_ratios_rejected(self):
        dates = business_days(100)
        with self.assertRaises(SplitError):
            time_split(dates, train_ratio=0.9, validation_ratio=0.2)

    def test_check_split_flags_bad_boundary(self):
        dates = business_days(100)
        s = time_split(dates)
        # 手工破坏一个边界为不存在的日期
        broken = type(s)(train=s.train, validation=(s.validation[0], "2099-12-31"),
                         out_of_sample=s.out_of_sample)
        problems = check_split(broken, dates)
        self.assertTrue(any("不在数据中" in p for p in problems))
        # 正常切分应零问题
        self.assertEqual(check_split(s, dates), [])

    def test_demo_normal_csv_end_to_end(self):
        """真实 fixture 上跑通：读 demo_normal 的日期列 → 切分 → 自检通过。"""
        import csv
        path = os.path.join(os.path.dirname(__file__), "..", "data", "fixtures", "demo_normal.csv")
        with open(path, encoding="utf-8") as fh:
            dates = sorted({row["trade_date"] for row in csv.DictReader(fh)})
        s = time_split(dates)
        self.assertEqual(check_split(s, dates), [])


if __name__ == "__main__":
    unittest.main()
