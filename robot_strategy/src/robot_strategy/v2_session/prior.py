"""七问一谎仿真行为模板的玩家胜率先验。"""

STRATEGIES = ('S0', 'S1', 'S2', 'S_first')

# archetype → 策略 → 玩家胜率（来自补充对照结果，四舍五入到 4 位）
PRIOR_TABLE = {
    'P1_naive':      {'S0': 0.5850, 'S1': 0.1790, 'S2': 0.0000, 'S_first': 0.0000},
    'P2_verify':     {'S0': 0.6620, 'S1': 0.4935, 'S2': 0.2585, 'S_first': 0.2635},
    'P3_candidate':  {'S0': 0.5630, 'S1': 0.1770, 'S2': 0.0000, 'S_first': 0.0000},
    'P4_ideal':      {'S0': 1.0000, 'S1': 1.0000, 'S2': 1.0000, 'S_first': 1.0000},
    'P5_early':      {'S0': 0.5730, 'S1': 0.1845, 'S2': 0.0000, 'S_first': 0.0000},
    'P6_seq_eq':     {'S0': 0.3650, 'S1': 0.1700, 'S2': 0.1000, 'S_first': 0.0000},
    'P7_naive_early': {'S0': 0.3000, 'S1': 0.1620, 'S2': 0.4000, 'S_first': 0.0000},
}

NEUTRAL_PRIOR = {s: 0.5 for s in STRATEGIES}


def _avg(*cols):
    return {s: round(sum(c[s] for c in cols) / len(cols), 4) for s in STRATEGIES}


def profile_prior(submit_ratio, repeat_rate):
    """粗粒度画像 → 策略先验（玩家胜率）。用可观测特征匹配行为模板。"""
    if submit_ratio is None:
        return dict(NEUTRAL_PRIOR)
    if repeat_rate is not None and repeat_rate >= 0.15:
        return dict(PRIOR_TABLE['P2_verify'])          # 核对型
    if submit_ratio <= 0.45:
        return dict(PRIOR_TABLE['P7_naive_early'])     # 提前提交
    if submit_ratio >= 0.75:
        return dict(PRIOR_TABLE['P4_ideal'])           # 耐心/接近理想
    return _avg(PRIOR_TABLE['P1_naive'], PRIOR_TABLE['P3_candidate'], PRIOR_TABLE['P5_early'])  # 中间型
