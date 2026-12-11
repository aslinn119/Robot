"""规则感知、分方向的行为特征提取（玩家画像）。

关键口径：
  - 玩家角色与说谎方严格区分：robot_hides（机器人藏牌、玩家猜）玩家是"猜牌方"，
    其特征是提问/提交/核对；player_hides（玩家藏牌、机器人猜）玩家是"藏牌方"，
    其特征是用谎。robot_hides 的 lie_count/lie_rounds 是机器人撒的谎，不计入玩家。
  - 规则分组：不同 (mode, max_questions, max_lies, question_types) 不直接比较；
    提交时机用相对位置 questions_used/max_questions，用谎时机用 lie_round/questions_used。
  - 样本不足（n < MIN_SAMPLE）不给出"稳定习惯"断言。
"""
MIN_SAMPLE = 3


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 4) if xs else None


def _ratio(a, b):
    return round(a / b, 4) if b else None


def _repeat_count(history):
    from collections import Counter
    c = Counter((h['comparison'], h['number']) for h in history)
    return sum(v - 1 for v in c.values() if v >= 2)


def _split(records):
    n = len(records)
    k = n // 2 if n % 2 == 0 else n // 2 + 1
    return records[:k], records[k:]


def _group(records):
    g = {}
    for r in records:
        key = (r['mode'], r['max_questions'], r['max_lies'], tuple(r['question_types']))
        g.setdefault(key, []).append(r)
    return g


def _guesser_features(records):
    if not records:
        return dict(n=0, sufficient=False, win_rate=None, submit_ratio=None, repeat_rate=None,
                    opening=None, by_rule={},
                    trend=dict(submit_ratio_first=None, submit_ratio_second=None,
                               submit_ratio_delta=None, repeat_rate_first=None,
                               repeat_rate_second=None, repeat_rate_delta=None))
    wins = [r for r in records if r.get('outcome') == 'guesser_win']
    ratios = [_ratio(r.get('questions_used'), r['max_questions']) for r in records]
    reps = [_ratio(_repeat_count(r['history']), len(r['history'])) for r in records if r['history']]
    openings = {}
    for r in records:
        h = r['history']
        if h:
            openings.setdefault((h[0]['comparison'], h[0]['number']), 0)
            openings[(h[0]['comparison'], h[0]['number'])] += 1
    top_open = max(openings.items(), key=lambda kv: kv[1])[0] if openings else None

    by_rule = {}
    for key, rs in sorted(_group(records).items()):
        w = [r for r in rs if r.get('outcome') == 'guesser_win']
        by_rule['%s/%s问/%s谎/%s' % (key[0], key[1], key[2], ''.join(key[3]))] = dict(
            n=len(rs),
            win_rate=_ratio(len(w), len(rs)),
            submit_ratio=_mean([_ratio(r.get('questions_used'), r['max_questions']) for r in rs]),
            repeat_rate=_mean([_ratio(_repeat_count(r['history']), len(r['history'])) for r in rs if r['history']]),
        )

    first, second = _split(records)
    f_ratio = _mean([_ratio(r.get('questions_used'), r['max_questions']) for r in first])
    s_ratio = _mean([_ratio(r.get('questions_used'), r['max_questions']) for r in second])
    f_rep = _mean([_ratio(_repeat_count(r['history']), len(r['history'])) for r in first if r['history']])
    s_rep = _mean([_ratio(_repeat_count(r['history']), len(r['history'])) for r in second if r['history']])

    return dict(
        n=len(records), sufficient=len(records) >= MIN_SAMPLE,
        win_rate=_ratio(len(wins), len(records)),
        submit_ratio=_mean(ratios), repeat_rate=_mean(reps),
        opening=('%s%s' % top_open) if top_open else None,
        by_rule=by_rule,
        trend=dict(
            submit_ratio_first=f_ratio, submit_ratio_second=s_ratio,
            submit_ratio_delta=(round(s_ratio - f_ratio, 4) if f_ratio is not None and s_ratio is not None else None),
            repeat_rate_first=f_rep, repeat_rate_second=s_rep,
            repeat_rate_delta=(round(s_rep - f_rep, 4) if f_rep is not None and s_rep is not None else None),
        ),
    )


