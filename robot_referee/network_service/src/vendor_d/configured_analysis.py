"""分析对手可在任意轮次用谎时的必胜性质，与规则校验独立。"""
from dataclasses import dataclass
from functools import lru_cache
from math import comb, isfinite
from time import monotonic
from typing import Optional

from .configured_rules import NUMBERS, Rules, advance, initial_candidates


SEARCH_MAX_QUESTIONS = 12


@dataclass(frozen=True)
class Analysis:
    status: str
    method: str
    reason: str
    worst_case_questions: Optional[int]
    states_examined: int


class _SearchLimit(Exception):
    pass


class _SearchTimeout(Exception):
    pass


def analyze(rules, *, max_states=20_000, timeout_seconds=1.0):
    """proven_win、proven_no_guarantee、unknown、timeout 或 unsupported。"""
    if not isinstance(rules, Rules):
        raise TypeError("analyze 需要经合法性校验的 Rules")
    if type(max_states) is not int or max_states < 0:
        raise ValueError("max_states 必须为非负整数")
    if (type(timeout_seconds) not in (int, float) or timeout_seconds < 0
            or not isfinite(timeout_seconds)):
        raise ValueError("timeout_seconds 必须为非负有限数")

    @lru_cache(maxsize=None)
    def volume(remaining, available_lies):
        return sum(comb(remaining, k) for k in range(min(remaining, available_lies) + 1))

    def overweight(state, remaining):
        return sum(volume(remaining, rules.max_lies - used) for _, used in state) > 2 ** remaining

    start = initial_candidates()
    total = len(NUMBERS) * volume(rules.max_questions, rules.max_lies)
    capacity = 2 ** rules.max_questions
    if total > capacity:
        return Analysis("proven_no_guarantee", "sphere_bound",
                        f"至少需要 {total} 条答串，只有 {capacity} 条", None, 0)
    if rules.max_questions > SEARCH_MAX_QUESTIONS:
        return Analysis("unsupported", "exact_search",
                        f"精确搜索仅支持最多 {SEARCH_MAX_QUESTIONS} 问", None, 0)

    deadline = monotonic() + timeout_seconds
    questions = rules.questions
    examined = 0

    @lru_cache(maxsize=None)
    def can_win(state, remaining):
        nonlocal examined
        if monotonic() >= deadline:
            raise _SearchTimeout
        if examined >= max_states:
            raise _SearchLimit
        examined += 1
        if len(state) <= 1:
            return True
        if not remaining or overweight(state, remaining):
            return False

        unique_branches = set()
        choices = []
        for kind, number in questions:
            no = advance(state, kind, number, False, rules.max_lies)
            yes = advance(state, kind, number, True, rules.max_lies)
            branches = tuple(sorted((no, yes)))
            if state in branches or branches in unique_branches:
                continue
            unique_branches.add(branches)
            choices.append((max(len(no), len(yes)), branches))
        for _, (left, right) in sorted(choices):
            if can_win(left, remaining - 1) and can_win(right, remaining - 1):
                return True
        return False

    try:
        for remaining in range(rules.max_questions + 1):
            if not overweight(start, remaining) and can_win(start, remaining):
                return Analysis("proven_win", "exact_search", "两种合法回答分支均可达唯一候选",
                                remaining, examined)
    except _SearchTimeout:
        return Analysis("timeout", "exact_search", "已达时间上限", None, examined)
    except _SearchLimit:
        return Analysis("unknown", "exact_search", "已达搜索状态上限", None, examined)
    return Analysis("proven_no_guarantee", "exact_search", "合法问法用尽，无法覆盖所有合法回答",
                    None, examined)
