"""Whitelist-only public reports. Never reads private journals or task payloads."""
import csv
import io
import json
import re
from datetime import datetime
from .acceptance import public_summary
from vendor_d.configured_rules import RuleError, Rules
from vendor_d.configured_strategy import policy_name

GAME_ID = re.compile(r'[a-f0-9]{32}\Z')
PHASES = {'idle','registration_capture','registration_confirm','waiting_question','waiting_question_confirm','waiting_strategy','waiting_answer','waiting_answer_confirm','waiting_final_confirm','reveal_capture','reveal_confirm','paused','finished'}
MODES = {'robot_hides':'玩家猜牌','player_hides':'机器人猜牌'}
OUTCOMES = {'guesser_win','hider_win','invalid','exited','interrupted'}
REASONS = {'CORRECT_GUESS','WRONG_GUESS','EXCESS_LIES','REVEAL_MISMATCH','UNVERIFIED','USER_EXIT','SERVER_INTERRUPTED'}
NOTICE = '仅为公开对局记录；mock 不计作真实设备验收，robot 标记也不能替代人工硬件验收。'


def number(value, minimum=1, maximum=10):
    return value if type(value) is int and minimum <= value <= maximum else None


def stamp(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace('Z','+00:00'))
        return parsed.isoformat() if parsed.tzinfo is not None else None
    except ValueError:
        return None


def build_report(state):
    if not isinstance(state, dict) or not isinstance(state.get('game_id'), str) or not GAME_ID.fullmatch(state['game_id']):
        raise ValueError('Invalid game ID')
    finished = state.get('phase') == 'finished'
    game = dict(game_id=state['game_id'], mode=state.get('mode') if state.get('mode') in MODES else 'unknown',
                runtime_mode=state.get('runtime_mode') if state.get('runtime_mode') in ('mock','robot') else 'unknown',
                phase=state.get('phase') if state.get('phase') in PHASES else 'unknown', paused=state.get('paused') is True,
                started_at=stamp(state.get('started_at')), ended_at=stamp(state.get('ended_at')) if finished else None,
                final_submission=number(state.get('final_submission')))
    rules = None
    if 'rules' in state:
        try:
            parsed = Rules.from_document(state['rules'])
            if parsed.mode == game['mode'] and parsed.digest == state.get('rule_hash'):
                rules = parsed
        except RuleError:
            pass
    if rules:
        game.update(rules=rules.document(), rule_hash=rules.digest, strategy_policy=policy_name(rules))
        analysis = state.get('rule_analysis')
        if isinstance(analysis, dict):
            status = analysis.get('status')
            if status in ('proven_win', 'proven_no_guarantee', 'unknown', 'timeout', 'unsupported'):
                game['rule_analysis'] = dict(
                    status=status,
                    worst_case_questions=number(analysis.get('worst_case_questions'), 0, rules.max_questions),
                )
    history = []
    for row in state.get('history', []):
        if not isinstance(row, dict):
            continue
        qid = row.get('question_id')
        history.append(dict(question_id=qid if isinstance(qid,str) and GAME_ID.fullmatch(qid) else None,
                            comparison=row.get('comparison') if row.get('comparison') in ('gt','lt','eq') else None,
                            number=number(row.get('number')), answer=row.get('answer') if type(row.get('answer')) is bool else None))
    result = None
    source = state.get('result')
    if finished and isinstance(source, dict):
        result = dict(outcome=source.get('outcome') if source.get('outcome') in OUTCOMES else 'unknown',
                      reason_code=source.get('reason_code') if source.get('reason_code') in REASONS else 'unknown',
                      revealed_number=number(source.get('revealed_number')), lie_count=number(source.get('lie_count'),0,rules.max_questions if rules else 7),
                      lie_rounds=sorted(set(n for n in source.get('lie_rounds',[]) if type(n) is int and 1 <= n <= len(history))))
    duration = None
    if game['started_at'] and game['ended_at']:
        delta = (datetime.fromisoformat(game['ended_at']) - datetime.fromisoformat(game['started_at'])).total_seconds()
        if delta >= 0:
            duration = round(delta,3)
    category = 'active' if not finished else ('normal' if result and result['outcome'] in ('guesser_win','hider_win') else result['outcome'] if result and result['outcome'] in ('invalid','exited','interrupted') else 'unknown')
    return dict(report_schema='roban.public_report.v1', generated_at=datetime.now().astimezone().isoformat(timespec='seconds'),
                verification_notice=NOTICE, hardware_validation='not_assessed', game=game,
                summary=dict(category=category, confirmed_question_count=len(history), remaining_questions=number(state.get('remaining_questions'),0,rules.max_questions if rules else 7), duration_seconds=duration, acceptance=public_summary(state)),
                history=history, result=result)


def question(row):
    operator = {'gt':'大于','lt':'小于','eq':'等于'}.get(row['comparison'])
    return '数字%s%s吗？' % (operator,row['number']) if operator and row['number'] is not None else '无效问题字段'


HEADERS = ['局号','玩法','运行模式','阶段','结束分类','结果','结束原因','开始时间','结束时间','时长秒','已确认提问数','剩余提问数','最终猜测','公开牌值','假话次数','核验说明','暂停次数','动作状态','动作成功回执数','动作失败数','动作待收尾数','动作未知数','曾动作降级']


