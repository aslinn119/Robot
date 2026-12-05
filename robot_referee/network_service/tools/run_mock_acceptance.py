"""Isolated HTTP acceptance. Synthetic A/B, bundled D strategy; no robot connection."""
import argparse, base64, hashlib, io, json, secrets, subprocess, sys, tempfile, time
from datetime import datetime
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from PIL import Image
from network_v1.managed import ManagedCoordinator
from network_v1.transport import create_server
from network_v1.d_strategy_adapter import decide

class Refusal(Exception):
    def __init__(self,status,code):self.status,self.code=status,code;super().__init__(f'HTTP {status} {code}')

class Lab:
    def __init__(self):
        self.temp=tempfile.TemporaryDirectory(prefix='roban-mock-acceptance-')
        self.tokens={r:secrets.token_hex(24) for r in 'ABCD'}
        self.ids={r:uuid4().hex for r in 'ABD'};self.now=100.;self.checks=[];self.check_results=[];self.calls=0
        self.start()
        for r in 'ABD':self.beat(r)
    def start(self):
        self.c=ManagedCoordinator(self.tokens,self.temp.name,clock=lambda:self.now)
        self.server=create_server(self.c,0,'127.0.0.1')
        self.thread=Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.base='http://127.0.0.1:'+str(self.server.server_port)
    def stop_server(self):
        self.server.shutdown();self.server.server_close();self.thread.join(timeout=3)
    def close(self):self.stop_server();self.temp.cleanup()
    def call(self,path,role='C',body=None,headers=None):
        self.calls+=1
        h={'Authorization':'Bearer '+self.tokens[role],'Content-Type':'application/json'};h.update(headers or {})
        req=Request(self.base+path,data=None if body is None else json.dumps(body).encode(),headers=h)
        try:
            with urlopen(req,timeout=5) as r:return json.load(r)
        except HTTPError as e:
            data=json.load(e);raise Refusal(e.code,data.get('code','HTTP_ERROR')) from None
    def check(self,condition,message):
        self.check_results.append(dict(description=message,expected=True,actual=bool(condition),passed=bool(condition)))
        if not condition:raise AssertionError(message)
        self.checks.append(message)
    def state(self):return self.call('/api/v1/state/public')['data']['state']
    def event(self,role,kind,payload,cmd=None,rid=None):
        e=dict(protocol_version='1.0',request_id=rid or uuid4().hex,source=role,event_type=kind,payload=payload,command_id=cmd['command_id'] if cmd else None,game_id=cmd['game_id'] if cmd else None,input_epoch=cmd['input_epoch'] if cmd else None)
        return self.call('/api/v1/events',role,e,{'X-Roban-Instance':self.ids.get(role,'')})
    def beat(self,r):
        caps={'A':['speech.say','speech.listen'],'B':['vision.capture','registration.confirm'],'D':['strategy.decide']}[r]
        return self.event(r,'module.heartbeat',dict(instance_id=self.ids[r],module_status='ready',active_command_ids=[],capabilities=caps,runtime_mode='mock'))
    def create(self,mode='player_hides'):
        return self.call('/api/v1/games',body=dict(protocol_version='1.0',mode=mode,runtime_mode='mock'),headers={'Idempotency-Key':uuid4().hex})
    def take(self,r='A',lane='main'):
        cmd=self.call(f'/api/v1/modules/{r}/commands/next?lane={lane}',r)['data']['command']
        if cmd is None:raise AssertionError(f'{r}/{lane} expected a queued command')
        self.event(r,'task.accepted',{},cmd);self.event(r,'task.started',{},cmd);return cmd
    def done(self,cmd,result,rid=None):return self.event(cmd['target'],'task.result',dict(status='success',result=result,error=None),cmd,rid)
    def fail(self,cmd,code='CANCELLED'):return self.event(cmd['target'],'task.result',dict(status='cancelled',result=None,error=dict(code=code,message='synthetic cancellation')),cmd)
    def prompt(self):
        cmd=self.take();self.check(cmd['command_type']=='speech.say','A mock acknowledges speech completion');self.done(cmd,dict(spoken=True));return cmd
    def input(self,intent,answer=None,number=None,comparison=None,correction=None,rid=None):
        cmd=self.take();p=cmd['payload']
        result=dict(intent=intent,answer=answer,number=number,comparison=comparison,pending_id=p['pending_id'],pending_version=p['pending_version'],question_id=p['question_id'],utterance='SCRIPTED_MOCK_INPUT',parser='manual_mock',reason='ambiguous' if intent=='unsupported' else None)
        if intent=='correct_answer':result['correction_question_id']=correction
        return cmd,result,self.done(cmd,result,rid)
    def control(self,action):
        s=self.state();e=dict(protocol_version='1.0',request_id=uuid4().hex,source='C',event_type='control.'+action,game_id=s['game_id'],input_epoch=s['input_epoch'],command_id=None,payload={'confirmed':True} if action=='exit' else {})
        return self.call('/api/v1/events',body=e)
    def capture(self,value=7):
        cmd=self.take('B');image=io.BytesIO();Image.new('RGB',(16,16),'white').save(image,'JPEG')
        body=dict(protocol_version='1.0',game_id=cmd['game_id'],command_id=cmd['command_id'],input_epoch=cmd['input_epoch'],mime_type='image/jpeg',image_base64=base64.b64encode(image.getvalue()).decode())
        evidence=self.call('/api/v1/evidence','B',body,{'Idempotency-Key':uuid4().hex})['data']
        self.done(cmd,dict(purpose=cmd['payload']['purpose'],value=value,marker_id=value-1,consistent_frames=3,frame_seq=1,captured_at=datetime.now().astimezone().isoformat(timespec='seconds'),evidence_id=evidence['evidence_id']))
    def strategy(self):
        cmd=self.take('D','strategy')
        if cmd['payload']['mode']=='player_hides':self.check('secret' not in cmd['payload'],'D guess input does not contain hidden card')
        result=decide(cmd['payload'],cmd['game_id']);self.done(cmd,result);return result
    def question(self):
        result=self.strategy();self.check(result['decision']=='question','D proposes a question');self.prompt();return self.state()['locked_question']
    def opening(self):self.create();self.prompt()

