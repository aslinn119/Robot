"""C V2 boundary acceptance: loopback HTTP, synthetic devices, no team tokens or robot."""
import argparse
import json
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from threading import Thread
from types import SimpleNamespace
from uuid import uuid4
from run_mock_acceptance import Lab, Refusal, ROOT, revision
from network_v1.managed import ManagedCoordinator
from network_v1.transport import create_server
from vendor_d.configured_rules import Rules, COMPARISONS, candidates


class V2Lab(Lab):
    def start(self):
        self.c=ManagedCoordinator(self.tokens,self.temp.name,clock=lambda:self.now,
                                  enable_configurable_rules=True,enable_v2_session=True)
        self.server=create_server(self.c,0,'127.0.0.1')
        self.thread=Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.base='http://127.0.0.1:'+str(self.server.server_port)

    def call(self,path,role='C',body=None,headers=None):
        if role not in self.ids:self.ids[role]=uuid4().hex
        request_headers=dict(headers or {})
        request_headers.setdefault('X-Roban-Instance',self.ids[role])
        return super().call(path,role,body,request_headers)

    def beat(self,role):
        caps={'A':['speech.say','speech.listen'],'B':['vision.capture','registration.confirm'],
              'D':['strategy.decide','strategy.configured_rules.v1','strategy.v2_session.v1']}[role]
        return self.event(role,'module.heartbeat',dict(instance_id=self.ids[role],module_status='ready',active_command_ids=[],capabilities=caps,runtime_mode='mock'))

    def configured(self,q=5,lies=2,mode='player_hides',key=None,enhanced=False,question_types=COMPARISONS):
        rules=Rules(mode,q,lies,question_types)
        body=dict(protocol_version='1.0',mode=mode,runtime_mode='mock',rules=rules.document())
        if enhanced:body['v2_lie_policy']='bounded_seeded'
        self.call('/api/v1/games',body=body,headers={'Idempotency-Key':key or uuid4().hex})
        self.check(self.state()['rule_hash']==rules.digest,'C freezes the exact requested rule hash')
        return rules

    def scripted(self,decision='question',number=5,comparison='gt',command=None):
        cmd=command or self.take('D','strategy');p=cmd['payload']
        rules=Rules.from_document(p['rules']) if 'rules' in p else Rules('player_hides',7,1,COMPARISONS)
        possible=[n for n,_ in candidates(rules,p['history'])]
        result=dict(decision=decision,number=number,comparison=comparison if decision=='question' else None,
                    answer=None,lie_applied=None,candidates=possible,
                    certainty='not_final' if decision=='question' else 'unique' if len(possible)==1 else 'guess')
        self.done(cmd,result)
        return cmd,result

    def reveal_final(self,number=7,card=7,command=None):
        self.scripted('final_submit',number,command=command)
        self.prompt();self.input('confirm');self.capture(card);self.prompt();self.input('confirm')
        self.check(self.state()['phase']=='finished','C settles only after final and reveal confirmations')

    def refuse(self,code,operation):
        try:operation()
        except Refusal as error:self.check(error.code==code,'Request refused with '+code)
        else:self.check(False,'Expected refusal '+code)


def zero_questions(lab):
    lab.configured(0,0);lab.prompt()
    lab.reveal_final()
    s=lab.state();lab.check(not s['history'] and s['remaining_questions']==0,'Zero questions consumes no answer slots')
    lab.check(s['result']['lie_count']==0,'Zero-lie audit is zero')


def lie_budget(lab,excess=False):
    lab.configured();lab.prompt()
    for ordinal in range(5):
        lab.scripted();lab.prompt();lab.input('answer',answer=ordinal >= (3 if excess else 2))
        lab.check(lab.state()['remaining_questions']==4-ordinal,'One committed answer consumes exactly one slot')
    command=lab.take('D','strategy')
    lab.refuse('INVALID_STRATEGY',lambda:lab.scripted(command=command))
    lab.check(lab.state()['remaining_questions']==0,'Over-budget question rejected without extra count')
    lab.reveal_final(number=1 if excess else 7,card=7,command=command)
    result=lab.state()['result']
    lab.check(result['lie_count']==(3 if excess else 2),'Reveal audits actual lies against the card')
    lab.check(result['reason_code']==('EXCESS_LIES' if excess else 'CORRECT_GUESS'),'C applies configured lie budget to settlement')


