"""使用公开对局事实生成确定性候选复盘。

用途：补 C 已有 `reports.py` 的两个缺口——
  1. 候选推理复盘（逐问展示"零次不一致/一次不一致"候选集的演化）；
  2. 显式标注"谁在撒谎"（按 mode 区分 robot_hides/player_hides 的藏牌方）；
并逐问对照「真实答案 vs 实际回答」，标注假话轮次。

原则（对齐方案书「复盘先由裁判提供真实事实，表达模板兜底，避免生成不存在的推理过程」）：
  - 只基于公开状态的真实事实（history、final_submission、result.revealed_number、lie_rounds、outcome）。
  - 真实答案只由 revealed_number 推导；phase 未 finished 或 revealed_number 缺失时不揭晓、不编造。
  - 不从数据推断"为什么撒谎"，只说"第几问撒了谎"这一事实。
  - 推导出的假话轮次与 result.lie_rounds 不一致时，如实报告"数据不一致"，不强行采信任何一方。

输入 state 与 C 公开状态同构（robot_hides 与 player_hides 通用）。
本组件自包含（不依赖外部包），可单独放入 D 或 C 侧。
"""
NUMBERS = tuple(range(1, 11))
MODES = {'robot_hides': ('机器人', '玩家'), 'player_hides': ('玩家', '机器人')}
OP_TEXT = {'gt': '大于', 'lt': '小于', 'eq': '等于'}


def truth(number, kind, threshold):
    return {'gt': number > threshold, 'lt': number < threshold, 'eq': number == threshold}[kind]


def advance(state, question, answer, max_lies=1):
    """误差追踪候选更新：数字与答案不一致次数 ≤ max_lies 才保留（可配置多谎）。

    max_lies=1 时退化为原 D strategy.py 的"≤1 次不一致"语义；多谎时容忍更多不一致。
    """
    kind, n = question
    return tuple((x, errors + int(truth(x, kind, n) != answer))
                 for x, errors in state if errors + int(truth(x, kind, n) != answer) <= max_lies)


def _qtext(q):
    return '数字%s%s吗？' % (OP_TEXT.get(q.get('comparison')), q.get('number'))


def build_replay(state):
    """返回结构化复盘 dict；非法/不完整输入给出 status != 'ok' 并附 reason，不抛异常。"""
    if not isinstance(state, dict):
        return dict(status='invalid', reason='state 必须是 dict')
    mode = state.get('mode')
    if mode not in MODES:
        return dict(status='invalid', reason='mode 必须为 robot_hides 或 player_hides')
    hider, guesser = MODES[mode]
    history = state.get('history')
    if not isinstance(history, list):
        return dict(status='invalid', reason='history 必须是 list')
    finished = state.get('phase') == 'finished'
    result = state.get('result') if finished else None
    if result is not None and not isinstance(result, dict):
        result = None
    revealed = result.get('revealed_number') if result else None
    if revealed is not None and (not isinstance(revealed, int) or revealed not in NUMBERS):
        revealed = None
    lie_rounds = result.get('lie_rounds') if result else None
    if lie_rounds is not None and not (isinstance(lie_rounds, list) and all(isinstance(n, int) for n in lie_rounds)):
        lie_rounds = None
    final_submission = state.get('final_submission')
    # 可配置规则：从 state.rule.max_lies（Codex 事件）或 state.max_lies 读取，默认 1。
    rule = state.get('rule')
    max_lies = None
    if isinstance(rule, dict):
        max_lies = rule.get('max_lies')
    if max_lies is None:
        max_lies = state.get('max_lies')
    if not isinstance(max_lies, int) or not 0 <= max_lies <= 32:
        max_lies = 1

    steps = []
    state_vec = tuple((n, 0) for n in NUMBERS)
    computed_lies = []
    for i, q in enumerate(history, 1):
        if not isinstance(q, dict) or q.get('comparison') not in OP_TEXT:
            return dict(status='invalid', reason='history 第 %d 条字段不合法' % i)
        comparison, number, answer = q.get('comparison'), q.get('number'), q.get('answer')
        if not isinstance(number, int) or number not in NUMBERS or not isinstance(answer, bool):
            return dict(status='invalid', reason='history 第 %d 条 number/answer 不合法' % i)
        true_answer = truth(revealed, comparison, number) if revealed is not None else None
        is_lie = None
        if true_answer is not None:
            is_lie = (answer != true_answer)
            if is_lie:
                computed_lies.append(i)
        state_vec = advance(state_vec, (comparison, number), answer, max_lies)
        E0 = [x for x, e in state_vec if e == 0]
        still = [x for x, e in state_vec if e <= max_lies]
        steps.append(dict(round=i, comparison=comparison, number=number, answer=answer,
                          true_answer=true_answer, is_lie=is_lie, question=_qtext(q),
                          consistent_0=E0, still_possible=still))

    # 数据一致性交叉核验：由 revealed 推导的假话轮次 vs result.lie_rounds
    lie_mismatch = None
    if finished and revealed is not None and lie_rounds is not None:
        if sorted(computed_lies) != sorted(lie_rounds):
            lie_mismatch = dict(computed=computed_lies, reported=lie_rounds)

    revealed_public = revealed is not None
    return dict(
        status='ok', game_id=state.get('game_id'), mode=mode, hider=hider, guesser=guesser,
        liar=hider,  # 藏牌方才是可能撒谎的一方
        max_lies=max_lies,
        finished=finished, revealed_public=revealed_public, revealed_number=revealed,
        lie_rounds=(lie_rounds if lie_rounds is not None else computed_lies) if revealed_public else None,
        lie_rounds_verified=(lie_mismatch is None) if (finished and revealed is not None and lie_rounds is not None) else None,
        lie_mismatch=lie_mismatch, final_submission=final_submission,
        outcome=(result.get('outcome') if result else None),
        reason_code=(result.get('reason_code') if result else None),
        steps=steps,
    )