def player_game(lab,lie_round=None):
    lab.opening();n=0
    for _ in range(9):
        result=lab.strategy()
        if result['decision']=='question':
            lab.prompt();q=lab.state()['locked_question'];n+=1
            truth={'gt':7>q['number'],'lt':7<q['number'],'eq':7==q['number']}[q['comparison']]
            lab.input('answer',answer=(not truth if n==lie_round else truth))
            lab.check(lab.state()['remaining_questions']==7-n,'Each clear answer consumes exactly one question')
        else:
            lab.check(result['decision']=='final_submit','D proposes a final guess');lab.prompt();lab.input('confirm');lab.capture();lab.prompt();lab.input('confirm');break
    s=lab.state();lab.check(s['phase']=='finished','Game reaches finished via reveal confirmation')
    lab.check(s['result']['outcome']=='guesser_win','Bundled D guesses synthetic card 7 correctly')
    lab.check(s['result']['lie_count']==(1 if lie_round else 0),'Referee audits the simulated lie count')
    lab.check(n<=7,'Question budget is respected')

def robot_game(lab):
    lab.create('robot_hides');lab.capture();cmd=lab.take('B');lab.done(cmd,dict(candidate_id=cmd['payload']['candidate_id'],candidate_version=cmd['payload']['candidate_version'],confirmed=True))
    speech=lab.prompt();lab.check('7' not in speech['payload']['text'],'Opening public speech hides the registered card')
    lab.input('question',number=5,comparison='gt');lab.prompt();lab.input('confirm');lab.strategy();lab.prompt()
    lab.input('final_submit',number=7);lab.prompt();lab.input('confirm');s=lab.state()
    lab.check(s['phase']=='finished' and s['result']['outcome']=='guesser_win','Player guess flow ends with correct synthetic card')

