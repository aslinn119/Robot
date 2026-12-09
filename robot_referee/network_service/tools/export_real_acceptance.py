"""Export whitelisted C journal acceptance facts; no server control and no raw payload export."""
import argparse,csv,io,json,sys
from collections import Counter
from datetime import datetime
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def summarize(journal):
    states=dict(journal.get('archives',{}));current=(journal.get('current') or {}).get('state')
    if current:states[current['game_id']]=current
    events=journal.get('diagnostic_events',[]);rows=[]
    for s in sorted(states.values(),key=lambda s:s.get('started_at','')):
        result=s.get('result') or {};gid=s.get('game_id');diag=[r for r in events if r.get('game_id')==gid]
        ended=s.get('phase')=='finished';outcome=result.get('outcome') if ended else None
        normal=ended and outcome in ('guesser_win','hider_win')
        elapsed=None
        if normal:
            try:
                duration=(datetime.fromisoformat(s['ended_at'])-datetime.fromisoformat(s['started_at'])).total_seconds()
                if duration>=0:elapsed=round(duration,3)
            except (ValueError,KeyError,TypeError):pass
        motion=[r for r in diag if r.get('kind')=='task.result' and r.get('command_type')=='motion.execute']
        # Count each command only once; an old-epoch completion is not a game-applied action.
        motion_by_id={r['command_id']:r for r in motion if r.get('command_id')}
        row=dict(game_id=gid,mode=s.get('mode'),runtime_mode=s.get('runtime_mode'),phase=s.get('phase'),
                 started_at=s.get('started_at'),ended_at=s.get('ended_at') if ended else None,
                 questions=len(s.get('history',[])),normal_completion=normal,outcome=outcome,
                 reason=result.get('reason_code') if ended else None,duration_seconds=elapsed,
                 audited_lie_count=result.get('lie_count') if normal else None,
                 diagnostics_available=bool(diag),pauses=sum(r.get('kind')=='paused' for r in diag) if diag else None,
                 resumes=sum(r.get('kind')=='resume' for r in diag) if diag else None,
                 motion_success_applied=sum(r.get('status')=='succeeded' and r.get('disposition')=='applied' for r in motion_by_id.values()),
                 motion_success_ignored=sum(r.get('status')=='succeeded' and r.get('disposition')=='ignored_for_game' for r in motion_by_id.values()),
                 physical_motion_verified=False)
        rows.append(row)
    real=[r for r in rows if r['runtime_mode']=='robot'];normal=[r for r in real if r['normal_completion']]
    counts=Counter(r['outcome'] or 'active' for r in real)
    return dict(format_version=1,generated_at=datetime.now().astimezone().isoformat(timespec='seconds'),
                evidence_type='C_JOURNAL_OBSERVATION',hardware_certification=False,
                summary=dict(all_records=len(rows),robot_records=len(real),mock_records=sum(r['runtime_mode']=='mock' for r in rows),
                             robot_normal_completions=len(normal),robot_guesses_normal=sum(r['mode']=='player_hides' for r in normal),
                             player_guesses_normal=sum(r['mode']=='robot_hides' for r in normal),robot_outcomes=dict(counts)),games=rows)

