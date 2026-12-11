"""确定性显式记忆表达（无大模型）。把结构化事实/特征渲染成自然、有亲和力的台词。

设计约束：
  - 分离「事实(fact) / 特征(aggregate) / 表达(text)」三层；
  - 每条表达附带 evidence（特征名、数值、样本数、规则），可追溯到统计依据与历史记录；
  - 样本不足（n < MIN_SAMPLE）不生成"稳定习惯"断言；不编造、不泄漏秘密、不把推测当确定事实；
  - 只在对应触发时机生成，不机械重复；为未来大模型润色预留结构化输入（evidence）。
"""
from .features import MIN_SAMPLE


def _expr(text, trigger, confidence, feature, value=None, n=None, rule=None):
    return dict(text=text, trigger=trigger, confidence=confidence,
                evidence=dict(feature=feature, value=value, n=n, rule=rule))


def compose_expressions(player_id, profile, trigger, nickname=None):
    """按触发时机生成表达列表。profile 来自 features.profile_for_strategy。"""
    name = nickname or player_id
    g = profile['guesser']
    h = profile['hider']
    n = profile['n_games']
    streak = profile.get('streak', {})
    out = []

    if trigger == 'game_start':
        if n >= 1:
            out.append(_expr('%s，我们又见面啦，我们已经玩过 %d 局了。' % (name, n),
                             trigger, 'fact', 'n_games', n, n=n))
        if g['sufficient'] and g['trend']['repeat_rate_delta'] is not None and g['trend']['repeat_rate_delta'] > 0.1:
            out.append(_expr('你最近越来越喜欢核对我的回答了。', trigger, 'trend',
                             'guesser.repeat_rate_delta', g['trend']['repeat_rate_delta'], n=g['n']))
        if h['sufficient'] and h['lie_util'] is not None and h['lie_util'] >= 0.6:
            out.append(_expr('你藏牌的时候挺会把握说谎机会的。', trigger, 'fact',
                             'hider.lie_util', h['lie_util'], n=h['n']))
        return out

    if trigger == 'review':
        if h['n'] >= 1:
            lied = h['lie_count_dist'].get(0, 0)  # 0 谎的局数
            used = h['n'] - lied if h['lie_rate'] is not None else None
            if h['lie_rate'] is not None:
                m = h['n'] - h['lie_count_dist'].get(0, 0)
                out.append(_expr('你藏牌的 %d 局里，有 %d 局用掉了说谎机会。' % (h['n'], m),
                                 trigger, 'fact', 'hider.lie_count', m, n=h['n']))
        if h['sufficient'] and h['early_lie_rate'] is not None and h['early_lie_rate'] >= 0.6:
            out.append(_expr('而且你通常很早就把谎用掉了。', trigger, 'fact',
                             'hider.early_lie_rate', h['early_lie_rate'], n=h['n']))
        if g['sufficient'] and g['repeat_rate'] is not None and g['repeat_rate'] >= 0.25:
            out.append(_expr('你猜牌时也挺喜欢反复核对的。', trigger, 'fact',
                             'guesser.repeat_rate', g['repeat_rate'], n=g['n']))
        return out

    if trigger == 'streak':
        c, kind = streak.get('count', 0), streak.get('kind')
        if c >= 3 and kind == 'win':
            out.append(_expr('你已经连续赢我 %d 次了，要不要试试更难一点的规则？' % c,
                             trigger, 'fact', 'streak', (c, kind), n=n))
        elif c >= 3 and kind == 'lose':
            out.append(_expr('你已经连续输给我 %d 次了，要不要换轻松一点的规则？' % c,
                             trigger, 'fact', 'streak', (c, kind), n=n))
        return out

    if trigger == 'change':
        d = g['trend']['submit_ratio_delta']
        if g['sufficient'] and d is not None and d > 0.2:
            out.append(_expr('前几局你总是很早就提交答案，不过最近你明显更有耐心了。',
                             trigger, 'trend', 'guesser.submit_ratio_delta', d, n=g['n']))
        elif g['sufficient'] and d is not None and d < -0.2:
            out.append(_expr('你最近提交答案越来越快了。', trigger, 'trend',
                             'guesser.submit_ratio_delta', d, n=g['n']))
        if g['sufficient'] and g['trend']['repeat_rate_delta'] is not None and g['trend']['repeat_rate_delta'] > 0.1:
            out.append(_expr('而且你核对回答的次数也在变多。', trigger, 'trend',
                             'guesser.repeat_rate_delta', g['trend']['repeat_rate_delta'], n=g['n']))
        hd = h['trend']['lie_util_delta']
        if h['sufficient'] and hd is not None and hd > 0.3:
            out.append(_expr('你最近藏牌时用掉说谎机会也越来越多了。', trigger, 'trend',
                             'hider.lie_util_delta', hd, n=h['n']))
        return out

    if trigger == 'difficulty':
        if g['sufficient'] and g['win_rate'] is not None and g['win_rate'] >= 0.8:
            out.append(_expr('你赢我这么多，要不要把规则调难一点？', trigger, 'fact',
                             'guesser.win_rate', g['win_rate'], n=g['n']))
        elif g['sufficient'] and g['win_rate'] is not None and g['win_rate'] <= 0.3:
            out.append(_expr('最近你总是输，要不要把规则调简单一点？', trigger, 'fact',
                             'guesser.win_rate', g['win_rate'], n=g['n']))
        return out

    return out