def correction(lab):
    lab.opening();lab.question();lab.input('answer',answer=True);previous=lab.state()['history'][-1]['question_id'];lab.question()
    lab.input('correct_answer',answer=False,correction=previous);s=lab.state()
    lab.check(s['remaining_questions']==6 and len(s['history'])==1,'Correction does not consume another question')
    lab.check(s['history'][-1]['answer'] is False,'Previous answer is updated')
    lab.prompt();cmd=lab.take('D','strategy');lab.check(cmd['payload']['history'][-1]['answer'] is False,'Next strategy receives corrected history')

def ordinary_no(lab):
    lab.opening();lab.question();lab.input('answer',answer=True);lab.question();lab.input('answer',answer=False)
    lab.check([q['answer'] for q in lab.state()['history']]==[True,False],'Bare no answers current question, not previous one')

def duplicate(lab):
    lab.opening();lab.question();rid=uuid4().hex;cmd,r,_=lab.input('answer',answer=True,rid=rid);response=lab.done(cmd,r,rid)
    lab.check(response['replayed'] is True,'Duplicate event receives replay acknowledgement')
    lab.check(lab.state()['remaining_questions']==6 and len(lab.state()['history'])==1,'Duplicate answer is counted once')

def ambiguous(lab):
    lab.opening();lab.question();lab.input('unsupported');lab.check(lab.state()['remaining_questions']==7,'Unclear answer does not consume budget');lab.prompt();lab.input('answer',answer=True);lab.check(lab.state()['remaining_questions']==6,'Clear retry commits once')

def pause_resume(lab):
    lab.opening();lab.question();old=lab.take();lab.control('pause')
    try:lab.control('resume');raise AssertionError('Resume unexpectedly accepted busy executor')
    except Refusal as e:lab.check(e.code=='EXECUTOR_NOT_IDLE','Resume is blocked until terminal acknowledgement')
    lab.fail(old);control=lab.take();lab.fail(control);lab.control('resume');lab.prompt();s=lab.state()
    lab.check(not s['paused'] and s['remaining_questions']==7,'Resume preserves question budget after cancellation')

def finish_new(lab):
    lab.opening();lab.question();cmd=lab.take();lab.control('exit');lab.fail(cmd);lab.prompt();lab.create()
    lab.check(lab.state()['phase']=='waiting_strategy','End then create works without module reset')
    lab.check(len(lab.c.retired_instances)==0,'Online module identities are preserved between games')

def restart(lab):
    old=dict(lab.ids);lab.stop_server();lab.start()
    lab.check(set(lab.call('/api/v1/health')['data']['modules'].values())=={'offline'},'C restart begins with all modules offline')
    for role in 'ABD':
        try:lab.beat(role);raise AssertionError('Old instance unexpectedly accepted')
        except Refusal as e:lab.check(e.code=='INSTANCE_RETIRED',role+' old instance is rejected')
        lab.ids[role]=uuid4().hex;lab.beat(role)
    lab.check(set(lab.call('/api/v1/health')['data']['modules'].values())=={'ready'},'Fresh ABD instances reconnect successfully')

CASES=[('robot_guesses_truthful','机器人猜牌：全真回答',lambda l:player_game(l)),('robot_guesses_one_lie','机器人猜牌：一次模拟假话',lambda l:player_game(l,1)),('player_guesses','玩家猜牌：合成识牌及私密确认',robot_game),('answer_correction','显式改口：不重复计次并更新策略历史',correction),('bare_no','单独否定回答当前题',ordinary_no),('duplicate_answer','重复回执只计次一次',duplicate),('unclear_answer','不明确回答重试不扣次数',ambiguous),('pause_resume','暂停：模拟终态回执到达后恢复',pause_resume),('finish_new_game','结束后直接新局，无需模块复位',finish_new),('restart_reconnect','C 重启后强制三端新实例重连',restart)]

