import test from 'node:test';
import assert from 'node:assert/strict';
import {pendingText,resultText,controlEvent,resetEvent,allowedControls} from '../web/console/model.mjs';

test('private registration and early result fields never appear in display text', () => {
  assert.equal(pendingText({kind:'register',number:9}),'私密识牌确认中，牌值不公开。');
  assert.equal(resultText({phase:'waiting_question',result:{outcome:'guesser_win',revealed_number:9,lie_count:1}}),'');
});
test('finished results may reveal the final public audit', () => {
  assert.match(resultText({phase:'finished',result:{outcome:'guesser_win',revealed_number:7,lie_count:1}}),/真实数字 7/);
});
test('controls bind the latest game and epoch, while historical views stay read-only', () => {
  const state={game_id:'a'.repeat(32),input_epoch:3,phase:'paused',paused:true};
  const event=controlEvent('resume',state,'b'.repeat(32));
  assert.equal(event.input_epoch,3);assert.equal(event.game_id,state.game_id);
  assert.deepEqual(allowedControls(state,true,true),{create:false,pause:false,resume:false,exit:false});
  assert.equal(allowedControls(state,true).resume,true);
  assert.equal(allowedControls(state,false).resume,false);
});
test('module reset without an active game uses null bindings and explicit idle acknowledgement', () => {
  const event=resetEvent('D','d'.repeat(32),{phase:'finished',game_id:'a'.repeat(32)},'e'.repeat(32));
  assert.equal(event.game_id,null);assert.equal(event.input_epoch,null);
  assert.equal(event.payload.confirmed_idle,true);
  assert.throws(() => resetEvent('C','d'.repeat(32),null,'e'.repeat(32)));
});
import {recoveryDiagnostics,recoveryFailureVisible} from '../web/console/model.mjs';
const paused={game_id:'g',input_epoch:2,phase:'paused',paused:true,runtime_mode:'robot'};
const readyOperator=()=>({robot_enabled:true,blocking_tasks:[],modules:{A:{instance_id:'a',module_status:'ready',runtime_mode:'robot',capabilities:['speech.say','speech.listen'],active_command_ids:[]},B:{instance_id:'b',module_status:'ready',runtime_mode:'robot',capabilities:['vision.capture','registration.confirm'],active_command_ids:[]},D:{instance_id:'d',module_status:'ready',runtime_mode:'mock',capabilities:['strategy.decide'],active_command_ids:[]}}});
test('ready robot modules including pure mock strategy permit explicit recovery',()=>{
 const d=recoveryDiagnostics(paused,readyOperator(),{modules:{A:'ready',B:'ready',D:'ready'}});
 assert.equal(d.blocked,false);assert.match(d.summary,/可重试恢复/);
});
test('unknown executor stays a blocker even when heartbeat says ready',()=>{
 const o=readyOperator();o.blocking_tasks=[{target:'A',command_type:'speech.listen',command_id:'task-123',executor_state:'unknown',status:'expired'}];
 const d=recoveryDiagnostics(paused,o,{modules:{A:'ready',B:'ready',D:'ready'}});
 assert.equal(d.blocked,true);assert.match(d.items[0].text,/task-123/);assert.match(d.items[0].action,/人工核对设备空闲/);
});
test('busy speech explains terminal acknowledgement rather than declaring a fault',()=>{
 const o=readyOperator();o.blocking_tasks=[{target:'A',command_type:'speech.say',command_id:'say-1',executor_state:'busy',status:'running'}];
 const d=recoveryDiagnostics(paused,o,{modules:{A:'ready',B:'ready',D:'ready'}});
 assert.match(d.items[0].text,/播报：等待结束回执/);assert.match(d.items[0].action,/ready 不能代替任务终态/);
});
test('offline and wrong modes have role-specific recovery instructions',()=>{
 const o=readyOperator();o.modules.B.runtime_mode='mock';
 const d=recoveryDiagnostics(paused,o,{modules:{A:'offline',B:'ready',D:'ready'}});
 assert.equal(d.blocked,true);assert.ok(d.items.some(i=>i.text.includes('A 模块离线')));assert.ok(d.items.some(i=>i.text.includes('B 运行模式')));
});
test('mock offline warning does not invent a server readiness gate',()=>{
 const o=readyOperator();delete o.modules.B;
 const d=recoveryDiagnostics({...paused,runtime_mode:'mock'},o,{modules:{A:'ready',B:'offline',D:'ready'}});
 assert.equal(d.blocked,false);assert.equal(d.items[0].blocking,false);
});
test('disconnect and missing operator diagnostics are explicitly unknown',()=>{
 assert.equal(recoveryDiagnostics(paused,null,null,false).blocked,true);
 assert.match(recoveryDiagnostics(paused,null,null).items[0].action,/解锁/);
});
test('diagnosis disappears for resumed games and completed history',()=>{
 assert.equal(recoveryDiagnostics({...paused,paused:false,phase:'waiting_answer'},readyOperator(),{}).visible,false);
 assert.equal(recoveryDiagnostics({...paused,phase:'finished'},readyOperator(),{}).visible,false);
});
test('resume rejection belongs only to same paused game, epoch and service',()=>{
 const f={gameId:'g',epoch:2,serverId:'s',message:'test'};
 assert.equal(recoveryFailureVisible(f,paused,'s'),true);
 for(const [state,server] of [[{...paused,paused:false},'s'],[{...paused,input_epoch:3},'s'],[{...paused,game_id:'other'},'s'],[paused,'new']]) assert.equal(recoveryFailureVisible(f,state,server),false);
});
import {diagnosticEventText} from '../web/console/model.mjs';
test('timeline describes pause cause and exact binding differences',()=>{
 const text=diagnosticEventText({kind:'result_rejected',module:'A',code:'STALE_INPUT',input_epoch:9,command_epoch:8,command_id:'task1',differences:[{field:'result.question_id',expected:'qid',actual:null}]});
 assert.match(text,/回执被拒绝/);assert.match(text,/原任务代次 8/);assert.match(text,/回执=null/);
 assert.match(diagnosticEventText({kind:'paused',reason:'MODULE_OFFLINE',modules:['A','D']}),/模块心跳离线/);
});
import {nextStep,preflight} from '../web/console/model.mjs';
test('next actor follows phase, speech and motion without exposing private card',()=>{
 const s={game_id:'g',phase:'waiting_answer',paused:false};
 assert.match(nextStep(s,{}).title,/直接回答/);
 assert.equal(nextStep(s,{blocking_tasks:[{game_id:'g',command_type:'speech.say'}]}).owner,'A / 机器人');
 assert.equal(nextStep(s,{blocking_tasks:[{game_id:'g',command_type:'motion.execute'}]}).owner,'D / 机器人');
 assert.match(nextStep({...s,phase:'reveal_capture'},{}).title,/最初藏/);
 assert.match(nextStep({...s,phase:'registration_confirm',secret:9},{}).title,/私密界面/);
});
test('requested resume disables repeated resume and enables keep paused',()=>{
 const s={game_id:'g',phase:'paused',paused:true,resume_requested:true};
 assert.equal(allowedControls(s,true).resume,false);assert.equal(allowedControls(s,true).pause,true);
 assert.match(nextStep(s,{}).title,/正在收尾/);
});
test('preflight requires real motion capability and mode, not just ready heartbeats',()=>{
 const o=readyOperator();o.motion_enabled=true;
 const data={state:null,operator:o,health:{modules:{A:'ready',B:'ready',D:'ready'}},connected:true,runtimeMode:'robot'};
 assert.equal(preflight(data).ready,false);
 o.modules.D.capabilities.push('motion.execute');o.modules.D.runtime_mode='robot';
 assert.equal(preflight(data).ready,true);
 o.blocking_tasks=[{executor_state:'unknown'}];assert.equal(preflight(data).ready,false);
});
test('preflight locked or disconnected never certifies readiness',()=>{
 assert.equal(preflight({state:null,operator:null,health:null,connected:false,runtimeMode:'robot'}).ready,false);
 assert.match(nextStep(null,null,false).title,/连接中断/);
});
import {motionPresentation,motionReenableEvent} from '../web/console/model.mjs';
test('motion degradation distinguishes strategy readiness and requires paused idle D to reenable',()=>{
 const s={game_id:'g',input_epoch:3,phase:'waiting_answer',paused:false};
 const o={motion_enabled:true,motion_status:'degraded',motion_fault:{command_id:'f'},modules:{D:{instance_id:'d',active_command_ids:[]}},blocking_tasks:[]};
 assert.match(motionPresentation(s,o,{modules:{D:'ready'}}).text,/策略通道就绪/);
 assert.equal(motionPresentation(s,o,{modules:{D:'ready'}}).canReenable,false);
 s.paused=true;s.phase='paused';
 assert.equal(motionPresentation(s,o,{modules:{D:'ready'}}).canReenable,true);
 const event=motionReenableEvent(s,o,'r');assert.equal(event.input_epoch,3);assert.equal(event.payload.failed_command_id,'f');assert.equal(event.payload.module_instance_id,'d');
 o.blocking_tasks=[{command_type:'motion.execute',executor_state:'unknown'}];
 assert.equal(motionPresentation(s,o,{modules:{D:'ready'}}).canReenable,false);
 assert.equal(motionPresentation(s,o,{modules:{D:'offline'}}).canReenable,false);
 s.phase='finished';assert.equal(motionPresentation(s,o,{modules:{D:'ready'}}).showReenable,false);
});
import {acceptanceText} from '../web/console/model.mjs';
test('acceptance summary distinguishes pending receipts and missing historical measurements',()=>{
 const state={phase:'finished',mode:'player_hides',history:[],acceptance:{version:1,pause_count:2,motion_status:'pending',motion_success_count:0,motion_failed_count:0,motion_unknown_count:0,motion_pending_count:1,motion_ever_degraded:false}};
 assert.match(acceptanceText(state),/等待收尾/);assert.match(acceptanceText(state),/暂停 2/);
 delete state.acceptance;assert.match(acceptanceText(state),/未采集/);
 state.phase='waiting_answer';assert.equal(acceptanceText(state),'');
});
import {faultGuidance} from '../web/console/model.mjs';
test('fault guidance separates B private terminal failure from capture configuration',()=>{
 const s={game_id:'g',input_epoch:3,paused:true};
 const p={kind:'paused',game_id:'g',input_epoch:3,reason:'TASK_FAILED',module:'B',command_type:'registration.confirm',command_id:'c',code:'CAPABILITY_UNAVAILABLE',message:'PRIVATE_DO_NOT_DISPLAY'};
 const confirmation=faultGuidance(s,p,{});assert.match(confirmation.title,/私密确认/);assert.match(confirmation.action,/终端/);assert.match(confirmation.next,/无需重启 C/);assert.doesNotMatch(JSON.stringify(confirmation),/PRIVATE_DO_NOT_DISPLAY/);
 p.command_type='vision.capture';const capture=faultGuidance(s,p,{});assert.match(capture.action,/字典/);assert.doesNotMatch(capture.action,/Y\/N/);
 p.code='NO_CARD';assert.match(faultGuidance(s,p,{}).action,/放稳/);
});
test('fault guidance never diagnoses stale games or promises recovery for unknown executors',()=>{
 const s={game_id:'g',input_epoch:3,paused:true};
 const p={kind:'paused',game_id:'g',input_epoch:3,reason:'TASK_FAILED',module:'B',command_type:'registration.confirm',command_id:'c',code:'CAPABILITY_UNAVAILABLE'};
 const unknown=faultGuidance(s,p,{blocking_tasks:[{command_id:'c',target:'B',executor_state:'unknown'}]});assert.match(unknown.title,/尚未确定/);assert.match(unknown.next,/保持暂停/);
 assert.equal(faultGuidance({...s,paused:false},p,{}),null);assert.equal(faultGuidance(s,{...p,game_id:'old'},{}),null);assert.equal(faultGuidance(s,{...p,input_epoch:2},{}),null);
});
test('speech and motion suggestions distinguish observations from unproven causes',()=>{
 const s={game_id:'g',input_epoch:3,paused:true};const p={kind:'paused',game_id:'g',input_epoch:3,reason:'TASK_FAILED',module:'A',command_type:'speech.listen',code:'NO_SPEECH'};
 assert.match(faultGuidance(s,p,{}).title,/未取得语音/);assert.match(faultGuidance(s,p,{}).action,/尚未确定/);
 const d=faultGuidance(s,{...p,module:'D',command_type:'motion.execute',code:'ACTION_FAILED'},{});assert.match(d.action,/不足以判定/);assert.doesNotMatch(d.action,/不是 2/);
 const unknown=faultGuidance(s,{...p,code:'SOME_NEW_ERROR'},{});assert.match(unknown.title,/待排查/);
});
import {gameRulesView,pureStrategyMock} from '../web/console/model.mjs';
test('configured rule view uses actual 0, 5, and 32 questions without V1 fallback',()=>{
 for(const n of [0,5,32]) {
  const view=gameRulesView({rules:{max_questions:n,max_lies:Math.min(2,n),question_types:['gt','eq']}});
  assert.equal(view.maximum,n);assert.match(view.text,new RegExp(`最多 ${n} 问`));assert.match(view.text,/大于、等于/);
 }
 assert.equal(gameRulesView({}).maximum,7);assert.equal(gameRulesView(null).maximum,null);
 assert.equal(gameRulesView({rules:{max_questions:'5'}}).maximum,null);
});
test('configured pure strategy D passes UI robot-mode preflight without allowing mock motion',()=>{
 const d={instance_id:'d',runtime_mode:'mock',capabilities:['strategy.decide','strategy.configured_rules.v1','strategy.v2_session.v1'],active_command_ids:[]};
 assert.equal(pureStrategyMock(d),true);assert.equal(pureStrategyMock({...d,capabilities:[...d.capabilities,'motion.execute']}),false);
 const o={robot_enabled:true,motion_enabled:false,blocking_tasks:[],modules:{A:{instance_id:'a',runtime_mode:'robot',capabilities:['speech.say','speech.listen'],active_command_ids:[]},B:{instance_id:'b',runtime_mode:'robot',capabilities:['vision.capture','registration.confirm'],active_command_ids:[]},D:d}};
 const check=preflight({state:null,operator:o,health:{modules:{A:'ready',B:'ready',D:'ready'}},connected:true,runtimeMode:'robot'});assert.equal(check.ready,true);
 o.motion_enabled=true;assert.equal(preflight({state:null,operator:o,health:{modules:{A:'ready',B:'ready',D:'ready'}},connected:true,runtimeMode:'robot'}).ready,false);
});
import {v2SessionView} from '../web/console/model.mjs';
test('V2 session view separates feature flags from current game and hides stale metadata',()=>{
 const state={game_id:'g',input_epoch:4,phase:'finished'};
 const op={configurable_rules_enabled:true,v2_session_enabled:true,motion_enabled:false,session_overview:{game_id:'g',input_epoch:4,enhanced_game:false,phase:'ordinary_game',task:null}};
 let view=v2SessionView(state,op);assert.match(view.features,/增强会话：已启用/);assert.match(view.text,/不是增强会话局/);assert.equal(view.step,null);
 view=v2SessionView(state,{...op,session_overview:{...op.session_overview,game_id:'old'}});assert.match(view.text,/尚未取得/);assert.equal(view.step,null);
 assert.match(v2SessionView(state,null).features,/解锁/);
});
test('V2 session next actor tracks recap and confirmation without asserting difficulty consent',()=>{
 const state={game_id:'g',input_epoch:4,phase:'finished'};
 const op={configurable_rules_enabled:true,v2_session_enabled:true,motion_enabled:false,session_overview:{game_id:'g',input_epoch:4,enhanced_game:true,phase:'recap_running',task:{kind:'recap',status:'running'}}};
 assert.equal(v2SessionView(state,op).step.owner,'A');
 op.session_overview.phase='next_confirm_running';assert.equal(v2SessionView(state,op).step.owner,'玩家');
 op.session_overview.phase='next_confirm_succeeded';op.session_overview.task={kind:'next_confirm',status:'succeeded'};
 const finished=v2SessionView(state,op);assert.match(finished.text,/实际开局为准/);assert.doesNotMatch(finished.text,/已接受|已增加难度/);
 op.session_overview.phase='next_confirm_unknown';op.session_overview.task.status='unknown';assert.match(v2SessionView(state,op).text,/执行状态未知/);assert.match(v2SessionView(state,op).step.owner,/A/);
});
test('recovery accepts configured pure strategy D while still requiring real A/B modes',()=>{
 const state={game_id:'g',input_epoch:1,phase:'paused',paused:true,runtime_mode:'robot'};
 const op={robot_enabled:true,motion_enabled:false,blocking_tasks:[],modules:{A:{instance_id:'a',runtime_mode:'robot',capabilities:['speech.say','speech.listen'],active_command_ids:[]},B:{instance_id:'b',runtime_mode:'robot',capabilities:['vision.capture','registration.confirm'],active_command_ids:[]},D:{instance_id:'d',runtime_mode:'mock',capabilities:['strategy.decide','strategy.configured_rules.v1','strategy.v2_session.v1'],active_command_ids:[]}}};
 const health={modules:{A:'ready',B:'ready',D:'ready'}};
 assert.equal(recoveryDiagnostics(state,op,health).items.some(x=>/D 运行模式/.test(x.text)),false);
 op.motion_enabled=true;assert.equal(recoveryDiagnostics(state,op,health).items.some(x=>/D 运行模式/.test(x.text)),true);
 op.motion_enabled=false;
 op.modules.D.capabilities.push('motion.execute');assert.equal(recoveryDiagnostics(state,op,health).items.some(x=>/D 运行模式/.test(x.text)),true);
});
