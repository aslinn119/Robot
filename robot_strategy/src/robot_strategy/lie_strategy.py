# -*- coding: utf-8 -*-
"""机器人藏牌说谎策略（S0/S1/S2/S_first + 通用有界随机），供真实 D 策略执行使用。

把 T06–T07 / 14_ 已完成的说谎策略研究接入 D 的 `robot_hides` 回答链：
  - S0：原始 randint(0, max_questions)（0=整局诚实，1..N=该问撒谎一次）。
  - S1：7/8 概率撒谎 + 轮次权重 0.4/0.3/0.2/0.1（第 1~4 问）。
  - S_first：首问必撒谎。
  - S2：自适应（候选集合 + 有限深度期望胜率搜索，纯函数、无随机）。
  - bounded_seeded：通用有界随机（当前默认，等价原 `robot_lie_plan`）。

策略名由操作端写入配置 JSON，路径经环境变量 `ROBAN_STRATEGY_FILE` 指定。
若配置缺失或不适用（非机器人藏牌 / 非一谎），回退到通用有界随机，不改 C、不影响判定。
"""
from __future__ import annotations

import json
import os
import random
from functools import lru_cache

from .configured_rules import COMPARISONS, NUMBERS, truth, advance, candidates
from .configured_strategy import robot_lie_plan

VALID = ("S0", "S1", "S2", "S_first", "bounded_seeded")
LIE_PROBABILITY = 7 / 8
LIE_TURN_WEIGHTS = [0.4, 0.3, 0.2, 0.1]
QUESTIONS = tuple((kind, n) for kind in ("gt", "lt", "eq") for n in NUMBERS)
EPS = 1e-9


def current_strategy(default="bounded_seeded"):
    """读取配置，缺失或结构错误时使用默认策略。"""
    path = os.environ.get("ROBAN_STRATEGY_FILE")
    if path:
        try:
            with open(path, encoding="utf-8-sig") as fh:
                config = json.load(fh)
            name = config.get("strategy") if isinstance(config, dict) else None
            if name in VALID:
                return name
        except (OSError, ValueError):
            pass
    return default


def applicable(name, rules):
    """S0/S1/S2/S_first 仅在机器人藏牌 + 一谎（研究验证范围）适用；其余用通用策略。"""
    if name == "bounded_seeded":
        return True
    return rules.mode == "robot_hides" and rules.max_lies == 1


def select_lie_plan(name, rules, seed):
    """plan 型策略（S0/S1/bounded_seeded）的撒谎轮次集合。"""
    if name == "bounded_seeded":
        return robot_lie_plan(rules, seed)
    rng = random.Random(seed)
    if name == "S0":
        turn = rng.randint(0, rules.max_questions)
        return (turn,) if turn else ()
    if name == "S1":
        if rng.random() < LIE_PROBABILITY:
            top = min(rules.max_questions, len(LIE_TURN_WEIGHTS))
            turn = rng.choices(range(1, top + 1), weights=LIE_TURN_WEIGHTS[:top])[0]
            return (turn,)
        return ()
    raise ValueError("未知的固定说谎策略")


def effective_strategy(name, rules):
    if not applicable(name, rules):
        return "bounded_seeded"
    if name == "S2" and (rules.max_questions < 7 or rules.question_types != COMPARISONS):
        return "S1"
    return name


def should_lie(rules, payload, name=None):
    """本问是否撒谎。payload 为 C 下发的 answer_question 任务参数。"""
    name = effective_strategy(current_strategy() if name is None else name, rules)
    lies_used = payload.get("lies_used") or 0
    if lies_used >= rules.max_lies:
        return False
    secret = payload.get("secret")
    question = payload.get("question")
    ordinal = payload.get("question_ordinal")
    history = payload.get("history") or []
    seed = payload.get("decision_seed")
    if name == "S_first":
        return ordinal == 1
    if name == "S2":
        return _s2_should_lie(rules, secret, question["comparison"], question["number"],
                              ordinal, history)
    plan = select_lie_plan(name, rules, seed)
    return ordinal in plan


# ---- S2 自适应搜索（与 14_ 同源，适配 configured_rules 字段与签名）----

def _best_split(state):
    active = tuple(x for x, e in state if e == 0)
    if not active:
        active = tuple(x for x, e in state if e == 1)
    best = None
    best_key = None
    for q in QUESTIONS:
        yes = tuple(x for x in active if truth(x, q[0], q[1]))
        no = tuple(x for x in active if not truth(x, q[0], q[1]))
        if not yes or not no:
            continue
        key = (max(len(yes), len(no)), len(yes) + len(no), q)
        if best_key is None or key < best_key:
            best_key, best = key, q
    return best


def _terminal(C, secret, E0):
    pool = E0 if E0 else tuple(x for x, _ in C)
    if not pool:
        return 1.0
    if secret in pool:
        return 1.0 - 1.0 / len(pool)
    return 1.0


@lru_cache(maxsize=None)
def _robot_value(q, C, secret, q_rem, lie_left):
    t = truth(secret, q[0], q[1])
    v_honest = _player_value(advance(C, q[0], q[1], t, 1), secret, q_rem - 1, lie_left)
    if lie_left == 0:
        return v_honest
    v_lie = _player_value(advance(C, q[0], q[1], not t, 1), secret, q_rem - 1, lie_left - 1)
    return v_honest if v_honest >= v_lie else v_lie


@lru_cache(maxsize=None)
def _player_value(C, secret, q_rem, lie_left):
    if len(C) == 1:
        return 0.0 if C[0][0] == secret else 1.0
    E0 = tuple(x for x, e in C if e == 0)
    if len(E0) == 1:
        return 0.0 if E0[0] == secret else 1.0
    if q_rem <= 0:
        return _terminal(C, secret, E0)
    q = _best_split(C)
    if q is None:
        return _terminal(C, secret, E0)
    return _robot_value(q, C, secret, q_rem, lie_left)


def _s2_should_lie(rules, secret, kind, number, ordinal, history):
    C = candidates(rules, history)
    q = (kind, number)
    t = truth(secret, kind, number)
    q_rem_before = rules.max_questions - ordinal + 1
    v_honest = _player_value(advance(C, kind, number, t, 1), secret, q_rem_before - 1, 1)
    v_lie = _player_value(advance(C, kind, number, not t, 1), secret, q_rem_before - 1, 0)
    return v_lie > v_honest + EPS
