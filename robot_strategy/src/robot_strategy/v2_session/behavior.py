# -*- coding: utf-8 -*-
"""局后玩家行为理解与胜负分析（确定性、无大模型、中文模板）。

基于 C 的正式终局事实（真实数字、正式胜负、谎言核验、归档），复用 14_ 复盘组件的候选推理，
分析玩家这一局"怎么玩的"，并生成自然、有互动感的中文观察。只区分「可证明的事实」与「对意图的
推测」（推测用"看来/似乎"），不把推测当确定事实；按实际发生挑选最有意义的内容，避免堆砌。

输出同时包含结构化字段（供 R03 的 S2/S3/难度与规则推荐、以及 V3 大模型复用），与自然语言观察。
"""
from __future__ import annotations

from collections import defaultdict

from .replay import build_replay

OP_TEXT = {"gt": "大于", "lt": "小于", "eq": "等于"}


def _q(c, n):
    return "数字%s%s" % (OP_TEXT.get(c, c), n)


def _rounds_zh(rounds):
    parts = ["第%d问" % r for r in rounds]
    if len(parts) == 1:
        return parts[0]
    return "、".join(parts[:-1]) + "和" + parts[-1]


def _player_won(adapted):
    outcome = adapted.get("outcome")
    if outcome not in ("guesser_win", "hider_win") or not adapted.get("verified"):
        return None
    if adapted.get("mode") == "robot_hides":
        return outcome == "guesser_win"
    return outcome == "hider_win"


def _detect_repeats(history):
    groups = defaultdict(list)
    for i, h in enumerate(history, 1):
        if isinstance(h, dict) and h.get("comparison") in OP_TEXT and isinstance(h.get("number"), int):
            groups[(h["comparison"], h["number"])].append((i, h.get("answer")))
    repeats = []
    for (c, n), rows in groups.items():
        if len(rows) >= 2:
            rounds = [r for r, _ in rows]
            answers = [a for _, a in rows]
            repeats.append(dict(comparison=c, number=n, rounds=rounds, answers=answers,
                                answers_differ=len(set(answers)) > 1))
    return sorted(repeats, key=lambda r: (not r["answers_differ"], r["rounds"][0]))


def _style(adapted, replay):
    history = adapted.get("history") or []
    comparisons = [h.get("comparison") for h in history if isinstance(h, dict)]
    numbers = [h.get("number") for h in history if isinstance(h, dict)]
    eqs = [n for c, n in zip(comparisons, numbers) if c == "eq"]
    gtlt = [h for h in history if isinstance(h, dict) and h.get("comparison") in ("gt", "lt")]
    # 合法候选 = 不超过本局谎言额度的全部候选（≤max_lies），这是玩家判断「是否唯一/是否该继续核对」的依据；
    # 完全一致候选（零矛盾）只是「假设全程没撒谎」的信号，不能当作唯一性判断依据。
    still = [len(s["still_possible"]) for s in replay["steps"]]
    c0 = [len(s["consistent_0"]) for s in replay["steps"]]
    return dict(
        range_split=len(gtlt) >= 2,          # 用大小比较切分范围（近似二分）
        sequential_trial=(len(eqs) >= 2 and len(eqs) == len(history)
                          and all(b - a == 1 for a, b in zip(eqs, eqs[1:]))),
        # 合法候选的净缩小
        narrowed=(still[-1] < still[0]) if still else False,
        narrowed_from=still[0] if still else 0,
        narrowed_to=still[-1] if still else 0,
        consistent0_from=c0[0] if c0 else 0,
        consistent0_to=c0[-1] if c0 else 0,
    )


def _submission(adapted, replay):
    steps = replay["steps"]
    c0_unique_round = None
    still_unique_round = None
    for s in steps:
        if c0_unique_round is None and len(s["consistent_0"]) == 1:
            c0_unique_round = s["round"]
        if still_unique_round is None and len(s["still_possible"]) == 1:
            still_unique_round = s["round"]
    guess = adapted.get("final_submission")
    submitted = guess is not None
    last = steps[-1] if steps and submitted else None
    c0_at_submit = len(last["consistent_0"]) if last else None
    cand_at_submit = len(last["still_possible"]) if last else None
    questions_used = adapted.get("questions_used") or 0
    max_questions = adapted.get("max_questions") or 0
    revealed = adapted.get("revealed_number")
    return dict(
        questions_used=questions_used, max_questions=max_questions,
        remaining=adapted.get("remaining_questions"),
        early=submitted and questions_used < max_questions,
        candidates_at_submit=cand_at_submit,           # 合法候选（≤max_lies）
        consistent0_at_submit=c0_at_submit,            # 完全一致候选（零矛盾，仅参考）
        unique_at_submit=(cand_at_submit == 1),        # 唯一性以合法候选为准
        consistent0_unique_round=c0_unique_round,
        still_unique_round=still_unique_round,         # 合法候选唯一化的轮次
        could_have_submitted_earlier=(submitted and still_unique_round is not None
                                      and still_unique_round < questions_used),
        guess_correct=(guess == revealed) if submitted and revealed is not None else None,
    )


