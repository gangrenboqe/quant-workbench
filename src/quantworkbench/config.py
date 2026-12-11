"""路径与配置加载。

只用标准库。配置文件从 config/ 读，缺省值写在这里。
"""
import json
import os

# 项目根目录（src/quantworkbench/config.py → 上溯三级）
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

CONFIG_DIR = os.path.join(ROOT, "config")
DATA_DIR = os.path.join(ROOT, "data")
RAW_DIR = os.path.join(DATA_DIR, "raw")
NORMALIZED_DIR = os.path.join(DATA_DIR, "normalized")
FIXTURES_DIR = os.path.join(DATA_DIR, "fixtures")
DB_DIR = os.path.join(DATA_DIR, "database")
DB_PATH = os.path.join(DB_DIR, "quant.db")

OUTPUTS_DIR = os.path.join(ROOT, "outputs")
RUNS_DIR = os.path.join(OUTPUTS_DIR, "runs")
REPORTS_DIR = os.path.join(OUTPUTS_DIR, "reports")
CHARTS_DIR = os.path.join(OUTPUTS_DIR, "charts")

DEFAULT_CONFIG = {
    "database": {
        "path": DB_PATH,
    },
    "import": {
        "default_source_name": "unknown",
        "default_frequency": "1d",
        "allowed_frequencies": ["1d", "1wk", "1mo"],
    },
    "quality": {
        # 极端价格变化阈值：单日涨跌幅绝对值超过此值只标记不删除
        "extreme_change_threshold": 0.35,
        # 缺失交易日检查需要交易日历；没有日历时标记为待确认
        "trading_calendar": None,
    },
    "backtest": {
        "initial_cash": 1000000.0,
        "commission_rate": 0.0003,
        "slippage_rate": 0.0005,
        "position_limit": 1.0,
        "annual_trading_days": 252,
        "risk_free_rate": 0.0,
    },
}


def ensure_dirs():
    """建好所有输出目录。"""
    for d in (RAW_DIR, NORMALIZED_DIR, FIXTURES_DIR, DB_DIR,
              RUNS_DIR, REPORTS_DIR, CHARTS_DIR):
        os.makedirs(d, exist_ok=True)


def load_config(path=None):
    """读 config/default.json，与 DEFAULT_CONFIG 合并。

    配置文件不存在时返回默认配置，不报错——第一次跑必然没有配置文件。
    """
    merged = json.loads(json.dumps(DEFAULT_CONFIG))
    target = path or os.path.join(CONFIG_DIR, "default.json")
    if not os.path.exists(target):
        return merged
    with open(target, "r", encoding="utf-8") as fh:
        user = json.load(fh)
    for key, value in user.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key].update(value)
        else:
            merged[key] = value
    return merged
