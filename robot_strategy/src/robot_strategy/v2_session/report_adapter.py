# -*- coding: utf-8 -*-
"""C 终局报告 → D 侧统一只读标准化结构（复盘与记忆共用同一份数据）。

C 通过 `GET /api/v1/games/<id>/export?format=json` 返回 `roban.public_report.v1`，字段形态为：
  game.{game_id, mode, phase, final_submission, rules, rule_hash, strategy_policy, rule_analysis, started_at, ended_at}
  summary.{confirmed_question_count, remaining_questions, ...}
  history[].{question_id, comparison, number, answer}
  result.{outcome, reason_code, revealed_number, lie_count, lie_rounds}

既有复盘组件 `14_.../replay.py` 期望 `state.rule`（单数）或 `state.max_lies`、`state.result`、`state.final_submission`；
既有记忆组件 `15_.../record.py` 期望 `rule`（单数）+ `result.questions_used` / `result.final_submission`。
两处都与 C 报告的 `game.rules` / `summary.confirmed_question_count` / `game.final_submission` 有差异。

本层把这些差异收敛为一份标准化 dict，避免复盘与记忆各自适配、再次分叉。
"""
from __future__ import annotations

LEGACY_MAX_QUESTIONS = 7
LEGACY_MAX_LIES = 1
COMPARISONS = ("gt", "lt", "eq")


def _normalize_rules(game: dict, mode) -> dict:
    rules = game.get("rules")
    if isinstance(rules, dict) and rules.get("mode") in ("robot_hides", "player_hides"):
        mq, ml, qt = rules.get("max_questions"), rules.get("max_lies"), rules.get("question_types")
        if (isinstance(mq, int) and 0 <= mq <= 32 and isinstance(ml, int) and 0 <= ml <= mq
                and isinstance(qt, list) and qt):
            return dict(mode=rules["mode"], max_questions=mq, max_lies=ml,
                        question_types=sorted(qt), rule_hash=game.get("rule_hash"))
    # 基础七问一谎（旧合同无 rules 字段）
    return dict(mode=mode, max_questions=LEGACY_MAX_QUESTIONS, max_lies=LEGACY_MAX_LIES,
                question_types=list(COMPARISONS), rule_hash=game.get("rule_hash"))


def adapt_report(report: dict) -> dict:
    """把 C 导出的公开报告标准化为统一只读结构。

    返回 dict 同时满足：
      - 复盘组件 replay.build_replay 的输入（含 mode/history/phase/result/final_submission/rule/max_lies）；
      - 平铺字段供记忆与行为分析直接读取（max_questions/questions_used/lie_count/...）。
    """
    if not isinstance(report, dict):
        return None
    game = report.get("game") if isinstance(report.get("game"), dict) else {}
    summary = report.get("summary") if isinstance(report.get("summary"), dict) else {}
    phase = game.get("phase")
    result = report.get("result")
    result = result if phase == "finished" and isinstance(result, dict) else {}
    history = report.get("history")
    if not isinstance(history, list):
        history = []
    history = [dict(h) for h in history if isinstance(h, dict)]

    mode = game.get("mode")
    rules = _normalize_rules(game, mode)
    max_questions = rules["max_questions"]
    max_lies = rules["max_lies"]

    questions_used = summary.get("confirmed_question_count")
    if not isinstance(questions_used, int) or not 0 <= questions_used <= max_questions:
        questions_used = len(history)

    final_submission = game.get("final_submission")
    if type(final_submission) is not int or not 1 <= final_submission <= 10:
        final_submission = None
    revealed = result.get("revealed_number")
    if type(revealed) is not int or not 1 <= revealed <= 10:
        revealed = None
    lie_count = result.get("lie_count")
    lie_rounds = result.get("lie_rounds")
    # 未核验的 null/[] 与已核验的 0/[] 含义不同。
    if (revealed is None or type(lie_count) is not int or not isinstance(lie_rounds, list)
            or any(type(n) is not int or not 1 <= n <= len(history) for n in lie_rounds)
            or lie_count != len(lie_rounds) or len(set(lie_rounds)) != lie_count):
        lie_count, lie_rounds = None, []

    return dict(
        game_id=game.get("game_id"),
        mode=mode,
        phase=phase,
        final_submission=final_submission,
        history=history,
        # 复盘组件兼容字段
        result=dict(result),
        rule=rules,
        max_lies=max_lies,
        # 平铺字段（记忆/行为分析）
        rules=rules,
        max_questions=max_questions,
        question_types=rules["question_types"],
        rule_hash=rules["rule_hash"],
        strategy_policy=game.get("strategy_policy"),
        rule_analysis=game.get("rule_analysis"),
        questions_used=questions_used,
        remaining_questions=summary.get("remaining_questions"),
        started_at=game.get("started_at"),
        ended_at=game.get("ended_at"),
        outcome=result.get("outcome"),
        reason_code=result.get("reason_code"),
        revealed_number=revealed,
        verified=final_submission is not None and revealed is not None and lie_count is not None,
        lie_count=lie_count,
        lie_rounds=lie_rounds,
    )


def to_record(adapted: dict) -> dict:
    """把 adapt_report 输出转成记忆组件（15_跨局记忆）可导入的 record 形态。

    刻意不保存 revealed_number（局中秘密），只保留由其推导的 lie_count/lie_rounds 等行为事实。
    """
    if not isinstance(adapted, dict):
        return None
    history = []
    for i, h in enumerate(adapted.get("history") or [], 1):
        if (isinstance(h, dict) and h.get("comparison") in COMPARISONS
                and isinstance(h.get("number"), int) and 1 <= h["number"] <= 10
                and isinstance(h.get("answer"), bool)):
            history.append(dict(ordinal=i, comparison=h["comparison"],
                                number=h["number"], answer=h["answer"]))
    return dict(
        game_id=adapted.get("game_id") or "",
        mode=adapted.get("mode"),
        max_questions=adapted.get("max_questions"),
        max_lies=adapted.get("max_lies"),
        question_types=list(adapted.get("question_types") or []),
        started_at=adapted.get("started_at"),
        ended_at=adapted.get("ended_at"),
        history=history,
        final_submission=adapted.get("final_submission"),
        outcome=adapted.get("outcome"),
        reason_code=adapted.get("reason_code"),
        verified=adapted.get("verified", True),
        lie_count=adapted.get("lie_count"),
        lie_rounds=list(adapted.get("lie_rounds") or []),
        questions_used=adapted.get("questions_used"),
    )