def pause_resume(lab):
    lab.configured();lab.prompt();lab.scripted();lab.prompt()
    question=lab.state()['locked_question'];listen=lab.take()
    lab.control('pause');lab.control('resume')
    lab.check(lab.state()['paused'],'Explicit resume waits for the real old task terminal')
    lab.fail(listen);lab.prompt()
    lab.check(lab.state()['locked_question']==question,'Resume keeps the same locked question')
    lab.check(lab.state()['remaining_questions']==5,'Pause/resume does not count an answer')
    lab.input('answer',answer=True)
    lab.check(lab.state()['remaining_questions']==4,'Resumed answer counts exactly once')


def early_exit(lab):
    lab.configured();lab.prompt();lab.scripted();lab.prompt()
    lab.input('exit');lab.prompt();lab.input('confirm')
    result=lab.state()['result']
    lab.check(result['outcome']=='exited' and result['revealed_number'] is None,'Exit does not invent a winner or reveal')
    lab.check(result['lie_count'] is None,'No reveal means no verified lie count')


def return_v1(lab):
    lab.configured(enhanced=True);lab.prompt();lab.control('exit')
    lab.create();lab.prompt();s=lab.state()
    lab.check('rules' not in s and s['remaining_questions']==7,'V1 restores seven questions without stale rules')
    cmd=lab.take('D','strategy');p=cmd['payload']
    lab.check(p['max_lies']==1 and 'rules' not in p and 'v2_lie_policy' not in p,'V1 strategy command clears configurable rules and enhanced policy')


def invalid_rules(lab):
    original=Rules('player_hides',5,2,COMPARISONS).document()
    for q,lies in ((0,1),(33,0),(True,0),(5,-1)):
        rule=dict(original,max_questions=q,max_lies=lies)
        body=dict(protocol_version='1.0',mode='player_hides',runtime_mode='mock',rules=rule)
        lab.refuse('INVALID_RULES',lambda:lab.call('/api/v1/games',body=body,headers={'Idempotency-Key':uuid4().hex}))
        lab.check(lab.state() is None,'Invalid rules do not create a partial game')
    key=uuid4().hex;lab.configured(key=key)
    gid=lab.state()['game_id']
    changed=dict(protocol_version='1.0',mode='player_hides',runtime_mode='mock',rules=Rules('player_hides',6,2,COMPARISONS).document())
    lab.refuse('REQUEST_CONFLICT',lambda:lab.call('/api/v1/games',body=changed,headers={'Idempotency-Key':key}))
    lab.check(lab.state()['game_id']==gid and lab.state()['remaining_questions']==5,'Retry key cannot rewrite frozen rules')


def suggestion(lab,accept):
    # Real D operator selection method with a synthetic proposal; not a test of recommendation quality.
    sys.path.insert(0,str(ROOT.parents[1]/'robot_strategy/src'))
    from robot_strategy.team_agent import RefereeClient
    from robot_strategy.v2_session.operator import SessionOperator
    operator=SessionOperator(RefereeClient(lab.base,lab.tokens['C']),Path(lab.temp.name)/'operator',log=lambda _:None)
    old=Rules('player_hides',5,2,COMPARISONS);new=Rules('player_hides',6,2,COMPARISONS)
    review=SimpleNamespace(player_id=operator.player_id,rules=old,recommendation={'rules':new})
    operator.last_review=review
    selected=operator.next_rules(review,accept)
    operator.start(selected)
    expected=new if accept else old;s=lab.state()
    lab.check(selected==expected,'Explicit accept/reject chooses the expected next rules')
    lab.check(s['rules']==expected.document() and s['rule_hash']==expected.digest,'C actually starts the selected rule, not only a UI suggestion')


def upper_bound(lab):
    lab.configured(32,32);lab.prompt();lab.scripted();lab.prompt();lab.input('answer',answer=False)
    # Export returns a public JSON document directly, rather than an API envelope.
    from urllib.request import urlopen
    with urlopen(lab.base+'/api/v1/games/'+lab.state()['game_id']+'/export?format=json',timeout=5) as response:
        report=json.load(response)
    lab.check(report['summary']['remaining_questions']==31,'Public report retains values above the V1 seven-question limit')
    lab.check(report['game']['rules']['max_lies']==32,'Upper-bound lie budget is retained in report')
    lab.reveal_final()
    lab.check(lab.state()['result']['lie_count']==1,'Upper-bound rules still audit the actual synthetic lie')


def restricted_questions(lab):
    lab.configured(question_types=('eq',));lab.prompt();command=lab.take('D','strategy')
    lab.refuse('INVALID_STRATEGY',lambda:lab.scripted(command=command))
    lab.check(lab.state()['remaining_questions']==5,'Disallowed comparison never consumes a question')
    lab.scripted(number=7,comparison='eq',command=command);lab.prompt();lab.input('answer',answer=True)
    lab.check(lab.state()['remaining_questions']==4,'Allowed comparison retries and counts once')