def markdown(report):
    s=report['summary'];normal=[r for r in report['games'] if r['runtime_mode']=='robot' and r['normal_completion']]
    lines=['# C 模块真实对局验收记录','','依据 C 日志中的公开对局字段与诊断事件整理；不包含令牌、私密牌值、语音原文、图片或特征数据。',
           '记录中的 robot 表示对局配置，日志与回执不能独立证明声学识别质量或动作物理效果；需结合现场观察/录像。','',f"整理时间：{report['generated_at']}",'',
           f"共 {s['all_records']} 条记录：robot 配置 {s['robot_records']} 条，mock 配置 {s['mock_records']} 条。",
           f"robot 正常完局 {s['robot_normal_completions']} 条，其中机器人猜牌 {s['robot_guesses_normal']} 条，玩家猜牌 {s['player_guesses_normal']} 条。",
           '主动退出、服务中断和未结束记录单独列出，不把它们算作正常完局，也不据此计算模型识别成功率。','',
           '## 正常完局明细','','| 局号 | 玩法 | 开始时间 | 提问次数 | 耗时/秒 | 核验不一致次数 | 暂停/恢复 | 有效动作成功回执/旧代次隔离 |',
           '|---|---|---|---:|---:|---:|---|---|']
    mode={'player_hides':'机器人猜牌','robot_hides':'玩家猜牌'}
    for r in normal:
        pause='无诊断记录' if not r['diagnostics_available'] else f"{r['pauses']}/{r['resumes']}"
        lines.append(f"| {r['game_id']} | {mode.get(r['mode'],r['mode'])} | {r['started_at']} | {r['questions']} | {r['duration_seconds']} | {r['audited_lie_count']} | {pause} | {r['motion_success_applied']}/{r['motion_success_ignored']} |")
    lines+=['','“核验不一致次数”按最终揭牌与已提交答案计算，不推断玩家是否故意说假话；也不能仅凭此归责语音识别。耗时只对正常结束且时间戳有效的记录计算。缺少诊断记录时不把暂停次数补成零。','',
            '## 已结束但非正常胜负的真实设备记录','','| 局号 | 玩法 | 结果 | 原因 | 提问次数 |','|---|---|---|---|---:|']
    for r in report['games']:
        if r['runtime_mode']=='robot' and not r['normal_completion']:
            lines.append(f"| {r['game_id']} | {mode.get(r['mode'],r['mode'])} | {r['outcome'] or r['phase']} | {r['reason'] or '—'} | {r['questions']} |")
    lines+=['','## 验收判断与待办','','- 机器人猜牌：已有真实设备模式正常完局记录，可作为 C 流程完成的证据；不扩大为所有场景都稳定。',
            '- 玩家猜牌：若上表正常完局数量为零，则仍待换模型后的完整实机验收，模拟测试不能替代。',
            '- 暂停恢复：仅对最终正常完成且日志确有 pause/resume 的局，标记“恢复后完成”，不推断无记录的故障。',
            '- 动作：applied 的成功回执证明 C 接收并应用该终态；ignored_for_game 的成功回执只释放旧任务，不算本局有效动作。关节起止、回正与语音同步需现场录像/观察。',
            '- 本记录整理工具只读日志，不启动 A/B/D、不操作当前裁判、不更新 A 的分支或模型。','',
            '## 模拟测试的区分','','mock 对局保留在 JSON/CSV 中，但不混入上面的实机完局表。独立模拟验收报告另行保存，验证软件流程，不能证明真实麦克风、相机和动作质量。']
    return '\n'.join(lines)+'\n'

def main():
    p=argparse.ArgumentParser(description='只读整理 C 对局验收记录，排除私密输入')
    p.add_argument('--journal',type=Path,default=ROOT/'runtime/network_private/network_private.json')
    p.add_argument('--output',type=Path,default=None)
    a=p.parse_args();report=summarize(json.loads(a.journal.read_text(encoding='utf-8')))
    out=a.output or ROOT/'runtime/real_acceptance'/datetime.now().strftime('%Y%m%d_%H%M%S');out.mkdir(parents=True,exist_ok=True)
    (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    (out/'report.md').write_text(markdown(report),encoding='utf-8')
    stream=io.StringIO(newline='');fields=list(report['games'][0]) if report['games'] else ['game_id','runtime_mode','phase']
    writer=csv.DictWriter(stream,fieldnames=fields);writer.writeheader();writer.writerows(report['games'])
    with (out/'games.csv').open('w',encoding='utf-8-sig',newline='') as target:target.write(stream.getvalue())
    print(json.dumps(report['summary'],ensure_ascii=False));print('Reports:',out)
if __name__=='__main__':main()
