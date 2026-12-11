"""experiments.py —— 多数类基准 + 手写逻辑回归（61 号工单 2.1）。

零第三方依赖：math 手写 sigmoid / 批量梯度下降 / L2 正则。
防泄漏要点（复核关注项）：
- 标准化（均值/标准差）**只用 train 段统计量**，validate/test 复用同一组；
- 超参（lr/迭代数/L2）只在 train 训练、validate 选择；test 只评估一次；
- 模型零初始化、批量梯度下降无随机性——结果确定，随机种子记录为 0（无采样）。
"""
import math

SEED = 0  # 确定性实现（零初始化 + 批量 GD），种子仅登记，不参与随机


def sigmoid(z):
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


class Standardizer(object):
    """按 train 拟合均值/标准差；std=0 的列置 1（避免除零，该列恒为 0）。"""

    def fit(self, X, names):
        self.names = names
        n = len(X)
        self.mean, self.std = {}, {}
        for k in names:
            vals = [row[k] for row in X]
            m = sum(vals) / n
            var = sum((v - m) ** 2 for v in vals) / n
            self.mean[k] = m
            self.std[k] = math.sqrt(var) if var > 0 else 1.0
        return self

    def transform(self, X):
        return [[(row[k] - self.mean[k]) / self.std[k] for k in self.names] for row in X]


class MajorityBaseline(object):
    """永远预测训练集多数类——模型的下限。"""

    def fit(self, Xs, y):
        ones = sum(y)
        self.pred = 1 if ones >= (len(y) - ones) else 0
        self.pos_ratio = ones / len(y) if y else None
        return self

    def predict(self, Xs):
        return [self.pred] * len(Xs)


class LogisticRegressionGD(object):
    """批量梯度下降逻辑回归。y∈{0,1}；Xs 为标准化后的 list[list[float]]。"""

    def __init__(self, lr=0.1, iters=400, l2=0.01):
        self.lr, self.iters, self.l2 = lr, iters, l2
        self.w = None
        self.b = 0.0

    def fit(self, Xs, y):
        if not Xs:
            raise ValueError("训练集为空")
        d = len(Xs[0])
        self.w = [0.0] * d
        self.b = 0.0
        n = len(Xs)
        for _ in range(self.iters):
            gw = [0.0] * d
            gb = 0.0
            for xi, yi in zip(Xs, y):
                p = sigmoid(self.b + sum(w * x for w, x in zip(self.w, xi)))
                err = p - yi
                gb += err
                for j in range(d):
                    gw[j] += err * xi[j]
            for j in range(d):
                self.w[j] -= self.lr * (gw[j] / n + self.l2 * self.w[j])
            self.b -= self.lr * gb / n
        return self

    def predict(self, Xs):
        return [1 if sigmoid(self.b + sum(w * x for w, x in zip(self.w, xi))) >= 0.5 else 0
                for xi in Xs]


def confusion_matrix(y_true, y_pred):
    """返回 dict：tp/fp/tn/fn（正类=1，即"涨"）。"""
    tp = fp = tn = fn = 0
    for t, p in zip(y_true, y_pred):
        if t == 1 and p == 1:
            tp += 1
        elif t == 0 and p == 1:
            fp += 1
        elif t == 0 and p == 0:
            tn += 1
        else:
            fn += 1
    return {"tp": tp, "fp": fp, "tn": tn, "fn": fn}


def evaluate(y_true, y_pred):
    cm = confusion_matrix(y_true, y_pred)
    tp, fp, tn, fn = cm["tp"], cm["fp"], cm["tn"], cm["fn"]
    n = len(y_true)
    acc = (tp + tn) / n if n else None
    prec = tp / (tp + fp) if (tp + fp) else None
    rec = tp / (tp + fn) if (tp + fn) else None
    f1 = (2 * prec * rec / (prec + rec)) if (prec and rec and (prec + rec) > 0) else (
        0.0 if (prec is not None and rec is not None) else None)
    return {"accuracy": acc, "precision": prec, "recall": rec, "f1": f1,
            "confusion": cm, "n": n}