def robot_lies(lab):
    lab.configured(mode='robot_hides');lab.capture()
    cmd=lab.take('B');p=cmd['payload'];lab.done(cmd,dict(candidate_id=p['candidate_id'],candidate_version=p['candidate_version'],confirmed=True));lab.prompt()
    for ordinal in range(3):
        lab.input('question',number=5,comparison='gt');cmd=lab.take('D','strategy')
        lab.check(cmd['payload']['lies_used']==ordinal and cmd['payload']['max_lies']==2,'C sends the actual accumulated lie usage')
        wrong=dict(decision='answer',comparison=None,number=None,answer=False,lie_applied=True,candidates=[],certainty='not_final')
        if ordinal==2:
            lab.refuse('INVALID_STRATEGY',lambda:lab.done(cmd,wrong))
            lab.check(lab.state()['remaining_questions']==3,'Rejected third lie rolls back count')
            lab.done(cmd,dict(wrong,answer=True,lie_applied=False))
        else:lab.done(cmd,wrong)
        lab.prompt()
    lab.input('final_submit',number=7);lab.prompt();lab.input('confirm')
    lab.check(lab.state()['result']['lie_count']==2,'Robot-hides settlement retains exactly the allowed two lies')


CASES=[('zero_questions','零问零谎直接最终猜测',zero_questions),('two_lies','五问两谎正常核验',lie_budget),('excess_lies','五问超过两谎判无效',lambda l:lie_budget(l,True)),('pause_resume','暂停恢复保持原题与计次',pause_resume),('early_exit','退出不误判胜负或核谎',early_exit),('return_v1','增强规则切回原版清理状态',return_v1),('invalid_rules','非法规则与规则冻结防改写',invalid_rules),('reject_suggestion','拒绝合成建议保持原规则',lambda l:suggestion(l,False)),('accept_suggestion','接受合成建议实际开新规则局',lambda l:suggestion(l,True)),('robot_lies','机器人藏牌不可超额说谎',robot_lies),('upper_bound','三十二问三十二谎上限及导出',upper_bound),('restricted_questions','限制问法不消耗非法提问',restricted_questions)]


def run_cases():
    rows=[]
    for name,title,case in CASES:
        lab=None;started=time.monotonic();row=dict(name=name,title=title,status='failed',checks=[],error=None)
        try:
            lab=V2Lab();case(lab);row['status']='passed'
        except Exception as error:
            # No request bodies, role tokens, synthetic private values, or traceback in public reports.
            row['error']=str(error) if isinstance(error,(AssertionError,Refusal)) else type(error).__name__
        finally:
            if lab:
                row['checks']=lab.check_results
                try:lab.close()
                except Exception as error:
                    row['status']='failed';row['error']='Cleanup failed: '+type(error).__name__
            row['duration_seconds']=round(time.monotonic()-started,3);rows.append(row)
        print(row['status'].upper(),name,flush=True)
    return rows


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path);args=parser.parse_args()
    rows=run_cases();out=args.output or ROOT/'runtime/v2_boundary_acceptance'/datetime.now().strftime('%Y%m%d_%H%M%S_%f');out.mkdir(parents=True,exist_ok=True)
    passed=sum(r['status']=='passed' for r in rows)
    report=dict(schema='roban.c_v2_boundary.v1',runtime_mode='mock',hardware_verified=False,revision=revision(),summary=dict(passed=passed,failed=len(rows)-passed),cases=rows,
                limits=['Loopback random port only; synthetic A/B/D tasks; no real team credentials.','Suggestion input is synthetic; real D selection method and C start are checked, not recommendation quality.','No real ASR, vision, motion, autonomous fairness, or abnormal-game recap verification.'])
    (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    lines=['# C V2 自动边界验收','',f'通过 {passed}/{len(rows)}；失败 {len(rows)-passed}。','', '全部为隔离 mock；不连接机器人、正式裁判或读取团队令牌。建议样本为合成输入，验收 D 接受/拒绝选择方法与 C 实际开局，不评价推荐算法。','', '| 场景 | 结果 | 检查点 |','|---|---|---|']
    lines += [f"| {r['title']} | {r['status']} | {len(r['checks'])} |" for r in rows]
    for r in rows:
        lines += ['', '## '+r['title']]+['- '+x['description']+': '+('通过' if x['passed'] else '失败') for x in r['checks']]
        if r['error']:lines+=['- 错误：'+r['error']]
    (out/'report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8');print('Reports:',out)
    return 0 if passed==len(rows) else 1

if __name__=='__main__':sys.exit(main())
