# -*- coding: utf-8 -*-
"""R03 游戏导演：基于跨局画像选择机器人藏牌策略 + 生成下一局具体规则建议。

复用 16_S3 的画像先验（profile_prior）与 T06–T07 的策略空间，让记忆真正影响下一局：
  - 策略选择：仅机器人藏牌 + 一谎（研究验证范围）时在 S0/S1/S2/S_first 中选，目标是
    把玩家实际胜率带到 0.5 附近（公平，而非一味最难）；样本不足默认 S1；其余规则用通用策略。
  - 规则推荐：按角色区分难度方向（玩家猜牌 vs 玩家藏牌），生成具体可确认的下一局规则。
"""
from __future__ import annotations

from ..configured_rules import COMPARISONS, Rules
from .prior import STRATEGIES as S3_STRATEGIES, profile_prior

TARGET_WIN_RATE = 0.5
HARD_THRESHOLD = 0.6      # 玩家胜率高于此 → 加难
EASY_THRESHOLD = 0.4      # 玩家胜率低于此 → 减难
MIN_SAMPLE = 3            # 样本不足不做强判断
MAX_QUESTIONS = 10        # 普通玩家推荐的合理上限（底层仍支持 0~32）


def select_strategy_basis(profile, role, rules):
    """返回策略名及选择依据（供留档）；select_strategy 仅取策略名。"""
    if role != "robot_hides" or rules.max_lies != 1:
        return dict(strategy="bounded_seeded", reason="非机器人藏牌或非一谎 → 通用策略",
                    heuristic=False)
    g = profile.get("guesser") or {}
    n = g.get("n", 0)
    if n < MIN_SAMPLE:
        return dict(strategy="S1", reason="样本不足(<%d)" % MIN_SAMPLE, n=n,
                    warmup=True, heuristic=False)
    submit_ratio = g.get("submit_ratio")
    repeat_rate = g.get("repeat_rate")
    prior = profile_prior(submit_ratio, repeat_rate)
    strategy = min(S3_STRATEGIES, key=lambda s: abs(prior.get(s, 0.5) - TARGET_WIN_RATE))
    basis = dict(strategy=strategy, n=n, submit_ratio=submit_ratio, repeat_rate=repeat_rate,
                 prior=dict(prior), warmup=False,
                 heuristic=(rules.max_questions != 7 or rules.question_types != COMPARISONS))
    if strategy == "S2" and (rules.max_questions < 7 or rules.question_types != COMPARISONS):
        # S2 把谎推迟到玩家即将收敛，短局可能来不及撒谎；保守回退 S1
        basis.update(strategy="S1", fallback="S2→S1（短局或受限问法，保守回退）")
    return basis


COOLDOWN_GAMES = 2   # 规则变化后，在新规则下至少积累 2 局再考虑调整（工程启发式，非最优值）
RECENT_WINDOW = 5    # 近期表现窗口（跨规则，取最近若干局）


def _player_won(record, role):
    if role == "robot_hides":
        return record.get("outcome") == "guesser_win"
    return record.get("outcome") == "hider_win"


def _win_rate(records, role):
    if not records:
        return None
    wins = [r for r in records if _player_won(r, role)]
    return len(wins) / len(records)


def _adjust_rule(role, rules, action):
    mode = rules.mode
    q = rules.max_questions
    l = rules.max_lies
    if role == "robot_hides":
        # 玩家猜牌：减少提问=更难、增加谎言=更难；反之更容易
        if action == "harder":
            if q > max(1, l):
                return Rules(mode, q - 1, l, rules.question_types), ("q-1",)
            if l < q:
                return Rules(mode, q, l + 1, rules.question_types), ("l+1",)
        elif action == "easier":
            if l > 0:
                return Rules(mode, q, l - 1, rules.question_types), ("l-1",)
            if q < MAX_QUESTIONS:
                return Rules(mode, q + 1, l, rules.question_types), ("q+1",)
    else:
        # 玩家藏牌：机器人提问多=玩家更难、玩家谎言少=玩家更难；反之更容易
        if action == "harder":
            if l > 0:
                return Rules(mode, q, l - 1, rules.question_types), ("l-1",)
            if q < MAX_QUESTIONS:
                return Rules(mode, q + 1, l, rules.question_types), ("q+1",)
        elif action == "easier":
            if q > max(1, l):
                return Rules(mode, q - 1, l, rules.question_types), ("q-1",)
            if l < q:
                return Rules(mode, q, l + 1, rules.question_types), ("l+1",)
    return rules, ()


