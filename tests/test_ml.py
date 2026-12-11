"""test_ml.py —— 61 号工单 ML 模块测试。"""
import os
import sys
import unittest
from decimal import Decimal

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from quantworkbench.ml.features import build_feature_rows, FEATURE_NAMES
from quantworkbench.ml.dataset import (make_labels, align_samples, HORIZON, NEUTRAL_BAND,
                                       embargo_sample_idxs, count_label_spillover)
from quantworkbench.ml.experiments import (Standardizer, MajorityBaseline,
                                           LogisticRegressionGD, confusion_matrix,
                                           evaluate)
from quantworkbench.evaluation.leakage_checks import first_causality_divergence
from quantworkbench.strategies.base import StrategyBase, Signal

D = Decimal


def series(n=90, seed=7):
    """确定性伪随机游走（无 random 模块依赖）。"""
    dates, closes, vols = [], [], []
    x, v = seed, 1000
    for i in range(n):
        x = (x * 1103515245 + 12345) % (2 ** 31)
        v = (v * 1103515245 + 12345) % (2 ** 31)
        closes.append(D(100) + D(x % 2000 - 1000) / D(100))
        vols.append(D(1000 + v % 500))
        dates.append("2025-%02d-%02d" % (i // 28 + 1, i % 28 + 1))
    return dates, closes, vols


class TestFeatures(unittest.TestCase):

    def test_prefix_causality_full_pipeline(self):
        """截断一致性：前 i 行特征在截断数据上与全量一致（含 vol_chg）。"""
        dates, closes, vols = series(90)
        full = build_feature_rows(dates, closes, vols)
        for i in (61, 70, 90):
            sub = build_feature_rows(dates[:i], closes[:i], vols[:i])
            self.assertEqual(sub, full[:i], "截断到 %d 行不一致" % i)

    def test_cheat_feature_detected_by_probe(self):
        """用未来收盘的坏特征管道必须被 first_causality_divergence 拦住。"""
        class CheatProbe(StrategyBase):
            name = "cheat_probe"
            version = "0"
            param_defs = {}

            def generate_signals(self, dates, closes):
                sigs = []
                for i in range(len(dates) - 1):
                    fut = closes[i + 1]  # 未来数据
                    sigs.append(Signal(dates[i], "buy" if fut > closes[i] else "sell"))
                return sigs

        dates, closes, _ = series(40)
        self.assertIsNotNone(first_causality_divergence(CheatProbe, None, dates, closes))

    def test_honest_probe_passes(self):
        """诚实特征管道（build_feature_rows 包信号）应通过前缀因果断言。"""
        class HonestProbe(StrategyBase):
            name = "honest_probe"
            version = "0"
            param_defs = {}

            def generate_signals(self, dates, closes):
                rows = build_feature_rows(dates, closes,
                                          [D("1000")] * len(dates))
                sigs = []
                for i, r in enumerate(rows):
                    if r is None:
                        continue
                    s = r["ret_1"] + r["ma_diff"] + r["mom_10"]
                    sigs.append(Signal(dates[i], "buy" if s >= 0 else "sell"))
                return sigs

        dates, closes, _ = series(60)
        self.assertIsNone(first_causality_divergence(HonestProbe, None, dates, closes))

    def test_window_insufficient_is_none(self):
        dates, closes, vols = series(30)
        rows = build_feature_rows(dates, closes, vols)
        self.assertTrue(all(r is None for r in rows))  # 60 日窗口不足 → 全 None


class TestLabels(unittest.TestCase):

    def test_label_direction_and_horizon(self):
        dates = ["d%d" % i for i in range(20)]
        closes = [D(100)] * 20
        closes[10] = D(105)   # t=5 起，t+5=10 涨 5%
        labels = make_labels(dates, closes, horizon=5, band=D("0.005"))
        self.assertEqual(labels[5], 1)

    def test_label_ignores_beyond_horizon(self):
        dates = ["d%d" % i for i in range(20)]
        closes = [D(100)] * 20
        l1 = make_labels(dates, closes)
        closes[15] = D(200)   # t=5 的标签窗口是 6..10，不含 15
        l2 = make_labels(dates, closes)
        self.assertEqual(l1[5], l2[5])

    def test_neutral_band_dropped(self):
        dates = ["d%d" % i for i in range(10)]
        closes = [D(100)] * 9 + [D(100) * (D(1) + NEUTRAL_BAND / D(2))]
        labels = make_labels(dates, closes, horizon=1)
        self.assertIsNone(labels[8])  # 涨幅不足中性带 → 丢弃

    def test_last_horizon_rows_no_label(self):
        dates = ["d%d" % i for i in range(10)]
        labels = make_labels(dates, [D(100)] * 10, horizon=HORIZON)
        self.assertTrue(all(l is None for l in labels[10 - HORIZON:]))

    def test_align_drops_none(self):
        feats = [{"a": 1}, None, {"a": 3}]
        labels = [1, 0, None]
        X, y, idxs = align_samples(feats, labels)
        self.assertEqual(idxs, [0])
        self.assertEqual(y, [1])


def _real_data_available() -> bool:
    """本地是否存在真实行情数据集 real_sh600519（公开仓不含真实行情）。"""
    try:
        from quantworkbench import config, database
        conn = database.connect()
        try:
            row = conn.execute(
                "SELECT id FROM datasets WHERE dataset_name='real_sh600519'"
            ).fetchone()
            return row is not None
        finally:
            conn.close()
    except Exception:
        return False


_REAL_DATA_AVAILABLE = _real_data_available()


class TestEmbargo(unittest.TestCase):
    """62 号工单 1.4：标签跨段自检（embargo 后任何段跨界数必须为 0）。"""

    def _mk(self):
        # 20 个交易日 d0..d19；样本行号即下标；horizon=5
        dates = ["d%02d" % i for i in range(20)]
        # 段末 = d13（train_end）：t=d09 标签到 d14（越界），t=d08 标签到 d13（恰好不越界）
        return dates

    def test_spillover_detected_before_embargo(self):
        dates = self._mk()
        idxs = [7, 8, 9]          # 标签末日 12/13/14
        row_idxs = list(range(len(dates)))   # 样本下标 -> 行情行号（恒等映射）
        self.assertEqual(count_label_spillover(idxs, dates, row_idxs, "d13", horizon=5), 1)

    def test_embargo_removes_only_crossing(self):
        dates = self._mk()
        row_idxs = list(range(len(dates)))   # 样本下标 -> 行情行号（恒等映射）
        idxs = [7, 8, 9]
        kept, removed = embargo_sample_idxs(idxs, dates, row_idxs, "d13", horizon=5)
        self.assertEqual(kept, [7, 8])
        self.assertEqual(removed, 1)
        self.assertEqual(count_label_spillover(kept, dates, row_idxs, "d13", horizon=5), 0)

    def test_last_rows_without_label_end_kept(self):
        """标签窗口到不了序列外（make_labels 已保证）；若行号+H 越界则视为无效剔除。"""
        dates = self._mk()
        idxs = [16]               # 16+5=21 越界
        row_idxs = list(range(len(dates)))   # 样本下标 -> 行情行号（恒等映射）
        kept, removed = embargo_sample_idxs(idxs, dates, row_idxs, "d19", horizon=5)
        self.assertEqual((kept, removed), ([], 1))

    def test_real_results_have_zero_crossings(self):
        """执行产物核对：ml_experiment_results.json 每标的 embargo 后跨界数=0。"""
        import json
        p = os.path.join(os.path.dirname(__file__), "..", "outputs", "reports",
                         "ml_experiment_results.json")
        if not os.path.exists(p):
            self.skipTest("结果文件未生成")
        data = json.load(open(p, encoding="utf-8"))
        for r in data["results"]:
            self.assertEqual(r["leakage_check"]["label_crossings_after_embargo"], 0,
                             msg=r["dataset"])
            self.assertTrue(r["leakage_check"]["embargo_passed"], msg=r["dataset"])


class TestModels(unittest.TestCase):

    def test_standardizer_uses_train_only(self):
        Xtr = [{"a": 1.0}, {"a": 3.0}]
        std = Standardizer().fit(Xtr, ["a"])
        self.assertAlmostEqual(std.mean["a"], 2.0)
        out = std.transform([{"a": 5.0}])
        self.assertAlmostEqual(out[0][0], 3.0 / std.std["a"])

    def test_majority_baseline(self):
        b = MajorityBaseline().fit([[0], [0], [1]], [0, 0, 1])
        self.assertEqual(b.pred, 0)
        self.assertEqual(b.predict([[1], [2]]), [0, 0])

    def test_logreg_linear_separable(self):
        # y=1 当 x>0；训练后在留出点上应基本正确
        xs = [[-2.0], [-1.5], [-1.0], [1.0], [1.5], [2.0]]
        ys = [0, 0, 0, 1, 1, 1]
        m = LogisticRegressionGD(lr=0.5, iters=800, l2=0.0).fit(xs, ys)
        self.assertEqual(m.predict([[3.0], [-3.0]]), [1, 0])

    def test_logreg_deterministic(self):
        xs = [[0.1], [0.9], [1.2], [-0.5]]
        ys = [0, 1, 1, 0]
        p1 = LogisticRegressionGD(0.1, 100, 0.01).fit(xs, ys).predict(xs)
        p2 = LogisticRegressionGD(0.1, 100, 0.01).fit(xs, ys).predict(xs)
        self.assertEqual(p1, p2)

    def test_confusion_and_metrics(self):
        cm = confusion_matrix([1, 1, 0, 0], [1, 0, 0, 1])
        self.assertEqual(cm, {"tp": 1, "fp": 1, "tn": 1, "fn": 1})
        ev = evaluate([1, 1, 0, 0], [1, 0, 0, 1])
        self.assertAlmostEqual(ev["accuracy"], 0.5)
        self.assertAlmostEqual(ev["precision"], 0.5)
        self.assertAlmostEqual(ev["recall"], 0.5)
        self.assertAlmostEqual(ev["f1"], 0.5)

    def test_precision_none_when_no_positive_pred(self):
        ev = evaluate([1, 0], [0, 0])
        self.assertIsNone(ev["precision"])  # 无预测正类 → None，不伪造 0


if __name__ == "__main__":
    unittest.main()


class TestEmbargoRealData(unittest.TestCase):
    """标签跨段 embargo（62 号工单）· 真实行情数据集。

    ⚠️ 需要本地存在数据集 real_sh600519（真实行情，不随公开仓分发），
    没有时整类跳过。embargo 算法本身的不变量由上面那个 TestEmbargo
    用合成日期覆盖（不依赖任何真实数据）。

    标签是未来 5 日收益、切分按日期区间切 —— 标签窗口伸进下一段的样本必须剔除，
    否则 validate 段标签含 test 段价格，选参时间接看到了 test。
    """

    @unittest.skipUnless(
        _REAL_DATA_AVAILABLE,
        "需要本地真实行情数据集 real_sh600519（公开仓不含真实行情）",
    )
    def _sample_dates_and_dates(self):
        from quantworkbench.backtest.engine import load_dataset
        from quantworkbench import database
        conn = database.connect()
        try:
            did = conn.execute("SELECT id FROM datasets WHERE dataset_name='real_sh600519'").fetchone()[0]
        finally:
            conn.close()
        data = load_dataset(None, did)
        sym = list(data.keys())[0]
        bars = data[sym]
        return [b[0] for b in bars], [b[2] for b in bars]

    def test_embargo_removes_all_crossings(self):
        from quantworkbench.ml.dataset import (HORIZON, embargo_sample_idxs,
                                               count_label_spillover)

        dates, closes = self._sample_dates_and_dates()
        # row_idxs 与样本下标同序（此处一一对应，便于校验）
        row_idxs = list(range(100))
        seg = list(range(100))
        seg_end = dates[80]
        keep, dropped = embargo_sample_idxs(seg, dates, row_idxs, seg_end, HORIZON)
        crossings = count_label_spillover(keep, dates, row_idxs, seg_end, HORIZON)
        self.assertEqual(crossings, 0, "embargo 后不得还有标签跨界样本")
        self.assertLess(len(keep), len(seg), "应有样本被剔除")
        self.assertEqual(len(keep) + dropped, len(seg))

    def test_embargo_is_pure_removal(self):
        """embargo 只剔除、不新增、不改顺序。"""
        from quantworkbench.ml.dataset import HORIZON, embargo_sample_idxs

        dates, closes = self._sample_dates_and_dates()
        # sample_idxs 与 row_idxs 同序同长：row_idxs[i] 是第 i 个样本的行情行号
        row_idxs = list(range(5, 90))
        seg = list(range(len(row_idxs)))
        keep, dropped = embargo_sample_idxs(seg, dates, row_idxs, dates[80], HORIZON)
        self.assertTrue(set(keep).issubset(set(seg)), "keep 必须是原集合的子集")
        self.assertEqual(keep, sorted(keep), "keep 必须保持原顺序")
        self.assertEqual(len(keep) + dropped, len(seg))

    def test_expired_label_samples_are_dropped(self):
        """标签窗口超出序列末尾的样本应被剔除（末尾本就无未来数据）。"""
        from quantworkbench.ml.dataset import HORIZON, embargo_sample_idxs

        dates, closes = self._sample_dates_and_dates()
        n = len(dates)
        row_idxs = [n - 3, n - 2, n - 1]
        seg = [0, 1, 2]
        keep, dropped = embargo_sample_idxs(seg, dates, row_idxs, dates[-1], HORIZON)
        self.assertEqual(dropped, 3, "标签超出序列末尾的样本应被剔除")
        self.assertEqual(len(keep), 0)