def render_replay(state):
    """渲染中文文本复盘（Markdown 片段）。"""
    r = build_replay(state)
    if r['status'] != 'ok':
        return '无法复盘：' + r['reason']
    lines = []
    lines.append('# 对局复盘')
    lines.append('')
    lines.append('- 玩法：%s（%s藏牌、%s猜牌）' % (r['mode'], r['hider'], r['guesser']))
    lines.append('- 约定谎额：藏牌方%s最多说谎 %d 次' % (r['liar'], r['max_lies']))
    lines.append('- 状态：%s' % ('已结束' if r['finished'] else '进行中'))
    if r['finished']:
        lines.append('- 结果：%s（%s）' % (r['outcome'], r['reason_code']))
        lines.append('- 真实牌值：%s' % (r['revealed_number'] if r['revealed_public'] else '未公开/未核验'))
        lines.append('- 最终提交：%s' % (r['final_submission'] if r['final_submission'] is not None else '未锁定'))
        lines.append('- 假话轮次：%s' % (r['lie_rounds'] if r['revealed_public'] else '无法核验'))
    else:
        lines.append('- 真实牌值与假话位置在对局合法终止前不公开。')
    if r['lie_mismatch']:
        lines.append('- ⚠ 数据不一致：由公开牌值推导的假话轮次 %s 与记录的 %s 不一致。' % (
            r['lie_mismatch']['computed'], r['lie_mismatch']['reported']))
    lines.append('')
    lines.append('## 逐问复盘（候选推理）')
    lines.append('')
    if r['max_lies'] <= 1:
        lines.append('| 轮次 | 问题 | 真实答案 | 实际回答 | 是否假话 | 零次不一致候选 | 零或一次不一致候选 |')
        lines.append('| --- | --- | --- | --- | --- | --- | --- |')
    else:
        lines.append('| 轮次 | 问题 | 真实答案 | 实际回答 | 是否假话 | 与全部回答一致(误差0) | 仍可能(误差≤%d) |' % r['max_lies'])
        lines.append('| --- | --- | --- | --- | --- | --- | --- |')
    for s in r['steps']:
        truth_txt = ('是' if s['true_answer'] else '否') if s['true_answer'] is not None else '未公开'
        lie_txt = ('假话' if s['is_lie'] else '真实') if s['is_lie'] is not None else '—'
        e0 = ','.join(str(x) for x in s['consistent_0']) or '∅'
        still = ','.join(str(x) for x in s['still_possible']) or '∅'
        lines.append('| %d | %s | %s | %s | %s | %s | %s |' % (
            s['round'], s['question'], truth_txt, '是' if s['answer'] else '否', lie_txt, e0, still))
    if not r['steps']:
        lines.append('| — | 暂无已确认问答 | — | — | — | — | — |')
    lines.append('')
    if r['max_lies'] > 1:
        lines.append('> 说明：本局允许多次假话，"与全部回答一致(误差0)"是完全没有不一致的数；'
                     '藏牌方实际撒谎 k 次后，真实牌值会落入误差 k 层，因此误差 0 层可能不含真实牌值，候选演化仅供参考，不据此断定牌值。')
    if r['revealed_public'] and r['lie_mismatch'] is None:
        lines.append('> 说明：假话轮次由公开牌值与实际回答逐条对照得出，只陈述事实，不推断撒谎动机。')
    else:
        lines.append('> 说明：未公开牌值或数据不一致时，不推断假话位置与动机。')
    return '\n'.join(lines) + '\n'