def _hider_features(records):
    if not records:
        return dict(n=0, sufficient=False, win_rate=None, lie_util=None, lie_rate=None,
                    lie_count_dist={}, early_lie_rate=None, by_rule={},
                    trend=dict(lie_util_first=None, lie_util_second=None, lie_util_delta=None))
    wins = [r for r in records if r.get('outcome') == 'hider_win']
    revealed = [r for r in records if r.get('lie_count') is not None]
    lie_util = [_ratio(r['lie_count'], r['max_lies']) for r in revealed if r['max_lies'] > 0]
    lied = [r for r in revealed if r['lie_count'] > 0]
    dist = {}
    for r in revealed:
        dist[r['lie_count']] = dist.get(r['lie_count'], 0) + 1
    early_lies = []
    total_lies = 0
    for r in revealed:
        for lr in r.get('lie_rounds', []):
            total_lies += 1
            if r.get('questions_used') and lr <= (r['questions_used'] + 1) // 2:
                early_lies.append(r['game_id'])
    early_lie_rate = _ratio(len(early_lies), total_lies) if total_lies else None

    by_rule = {}
    for key, rs in sorted(_group(records).items()):
        w = [r for r in rs if r.get('outcome') == 'hider_win']
        rv = [r for r in rs if r.get('lie_count') is not None]
        by_rule['%s/%s问/%s谎/%s' % (key[0], key[1], key[2], ''.join(key[3]))] = dict(
            n=len(rs), win_rate=_ratio(len(w), len(rs)),
            lie_util=_mean([_ratio(r['lie_count'], r['max_lies']) for r in rv if r['max_lies'] > 0]),
            lie_rate=_ratio(len([r for r in rv if r['lie_count'] > 0]), len(rv)) if rv else None,
        )

    first, second = _split(records)
    f_rv = [r for r in first if r.get('lie_count') is not None]
    s_rv = [r for r in second if r.get('lie_count') is not None]
    f_util = _mean([_ratio(r['lie_count'], r['max_lies']) for r in f_rv if r['max_lies'] > 0])
    s_util = _mean([_ratio(r['lie_count'], r['max_lies']) for r in s_rv if r['max_lies'] > 0])

    return dict(
        n=len(records), sufficient=len(records) >= MIN_SAMPLE,
        win_rate=_ratio(len(wins), len(records)),
        lie_util=_mean(lie_util),
        lie_rate=_ratio(len(lied), len(revealed)) if revealed else None,
        lie_count_dist=dist, early_lie_rate=early_lie_rate,
        by_rule=by_rule,
        trend=dict(
            lie_util_first=f_util, lie_util_second=s_util,
            lie_util_delta=(round(s_util - f_util, 4) if f_util is not None and s_util is not None else None),
        ),
    )


def _player_result(r):
    """玩家本局胜负（按角色方向）。robot_hides 玩家猜牌 → guesser_win 为玩家胜；
    player_hides 玩家藏牌 → hider_win 为玩家胜。"""
    if r['mode'] == 'robot_hides':
        return 'win' if r.get('outcome') == 'guesser_win' else ('lose' if r.get('outcome') == 'hider_win' else None)
    return 'win' if r.get('outcome') == 'hider_win' else ('lose' if r.get('outcome') == 'guesser_win' else None)


def _streak(records):
    """末尾连续同结果的场数（跨方向统一按玩家胜负）。"""
    results = [r for r in (_player_result(r) for r in records) if r]
    if not results:
        return dict(count=0, kind=None)
    kind = results[-1]
    count = 0
    for r in reversed(results):
        if r == kind:
            count += 1
        else:
            break
    return dict(count=count, kind=kind)


def extract_features(records):
    """records 为同一玩家的 record dict 列表（已按时间排序）。"""
    records = sorted(records, key=lambda r: r.get('started_at') or '')
    guesser = [r for r in records if r['mode'] == 'robot_hides']
    hider = [r for r in records if r['mode'] == 'player_hides']
    return dict(n_games=len(records), streak=_streak(records),
                guesser=_guesser_features(guesser), hider=_hider_features(hider))


def profile_for_strategy(player_id, records):
    """给未来策略选择/动态难度的结构化画像接口（JSON 可序列化）。"""
    f = extract_features(records)
    return dict(player_id=player_id, n_games=f['n_games'], streak=f['streak'],
                guesser=f['guesser'], hider=f['hider'])