def _suggest_text(role, action, new_rules, current_rules, win_rate, n):
    changed = (new_rules.max_questions, new_rules.max_lies) != (
        current_rules.max_questions, current_rules.max_lies)
    if not changed:
        return "保持当前规则，我们继续。"
    q, l = new_rules.max_questions, new_rules.max_lies
    if role == "robot_hides":
        if action == "harder":
            if new_rules.max_questions < current_rules.max_questions:
                return "你猜得挺准的，要不要试试减少到 %d 次提问机会？" % q
            return "你猜得挺准的，要不要让我增加到 %d 次说谎机会？" % l
        if new_rules.max_questions > current_rules.max_questions:
            return "这局有点难，要不要增加到 %d 次提问机会？" % q
        return "这局有点难，要不要让我减少到 %d 次说谎机会？" % l
    # player_hides
    if action == "harder":
        if new_rules.max_questions > current_rules.max_questions:
            return "你藏牌很稳，要不要让我增加到 %d 次提问机会？" % q
        return "你藏牌很稳，要不要你减少到 %d 次说谎机会？" % l
    if new_rules.max_questions < current_rules.max_questions:
        return "这局要不要我减少到 %d 次提问机会？" % q
    return "这局要不要你增加到 %d 次说谎机会？" % l


def recommend_rule(records, role, current_rules):
    """基于正常胜负局的近期表现 + 难度冷却，生成下一局规则建议。

    records 为正常局记录（已按时间排序、已过滤异常局/注入局）。区分：
      - 总体样本不足 → 保持；当前规则下有效局不足（冷却）→ 保持；
      - 否则用最近 RECENT_WINDOW 局的玩家胜率判断方向（跨规则近期的表现，避免旧规则胜利持续推高难度）。
    """
    normal = [r for r in records if r.get("mode") == role]
    n = len(normal)
    if n < MIN_SAMPLE:
        return dict(action="keep", rules=current_rules, text="保持当前规则，我们继续。",
                    win_rate=None, n=n, changed=(), cooldown=False)
    same = 0
    for r in reversed(normal):
        if (r["max_questions"] != current_rules.max_questions or r["max_lies"] != current_rules.max_lies
                or set(r["question_types"]) != set(current_rules.question_types)):
            break
        same += 1
    if same < COOLDOWN_GAMES:
        return dict(action="keep", rules=current_rules, text="保持当前规则，我们继续。",
                    win_rate=None, n=n, changed=(), cooldown=True)
    recent = normal[-RECENT_WINDOW:]
    win_rate = _win_rate(recent, role)
    if win_rate is None:
        return dict(action="keep", rules=current_rules, text="保持当前规则，我们继续。",
                    win_rate=None, n=n, changed=(), cooldown=False)
    if win_rate >= HARD_THRESHOLD:
        action = "harder"
    elif win_rate <= EASY_THRESHOLD:
        action = "easier"
    else:
        action = "keep"
    new_rules, changed = _adjust_rule(role, current_rules, action)
    if not changed:
        action = "keep"
    text = _suggest_text(role, action, new_rules, current_rules, win_rate, n)
    return dict(action=action, rules=new_rules, text=text,
                win_rate=round(win_rate, 4), n=n, changed=changed, cooldown=False)