def summary_row(report):
    g, s, r = report['game'], report['summary'], report['result'] or {}
    return [g['game_id'],MODES.get(g['mode'],'未知'),g['runtime_mode'],g['phase'],s['category'],r.get('outcome'),r.get('reason_code'),g['started_at'],g['ended_at'],s['duration_seconds'],s['confirmed_question_count'],s['remaining_questions'],g['final_submission'],r.get('revealed_number'),r.get('lie_count'),NOTICE] + [(s.get('acceptance') or {}).get(k) for k in ('pause_count','motion_status','motion_success_count','motion_failed_count','motion_pending_count','motion_unknown_count','motion_ever_degraded')]


def csv_cell(value):
    if value is None:
        return ''
    if isinstance(value,str) and value.lstrip().startswith(('=','+','-','@')):
        return "'" + value
    return value


def csv_data(headers, rows):
    stream = io.StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow(headers)
    writer.writerows([csv_cell(v) for v in row] for row in rows)
    return stream.getvalue().encode('utf-8-sig')


def export_report(state, format_name):
    report = build_report(state)
    if format_name == 'json':
        return json.dumps(report,ensure_ascii=False,indent=2).encode('utf-8'), 'application/json; charset=utf-8'
    if format_name == 'csv':
        rows = [summary_row(report)+[i,question(q),'是' if q['answer'] is True else '不是' if q['answer'] is False else '未知'] for i,q in enumerate(report['history'],1)]
        return csv_data(HEADERS+['轮次','问题','回答'],rows or [summary_row(report)+['','','']]), 'text/csv; charset=utf-8'
    if format_name != 'md':
        raise ValueError('Unsupported format')
    g, s, r = report['game'], report['summary'], report['result'] or {}
    lines = ['# Roban 公开对局验收记录','',NOTICE,'',
             '- 局号：'+g['game_id'],'- 玩法：'+MODES.get(g['mode'],'未知'),'- 运行模式：'+g['runtime_mode'],
             '- 阶段 / 分类：%s / %s' % (g['phase'],s['category']),
             '- 开始时间：'+(g['started_at'] or '未记录'),'- 结束时间：'+(g['ended_at'] or '尚未结束 / 未记录'),
             '- 结束用时（秒）：'+str(s['duration_seconds'] if s['duration_seconds'] is not None else '不可计算'),
             '- 已确认提问 / 剩余：%s / %s' % (s['confirmed_question_count'],s['remaining_questions']),
             '- 最终猜测：'+str(g['final_submission'] if g['final_submission'] is not None else '未锁定'),
             '- 结果 / 原因：%s / %s' % (r.get('outcome','尚未结束'),r.get('reason_code','—')), '',
             '## 已确认问答','','| 轮次 | 问题 | 回答 |','| --- | --- | --- |']
    for i,q in enumerate(report['history'],1):
        lines.append('| %s | %s | %s |' % (i,question(q),'是' if q['answer'] is True else '不是' if q['answer'] is False else '未知'))
    if not report['history']:
        lines.append('| — | 暂无已确认问答 | — |')
    if report['result']:
        lines += ['', '## 结束后的公开核验','', '- 公开牌值：'+str(r['revealed_number'] if r['revealed_number'] is not None else '未公开'),
                  '- 假话次数：'+str(r['lie_count'] if r['lie_count'] is not None else '未核验')]
    if 'rules' in g:
        rules = g['rules']
        lines += ['', '## 本局确认规则', '',
                  '- 规则版本 / 哈希：%s / %s' % (rules['schema_version'], g['rule_hash']),
                  '- 提问上限 / 说谎额度：%s / %s' % (rules['max_questions'], rules['max_lies']),
                  '- 合法比较：'+ '、'.join(rules['question_types']),
                  '- D 策略：'+g['strategy_policy']]
    a = s.get('acceptance')
    if a:
        lines += ['', '## 本局运行摘要','', '- 暂停次数：'+str(a['pause_count']),
                  '- 动作状态：'+a['motion_status'],
                  '- 动作成功回执 / 失败 / 待收尾 / 未知：%s / %s / %s / %s' % (a['motion_success_count'],a['motion_failed_count'],a['motion_pending_count'],a['motion_unknown_count']),
                  '- 本局曾动作降级：'+('是' if a['motion_ever_degraded'] else '否'),
                  '动作成功仅指模块成功回执，不代表现场动作效果已人工验证。']
    else:
        lines += ['', '## 本局运行摘要','', '旧记录未采集暂停及动作统计，不能按零次或成功补记。']
    lines += ['', '## 验收边界','', '本文件只根据公开状态生成，不包含私密日志、图片或模块内部执行结果。',
              '未统计人工介入、语音准确率、识牌准确率或模块响应耗时，不能推断这些指标。',
              '真实设备验收结论、测试人员、现场观察和视频编号需另行记录。','']
    return '\n'.join(lines).encode('utf-8'), 'text/markdown; charset=utf-8'


def export_summary(states):
    reports = [build_report(state) for state in states]
    return csv_data(HEADERS,[summary_row(report) for report in reports]), 'text/csv; charset=utf-8'
