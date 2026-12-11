"""D 决策适配。输入为 C 所有的状态快照，输出为建议。"""
import random
from math import comb

from .configured_rules import Rules, advance, candidates, is_number, original_rules, truth


CAPABILITY = "strategy.configured_rules.v1"
SESSION_CAPABILITY = "strategy.v2_session.v1"


def policy_name(rules):
    if rules == original_rules(rules.mode):
        return "legacy_seven_question" if rules.guesser == "robot" else "legacy_hide_plan"
    if rules.guesser == "robot":
        return "weighted_branch_heuristic"
    return "truthful_only" if rules.max_lies == 0 else "bounded_seeded_lie_plan"


class StrategyError(ValueError):
    pass


def _validate_history(rules, history):
    if not isinstance(history, list) or len(history) > rules.max_questions:
        raise StrategyError("非法公开历史长度")
    for row in history:
        if (not isinstance(row, dict) or not {"question_id", "comparison", "number", "answer"} <= row.keys()
                or row["comparison"] not in rules.question_types or not is_number(row["number"])
                or type(row["answer"]) is not bool):
            raise StrategyError("非法公开问答")


def robot_lie_plan(rules, seed):
    """原版 S0 延续 randint(0,7)，其余参数使用可复现的有界随机计划。"""
    if type(seed) is not int:
        raise StrategyError("decision_seed 必须是整数")
    rng = random.Random(seed)
    if rules == original_rules("robot_hides"):
        turn = rng.randint(0, 7)
        return (turn,) if turn else ()
    count = rng.randint(0, rules.max_lies)
    return tuple(sorted(rng.sample(range(1, rules.max_questions + 1), count)))


def guess_next(rules, history, game_id, *, legacy_decide=None):
    """原七问只处理原规则。通用建议按下一问的最大答串权重选问。"""
    _validate_history(rules, history)
    remaining = rules.max_questions - len(history)
    state = candidates(rules, history)
    if not state:
        raise StrategyError("NO_CONSISTENT_CANDIDATE")
    if rules == original_rules("player_hides") and legacy_decide is not None:
        base = dict(purpose="guess_next", mode=rules.mode, max_lies=1, remaining_questions=remaining,
                    history=[{k: row[k] for k in ("question_id", "comparison", "number", "answer")}
                             for row in history])
        return legacy_decide(game_id, base)

    possible = [card for card, _ in state]
    result = dict(comparison=None, number=None, answer=None, lie_applied=None,
                  candidates=possible, certainty="not_final")
    if len(possible) == 1 or not remaining:
        return dict(result, decision="final_submit", number=possible[0],
                    certainty="unique" if len(possible) == 1 else "guess")

    future = remaining - 1
    weights = [sum(comb(future, i) for i in range(min(future, allowed) + 1))
               for allowed in range(rules.max_lies + 1)]

    def score(question):
        scores = []
        for answer in (False, True):
            branch = advance(state, question[0], question[1], answer, rules.max_lies)
            volume = sum(weights[rules.max_lies - used] for _, used in branch)
            truthful = sum(truth(card, *question) == answer for card, _ in state)
            scores.append((volume, len(branch), truthful))
        return max(scores)

    kind, number = min(rules.questions, key=score)
    return dict(result, decision="question", comparison=kind, number=number)


def decide_for_c(game_id, payload, *, legacy_decide=None, lie_policy=None):
    """按 C 下发的快照计算建议。正式客户端传入本局冻结的说谎策略。"""
    if "rules" not in payload and "rule_hash" not in payload:
        if legacy_decide is None:
            raise StrategyError("旧合同需要原 D 策略")
        return legacy_decide(game_id, payload)
    if not {"rules", "rule_hash", "purpose", "mode", "history", "max_lies"} <= payload.keys():
        raise StrategyError("缺少可配置策略字段")
    rules = Rules.from_document(payload["rules"])
    if (payload["rule_hash"] != rules.digest or payload["mode"] != rules.mode
            or type(payload["max_lies"]) is not int or payload["max_lies"] != rules.max_lies):
        raise StrategyError("局内规则快照不一致")
    history = payload["history"]
    _validate_history(rules, history)
    if payload["purpose"] == "guess_next" and rules.guesser == "robot":
        remaining = payload.get("remaining_questions")
        if type(remaining) is not int or remaining != rules.max_questions - len(history):
            raise StrategyError("剩余问数与历史不一致")
        return guess_next(rules, history, game_id, legacy_decide=legacy_decide)
    if payload["purpose"] == "answer_question" and rules.hider == "robot":
        from .lie_strategy import current_strategy
        name = current_strategy() if lie_policy is None else lie_policy
        suggestion = _answer_for_c(rules, payload, name)
        if rules == original_rules("robot_hides") and legacy_decide is not None and name == "bounded_seeded":
            old = {key: payload[key] for key in (
                "purpose", "mode", "max_lies", "secret", "question",
                "question_ordinal", "history", "decision_seed",
            )}
            old["lie_used"] = bool(payload["lies_used"])
            return legacy_decide(game_id, old)
        return suggestion
    raise StrategyError("策略目的与本局角色不一致")


def _answer_for_c(rules, payload, name):
    ordinal = payload.get("question_ordinal")
    secret = payload.get("secret")
    lies_used = payload.get("lies_used")
    question = payload.get("question")
    history = payload["history"]
    if (not isinstance(question, dict) or not is_number(secret)
            or question.get("comparison") not in rules.question_types
            or not is_number(question.get("number")) or type(ordinal) is not int
            or ordinal != len(history) + 1 or ordinal > rules.max_questions
            or type(lies_used) is not int or not 0 <= lies_used <= rules.max_lies):
        raise StrategyError("非法私有决策状态")
    if sum(truth(secret, row["comparison"], row["number"]) != row["answer"]
           for row in history) != lies_used:
        raise StrategyError("私有用谎计数与历史不一致")
    if type(payload.get("decision_seed")) is not int:
        raise StrategyError("decision_seed 必须是整数")
    from . import lie_strategy
    use_lie = lie_strategy.should_lie(rules, payload, name)
    truthful = truth(secret, question["comparison"], question["number"])
    return dict(decision="answer", comparison=None, number=None, answer=truthful != use_lie,
                lie_applied=use_lie, candidates=[], certainty="not_final")