def revision():
    def git(*args):
        try:return subprocess.check_output(['git','-C',str(ROOT),*args],stderr=subprocess.DEVNULL,timeout=5).decode().strip()
        except (OSError,subprocess.SubprocessError):return 'unavailable'
    h=hashlib.sha256()
    files=sorted((ROOT/'src').rglob('*.py'))+[Path(__file__).resolve()]
    for p in files:h.update(p.relative_to(ROOT).as_posix().encode()+b'\0'+p.read_bytes())
    return dict(checkout_commit=git('rev-parse','HEAD'),worktree_status=git('status','--porcelain'),source_sha256=h.hexdigest(),note='Source hash identifies actual deployed Python files; checkout commit alone may be older than Z-drive updates.')

def main():
    parser=argparse.ArgumentParser(description='Isolated C acceptance using loopback ephemeral HTTP; no robot access')
    parser.add_argument('--output',type=Path,help='Report directory (default runtime/mock_acceptance/timestamp)')
    args=parser.parse_args();stamp=datetime.now().astimezone().strftime('%Y%m%d_%H%M%S_%f');out=args.output or ROOT/'runtime/mock_acceptance'/stamp
    out.mkdir(parents=True,exist_ok=True);rows=[];started=datetime.now().astimezone().isoformat(timespec='seconds')
    for ident,title,scenario in CASES:
        begin=time.monotonic();lab=None;row=dict(id=ident,title=title,status='failed',checks=[])
        try:
            lab=Lab();scenario(lab);row['status']='passed'
        except Exception as e:row['error']=f'{type(e).__name__}: {e}'[:300]
        finally:
            if lab:
                row.update(checks=lab.checks,check_results=lab.check_results,http_requests=lab.calls)
                try:
                    st=lab.state() or {};result=st.get('result') or {}
                    row['observed_final_state']={k:st.get(k) for k in ('mode','phase','paused','remaining_questions')}
                    row['observed_final_state'].update(committed_answers=len(st.get('history',[])),outcome=result.get('outcome'),lie_count=result.get('lie_count'))
                except Exception:row['observed_final_state']=None
                lab.close()
        row['duration_seconds']=round(time.monotonic()-begin,3);rows.append(row);print(row['status'].upper(),ident)
    report=dict(format_version=1,validation='SIMULATED_SOFTWARE_ONLY',hardware_verified=False,asr_verified=False,transport='127.0.0.1 ephemeral HTTP; no robot or external server',started_at=started,finished_at=datetime.now().astimezone().isoformat(timespec='seconds'),revision=revision(),summary=dict(total=len(rows),passed=sum(r['status']=='passed' for r in rows),failed=sum(r['status']!='passed' for r in rows)),cases=rows)
    (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    lines=['# C 独立模拟验收报告','','**仅模拟软件验收，不代表真实语音、视觉或机器人动作通过。**','',f"执行时间：{report['started_at']}",f"通过 {report['summary']['passed']} / {len(rows)}；失败 {report['summary']['failed']}。",'',f"检出提交：`{report['revision']['checkout_commit']}`",f"实际源码 SHA256：`{report['revision']['source_sha256']}`",'','A 为脚本化回答/播报回执，B 为合成 JPEG 与卡牌结果，D 使用仓库内策略。服务仅绑定本机随机端口，不读取团队令牌，不连接正式 8780。','','| 用例 | 结果 | 检查点数 | 耗时（秒） |','|---|---|---:|---:|']
    lines += [f"| {r['title']} | {r['status']} | {len(r['checks'])} | {r['duration_seconds']} |" for r in rows]
    for r in rows:
        lines += ['', '## '+r['title'], '', '结果：'+r['status']]+[f"- {'通过' if x['passed'] else '失败'}：{x['description']}；预期={x['expected']}，实际={x['actual']}" for x in r.get('check_results',[])]
        if r.get('error'):lines+=['- 错误：'+r['error']]
    (out/'report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8');print('Reports:',out)
    return 0 if report['summary']['failed']==0 else 1
if __name__=='__main__':sys.exit(main())