def _deception(adapted, replay):
    if (adapted.get("mode") != "player_hides" or not replay["revealed_public"]
            or adapted.get("lie_count") is None or replay["lie_mismatch"] or not replay["steps"]):
        return None
    lie_rounds = adapted.get("lie_rounds") or []
    questions_used = adapted.get("questions_used") or 0
    return dict(
        lied=len(lie_rounds) > 0,
        lie_rounds=lie_rounds,
        early=(any(lr <= (questions_used + 1) // 2 for lr in lie_rounds)
               if lie_rounds else False),
    )


def _obs(text, kind, confidence, **evidence):
    return dict(text=text, kind=kind, confidence=confidence, evidence=evidence)


def analyze_game(adapted):
    """返回本局行为分析（结构化 + 自然语言观察）。invalid 时给 reason，不抛异常。"""
    if not isinstance(adapted, dict) or adapted.get("mode") not in ("robot_hides", "player_hides"):
        return dict(status="invalid", reason="标准化报告不合法")
    replay = build_replay(adapted)
    if replay.get("status") != "ok":
        return dict(status="invalid", reason=replay.get("reason"))

    repeats = _detect_repeats(adapted.get("history") or [])
    contrad = [r for r in repeats if r["answers_differ"]]
    same_repeat = [r for r in repeats if not r["answers_differ"]]
    style = _style(adapted, replay)
    sub = _submission(adapted, replay)
    deception = _deception(adapted, replay)
    player_won = _player_won(adapted)
    mode = adapted.get("mode")
    revealed = adapted.get("revealed_number")
    guess = adapted.get("final_submission")
    max_lies = adapted.get("max_lies", 1)
    # 角色代词：猜牌方（提问/提交/猜）与藏牌方（回答/撒谎）
    g = "你" if mode == "robot_hides" else "我"   # 猜牌方
    h = "我" if mode == "robot_hides" else "你"   # 藏牌方
    guesser_failed = adapted.get("outcome") == "hider_win" and sub["guess_correct"] is False
    obs = []

    # 1) 重复提问与核谎（猜牌方提问；矛盾 = 强证据，优先）
    for r in contrad:
        first, last = r["rounds"][0], r["rounds"][-1]
        obs.append(_obs(
            "%s第%d问和第%d问都问了「%s」，两次回答不一样——看来%s在核对%s的回答，想找出前后矛盾。"
            % (g, first, last, _q(r["comparison"], r["number"]), g, h),
            "contradiction", "inference", rounds=r["rounds"], question=_q(r["comparison"], r["number"])))

    # 2) 有效提问与推理方式（猜牌方）
    if style["narrowed"]:
        obs.append(_obs("%s的提问把合法候选从 %d 个逐步缩小到了 %d 个。" % (
            g, style["narrowed_from"], style["narrowed_to"]),
            "narrowing", "fact", from_=style["narrowed_from"], to=style["narrowed_to"]))
    if style["sequential_trial"]:
        obs.append(_obs("%s选择了逐个试猜数字。" % g, "style", "fact"))
    elif style["range_split"]:
        obs.append(_obs("%s主要用大小比较来切分范围，像二分查找一样收窄答案。" % g, "style", "inference"))

    # 3) 欺骗行为（仅玩家藏牌：玩家=藏牌方，代词用"你/我"固定正确）
    if deception is not None:
        if deception["lied"]:
            first = deception["lie_rounds"][0]
            obs.append(_obs(
                "揭牌后核对发现，你在第%d问用了说谎机会。" % first,
                "deception", "fact", lie_rounds=deception["lie_rounds"]))
            if deception["early"]:
                obs.append(_obs("你的谎用得很早。", "deception", "fact"))
        else:
            obs.append(_obs("这一局你全程都说了实话。", "deception", "fact"))

    # 4) 提交时机（猜牌方提交）
    if sub["could_have_submitted_earlier"]:
        obs.append(_obs(
            "按约定谎额，第%d问后只剩一个候选，后面%s又确认了几次。" % (sub["still_unique_round"], g),
            "submission_timing", "fact", unique_round=sub["still_unique_round"]))
    if sub["early"]:
        text = ("%s没有问完规定的次数，在第%d问后就提交了。" % (g, sub["questions_used"])
                if sub["questions_used"] else "%s没有提问，直接提交了猜测。" % g)
        obs.append(_obs(text, "submission_timing", "fact"))

    # 5) 超额说谎（异常局，优先）或 失败原因（猜牌方猜错）
    if (adapted.get("outcome") == "invalid" and adapted.get("reason_code") == "EXCESS_LIES"
            and adapted.get("verified") and adapted["lie_count"] > max_lies and not replay["lie_mismatch"]):
        lie_rounds = adapted["lie_rounds"]
        rounds_zh = _rounds_zh(lie_rounds)
        obs.append(_obs(
            "%s藏的数字是%d。%s在%s说了谎，超过了我们约定的%d次。"
            "按约定额度推理时，数字%d已经被排除，%s最终提交的是%d。这局不能算作正常胜负。"
            % (h, revealed, h, rounds_zh, max_lies, revealed, g, guess),
            "excess_lies", "fact", lie_rounds=lie_rounds, max_lies=max_lies))
    elif guesser_failed:
        if contrad and not sub["unique_at_submit"]:
            obs.append(_obs(
                "%s发现了%s的回答有矛盾，不过最后还有 %d 个数字都符合规则，仅凭这些回答还不能确定唯一答案。"
                "下次可以试试把核对谎言和缩小范围结合起来。" % (g, h, sub["candidates_at_submit"] or 0),
                "failure_reason", "fact", candidates=sub["candidates_at_submit"]))
        elif sub["candidates_at_submit"] is not None and sub["candidates_at_submit"] > 1:
            obs.append(_obs(
                "不过提交时还有 %d 个数字都符合规则，仅凭这些回答还不能确定唯一答案。" % sub["candidates_at_submit"],
                "failure_reason", "fact", candidates=sub["candidates_at_submit"]))

    # 6) 结果事实（口头复盘常以一句收尾；invalid/exited 不在此）
    if revealed is not None and guess is not None:
        if adapted.get("outcome") == "guesser_win":
            obs.append(_obs("最后%s猜中了 %d。" % (g, guess), "outcome", "fact"))
        elif adapted.get("outcome") == "hider_win":
            obs.append(_obs("最后%s猜了 %d，真实数字是 %d。" % (g, guess, revealed), "outcome", "fact"))
    # 同答案重复只陈述事实（放最后，不当作有意识核谎）
    for r in same_repeat:
        obs.append(_obs("%s反复确认了「%s」。" % (g, _q(r["comparison"], r["number"])),
                        "repeat", "fact", rounds=r["rounds"], question=_q(r["comparison"], r["number"])))

    return dict(
        status="ok", mode=mode, outcome=adapted.get("outcome"), player_won=player_won,
        revealed_number=revealed, final_submission=guess,
        repeats=repeats, contradiction_found=bool(contrad), same_answer_repeats=same_repeat,
        candidate_evolution=[len(s["still_possible"]) for s in replay["steps"]],
        consistent0_evolution=[len(s["consistent_0"]) for s in replay["steps"]],
        style=style, submission=sub, deception=deception, observations=obs,
    )


def spoken_observations(analysis, limit=2):
    """挑选用于口头播报的最有意思的 1~2 条（优先矛盾/欺骗/失败原因）。"""
    if not analysis or analysis.get("status") != "ok":
        return []
    order = {"excess_lies": -1, "contradiction": 0, "deception": 0, "failure_reason": 1,
             "narrowing": 1, "submission_timing": 1, "style": 2, "repeat": 3, "outcome": 3}
    picked = sorted(analysis["observations"], key=lambda o: order.get(o["kind"], 4))
    return [o["text"] for o in picked[:limit]]


def render_analysis(analysis):
    """渲染详细分析文本（供终端/归档查看）。"""
    if not analysis or analysis.get("status") != "ok":
        return "无法分析：%s" % (analysis.get("reason") if analysis else "无输入")
    lines = ["## 本局行为分析", ""]
    for o in analysis["observations"]:
        tag = "事实" if o["confidence"] == "fact" else "推测"
        lines.append("- [%s·%s] %s" % (o["kind"], tag, o["text"]))
    return "\n".join(lines) + "\n"
