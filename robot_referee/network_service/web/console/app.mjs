import {sessionView, optionsFrom} from './v2.mjs';
import {labels,descriptions,questionText,pendingText,resultText,controlEvent,resetEvent,allowedControls,errors,recoveryDiagnostics,recoveryFailureVisible,diagnosticEventText,nextStep,preflight,motionPresentation,motionReenableEvent,acceptanceText,faultGuidance,gameRulesView,v2SessionView} from './model.mjs';
const $ = id => document.getElementById(id);
let token = '', health = null, state = null, operator = null, viewing = null, archivedState = null;
let busy = false, polling = false, connected = false, serverId = null, uncertain = null, noticeAt = 0;
let pendingRefresh = null, recoveryFailure = null, noticeKind = '', diagnostics = null, diagnosticsUnavailable = false, diagnosticGameId = null;
const roles = ['A','B','D'];
let v2 = null;
const projecting=location.hash==='#show';
window.addEventListener('hashchange',()=>{if((location.hash==='#show')!==projecting)location.reload();});
let sampledAt=0;
if(projecting){
  document.body.classList.add('projecting');
  $('stage').hidden=false;
  $('expand').onclick=async()=>{
    try{if(document.fullscreenElement)await document.exitFullscreen();else await document.documentElement.requestFullscreen();}
    catch{$('expand').textContent='请按 F11 全屏';}
  };
  document.addEventListener('fullscreenchange',()=>setText('expand',document.fullscreenElement?'退出全屏':'进入全屏'));
}
function voiceStep(s,session,op){
  const dialog=['negotiating','confirming_next'].includes(session?.phase);
  const phase=s?.phase;
  const confirm=s?.pending?.kind==='exit'||['waiting_question_confirm','waiting_answer_confirm','waiting_final_confirm','reveal_confirm'].includes(phase);
  if(!dialog&&!confirm&&!['waiting_question','waiting_answer'].includes(phase))return null;
  if(!op)return {owner:'观察',title:'请以机器人实际播报和收音提示为准。'};
  const tasks=(op.blocking_tasks||[]).filter(t=>dialog||t.game_id===s?.game_id);
  const listen=tasks.find(t=>t.target==='A'&&t.command_type==='speech.listen');
  if(tasks.some(t=>t.command_type==='speech.say')) return {owner:'机器人',title:'正在播报，请听完提示，等待收音。'};
  if(listen?.cancel_requested)return {owner:'语音',title:'收音正在结束，请稍候。'};
  if(listen?.status==='running'&&Number.isFinite(listen.remaining_ms)&&listen.remaining_ms>performance.now()-sampledAt){
    const cue=session?.phase==='negotiating'?'请回答刚才的规则问题。':confirm||session?.phase==='confirming_next'?'请说“确认”或“取消”。':phase==='waiting_question'?'请说出你的问题或最终猜测。':'请回答“是”或“不是”。';
    return {owner:'玩家',title:'收音任务进行中 · '+cue,live:true};
  }
  if(tasks.some(t=>t.command_type==='motion.execute'))return {owner:'机器人',title:'动作尚未结束，请等待收音提示。'};
  return {owner:'语音',title:'等待收音状态更新，请勿重复回答。'};
}
function renderStage(){
  const s=connected?state:null;
  const history=s?.history||[], phase=s?.phase;
  const max=gameRulesView(s).maximum;
  const over=phase==='finished', paused=s?.paused||phase==='paused';
  let title=labels.phases[phase]||'等待开局';
  let cue=descriptions[phase]||'准备好了吗？';
  if(!connected){title='正在连接裁判';cue='等待同步最新对局';}
  else if(paused){title='对局暂停';cue='请等待裁判恢复对局';}
  else if(over){
    const win=s.result?.outcome;
    const robotWon=(win==='guesser_win')===(s.mode==='player_hides');
    title=['guesser_win','hider_win'].includes(win)?(robotWon?'机器人获胜':'玩家获胜'):labels.outcomes[win]||'本局结束';
    cue=resultText(s)||'本局已结束';
  }else if(phase==='waiting_answer'&&questionText(s.locked_question)!=='—'){
    title=questionText(s.locked_question);cue='请等机器人开始收音后，回答「是」或「不是」';
  }else if(phase==='waiting_final_confirm'){title=pendingText(s.pending)||title;cue='等收音提示后，请确认或取消本次猜测';}
  else if(phase==='waiting_question')cue='请在收音提示后提问或猜牌';
  else if(phase==='registration_confirm')cue='请等待藏牌方确认';
  else if(phase==='waiting_strategy')cue='请稍候';
  setText('s-mode',s?(labels.modes[s.mode]||'猜牌挑战')+'　 /　'+(s.runtime_mode==='robot'?'实机':'模拟'):'双向猜牌');
  const key=[s?.game_id,phase,title,history.length].join('|');
  if($('stage').dataset.transition!==key){
    $('stage').dataset.transition=key;
    $('stage').classList.toggle('over',over);
    if(!matchMedia('(prefers-reduced-motion: reduce)').matches){
      $('s-title').animate([{opacity:0,transform:'translateY(12px)'},{opacity:1,transform:'none'}],{duration:400});
      for(const card of document.querySelectorAll('.fan i'))card.animate([{rotate:'y 90deg'},{rotate:'y 0deg'}],{duration:520});
    }
  }
  const canReveal=over&&['guesser_win','hider_win'].includes(s.result?.outcome)&&Number.isInteger(s.result?.revealed_number);
  document.querySelector('.fan i:nth-child(2)').textContent=canReveal?s.result.revealed_number:'♦';
  const pool=canReveal?reconstruct(s):null;
  $('s-pool').hidden=!pool;
  if(pool)$('s-pool').textContent='与规则相容的数字　'+(pool.at(-1).choices.join('  ·  ')||'无');
  else $('s-pool').textContent='';
  setText('s-title',title);setText('s-cue',cue);
  setText('s-left',s?(s.remaining_questions??'—')+' / '+(max??'—'):'—');
  $('s-bar').max=max||1;$('s-bar').value=s?.remaining_questions||0;
  setText('s-total',history.length+' 轮');
  const items=history.slice(-5).reverse().map((q,i)=>{
    const li=document.createElement('li'),answer=document.createElement('b');
    li.textContent=String(history.length-i).padStart(2,'0')+'　'+questionText(q);
    answer.textContent=q.answer===true?'是':q.answer===false?'不是':'—';li.append(answer);return li;
  });
  $('s-history').replaceChildren(...items);
  if(!items.length)setText('s-history','暂无正式问答');
  setText('s-rules',s&&max!=null?'最多 '+max+' 问　·　允许说谎 '+(s.rules?.max_lies??1)+' 次':'');
  setText('s-status',connected?'● 已连接　'+roles.map(r=>({A:'语音',B:'视觉',D:'策略'})[r]+' '+(labels.statuses[health?.modules?.[r]]||'待确认')).join('　'):'连接中断');
}
function taskStrip(){
  const panel=$('task-strip');
  const tasks=connected&&token&&!viewing?operator?.blocking_tasks||[]:[];
  panel.hidden=!tasks.length;
  const names={'speech.say':'正在播报','speech.listen':'正在收音','vision.capture':'正在识牌','registration.confirm':'等待私密确认','strategy.decide':'正在推理','motion.execute':'正在执行动作'};
  panel.replaceChildren(...tasks.map(t=>{
    const el=document.createElement('div'),timer=document.createElement('b');
    const unknown=t.executor_state==='unknown';
    el.textContent=t.target+' · '+(unknown?'执行状态未知':t.cancel_requested?'等待停止回执':t.status==='accepted'?'等待开始':names[t.command_type]||'执行中');
    if(unknown||t.cancel_requested){timer.textContent='请核实终态';el.className='alert';}
    else if(Number.isFinite(t.remaining_ms))timer.dataset.deadline=sampledAt+t.remaining_ms;
    el.append(timer);return el;
  }));
  tickTimers();
}
function tickTimers(){
  const now=performance.now();
  if($('next-step').classList.contains('listening')&&(now-sampledAt>4500||!(operator?.blocking_tasks||[]).some(t=>t.command_type==='speech.listen'&&t.remaining_ms>now-sampledAt))){
    $('next-step').classList.remove('listening');
    setText('next-owner','语音');
    setText('next-title','等待收音状态更新，请勿重复回答。');
    setText('phase-description','等待收音状态更新。');
  }
  for(const el of document.querySelectorAll('#task-strip [data-deadline]')){
    const left=Math.ceil((Number(el.dataset.deadline)-now)/1000);
    el.textContent=now-sampledAt>5500?'等待同步':left>0?'回执剩余约 '+left+' 秒':'等待裁判确认';
  }
}
if(!projecting)setInterval(tickTimers,300);
function uuid() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2,'0')).join('');
}
function notice(text, kind = '') { noticeKind = kind; $('notice').textContent = text; $('notice').className = `notice ${kind}`; noticeAt = Date.now(); }
function lock() { v2 = null; token = ''; operator = null; recoveryFailure = null; diagnostics = null; $('token').value = ''; render(); }
async function api(path, options = {}) {
  const headers = {...options.headers};
  if (options.auth && token) headers.Authorization = `Bearer ${token}`;
  const abort = new AbortController();
  const timeout = setTimeout(() => abort.abort(), 5000);
  let response;
  let data;
  try {
    response = await fetch(path, {method:options.body ? 'POST' : 'GET', cache:'no-store', headers, body:options.body, signal:abort.signal});
    try { data = await response.json(); } catch { throw new Error('服务返回了无法识别的响应'); }
  } finally { clearTimeout(timeout); }
  if (!response.ok || !data.ok) {
    const error = new Error(errors[data.code] || `操作失败：${data.code || response.status}`);
    error.code = data.code || 'HTTP_ERROR';
    if (response.status === 401 && options.auth) lock();
    throw error;
  }
  return data;
}
function setText(id, text) { $(id).textContent = text; }
function makeRow(values) { const row = document.createElement('tr'); for (const value of values) { const td = document.createElement('td'); td.textContent = value; row.append(td); } return row; }
function render() {
  if(projecting){renderStage();return;}
  taskStrip();
  setText('connection', connected ? '服务已连接' : '连接中断'); $('connection').className = `chip ${connected ? 'ready' : 'offline'}`;
  $('auth-form').hidden = Boolean(token); $('lock').hidden = !token;
  setText('auth-status', token ? 'C 操作员已解锁' : '当前为只读观察模式');
  const overview=v2SessionView(state,operator);
  $('v2-session-panel').hidden=Boolean(viewing);
  setText('v2-features',overview.features);
  setText('v2-session-state',overview.text);
  let step = viewing ? {owner:'历史记录',title:'当前为只读历史，返回当前对局后再操作。'} : connected && overview.step ? overview.step : nextStep(state,operator,connected);
  const phaseKey=v2?.phase;
  const failure=v2?.error==='ASR_FAILED';
  const blocked=operator?.blocking_tasks?.find(t=>t.executor_state==='unknown');
  if(!viewing && connected){
    if(blocked) step={owner:blocked.target || '裁判',title:'执行状态未知，先确认原任务已结束，保持暂停。'};
    else if(state?.paused) step={owner:'裁判',title:state.resume_requested?'恢复请求已收到，等待任务结束。':'对局已暂停，请核对下方原因和恢复条件。'};
    else if(phaseKey==='negotiating') step={owner:'玩家',title:'听完提示后，依次说出提问次数、说谎次数，再确认规则。'};
    else if(v2?.error==='MODULE_NOT_READY') step={owner:v2.waiting_modules?.join('、')||'裁判',title:'模块尚未就绪，本次未建局。请核对模块状态后重新开局。'};
    else if(phaseKey==='error') step={owner:failure?'A · 语音':'裁判',title:failure?'语音识别失败，请检查收音和识别服务。':'会话已停止，请核对任务记录。'};
    else if(phaseKey==='awaiting_next') step={owner:'裁判',title:v2?.next_status==='cancelled'?'玩家已取消续局，本局结束。':'复盘已生成，请和玩家确认下一局规则。'};
    else if(phaseKey==='starting') step={owner:'裁判',title:v2.waiting_modules?.length?'规则已保留，正在等待 '+v2.waiting_modules.join('、')+' 空闲，请勿重复点击。':'正在准备会话，请等待开局。'};
    else if(!token && !state) step={owner:'裁判',title:'解锁裁判权限，选择玩法并检查模块连接。'};
  }
  const voice=!viewing&&connected&&!blocked&&!state?.paused&&phaseKey!=='error'&&voiceStep(state,v2,operator);
  if(voice)step=voice;
  $('next-step').classList.toggle('listening',!!voice?.live);
  $('next-step').classList.toggle('attention',!viewing && (!connected||!!blocked||!!state?.paused||phaseKey==='error'));
  setText('next-owner',step.owner); setText('next-title',step.title);
  const motionView=motionPresentation(state,operator,health);
  setText('motion-mode',motionView.text);
  $('motion-reenable').hidden=!motionView.showReenable || Boolean(viewing);
  $('motion-reenable').disabled=!motionView.canReenable || !token || !connected || busy || Boolean(uncertain);
  const robotAllowed = operator?.robot_enabled === true;
  $('runtime-mode').querySelector('[value="robot"]').disabled = !robotAllowed;
  if (!robotAllowed && $('runtime-mode').value === 'robot') $('runtime-mode').value = 'mock';
  setText('runtime-hint', !token ? '解锁后可查询服务是否开放真实设备模式。' : robotAllowed ? '实机需核对 A、B、D 的模式与能力。' : '当前服务仅开放模拟模式；动作保持禁用。');
  for (const role of roles) {
    const status = connected ? health?.modules?.[role] || 'unknown' : 'offline';
    setText(`status-${role}`, labels.statuses[status] || status); $(`status-${role}`).className = `chip ${status}`;
    const m = operator?.modules?.[role];
    setText(`detail-${role}`, m?.instance_id ? `${m.runtime_mode?.toUpperCase() || '—'} · 实例 ${m.instance_id.slice(0,8)}` : token ? '暂无实例绑定' : '解锁后可查看绑定与模式');
    $(`reset-${role}`).disabled = !token || !connected || busy || Boolean(uncertain) || !m?.instance_id || status !== 'offline';
  }
  const check = preflight({state,operator,health,connected,runtimeMode:$('runtime-mode').value});
  setText('preflight-title',check.ready ? '开局自检 · 已就绪' : '开局自检 · 待核对');
  $('preflight-items').replaceChildren(...check.checks.map(item=>{const li=document.createElement('li');li.textContent=`${item.ok ? '✓' : '待处理'} ${item.text}：${item.action}`;return li;}));
  const display = viewing ? archivedState : state;
  $('setup-preview').hidden=!!display;
  $('in-game').hidden=!display;
  $('pause').parentElement.hidden=!display;
  setText('setup-hint', !connected?'重新连接后可核对配置。':!token?'当前只读。解锁后可查看模块绑定和实机配置。':check.ready?'配置自检已通过。请核对运行环境和规则，再开始对局。':'有条件需要核对，请展开自检详情。');
  const phase = display?.phase || 'idle';
  setText('game-title', display ? labels.modes[display.mode] || display.mode : '还没有开始对局');
  setText('game-id', `局号 ${display?.game_id || '—'}`);
  setText('phase', labels.phases[phase] || phase);
  if(voice&&!['negotiating','confirming_next'].includes(phaseKey)&&['waiting_question','waiting_answer'].includes(phase)&&!voice.live)setText('phase','等待语音交互');
  setText('phase-description', viewing ? '正在浏览历史记录，操作按钮已停用。' : voice&&phase==='waiting_answer'&&questionText(display?.locked_question)!=='—' ? questionText(display.locked_question) : voice ? voice.title : descriptions[phase] || '等待下一阶段。');
  setText('runtime-badge', display ? `${display.runtime_mode === 'robot' ? 'ROBOT · 真实设备' : 'MOCK · 模拟联调'}${viewing ? ' / 历史' : ''}` : '待开始');
  $('remaining').replaceChildren(document.createTextNode(String(display?.remaining_questions ?? '—')));
  const rulesView=gameRulesView(display);
  setText('game-rules',rulesView.text);
  const total = document.createElement('small'); total.textContent = ` / ${rulesView.maximum ?? '—'}`; $('remaining').append(total);
  const history = Array.isArray(display?.history) ? display.history : [];
  setText('history-count', history.length ? `已确认 ${history.length} 次提问` : '尚无正式问答'); setText('question-total', history.length);
  const pending = pendingText(display?.pending);
  $('pending').hidden = !pending; setText('pending', pending);
  const acceptanceSummary=acceptanceText(display);
  $('acceptance-summary').hidden=!acceptanceSummary;setText('acceptance-summary-text',acceptanceSummary);
  const result = resultText(display); $('result').hidden = !result; setText('result', result);
  $('question-rows').replaceChildren(...history.map((q,i) => makeRow([String(i+1).padStart(2,'0'),questionText(q),q.answer === true ? '是' : q.answer === false ? '不是' : '—','已确认'])));
  $('empty-history').hidden = history.length > 0;
  $('export-game').disabled = !connected || !display?.game_id;
  $('export-summary').disabled = !connected;
  $('back-live').hidden = !viewing;
  const controls = allowedControls(state, Boolean(token) && connected && !busy && !uncertain, Boolean(viewing));
  for (const action of ['create','pause','resume','exit']) $(action).disabled = !controls[action];
  if(blocked) $('resume').disabled=true;
  setText('action-hint', viewing ? '历史记录只读，返回当前对局后才能操作。' : !token ? '解锁操作员后可管理对局。' : !connected ? '服务离线，写操作已停止。' : uncertain ? '上次请求结果不确定，请先核对或原样重试。' : blocked ? '任务状态未知，核实终态后才可恢复。' : '暂停不扣次，恢复前会重新检查设备状态。');
  const diagnosis = recoveryDiagnostics(state, operator, health, connected);
  $('recovery-panel').hidden = Boolean(viewing) || !diagnosis.visible;
  setText('recovery-title', diagnosis.title || '暂停诊断');
  setText('recovery-summary',blocked ? '请先核实下列任务，状态更新后再恢复。' : diagnosis.summary || '');
  $('recovery-items').replaceChildren(...diagnosis.items.map(item => {
    const li = document.createElement('li'); li.textContent = item.text;
    const advice = document.createElement('small'); advice.textContent = item.action; li.append(advice); return li;
  }));
  if (!recoveryFailureVisible(recoveryFailure,state,serverId)) recoveryFailure = null;
  $('recovery-error').hidden = !recoveryFailure;
  setText('recovery-error', recoveryFailure ? `上次恢复被拒绝：${recoveryFailure.message}（${recoveryFailure.code}）。当前条件见上方；处理后可重新尝试。` : '');
  if (!viewing && token && connected && !uncertain && state?.paused) setText('action-hint',diagnosis.summary);
  setText('pause',state?.resume_requested ? '保持暂停' : '暂停对局');
  setText('resume',state?.resume_requested ? '正在收尾…' : '恢复对局');
  $('resume').title = state?.paused ? diagnosis.summary || '' : '';
  if (diagnosticGameId !== state?.game_id) { $('diagnostic-panel').open = false; diagnosticGameId = state?.game_id; }
  $('diagnostic-panel').hidden = !token || Boolean(viewing);
  const diagCurrent = diagnostics && diagnostics.game_id === state?.game_id && diagnostics.server_instance_id === serverId;
  const rows = diagCurrent ? diagnostics.events || [] : [];
  renderReview(display,!viewing&&token&&connected&&diagCurrent?rows:[]);
  const pause = [...rows].reverse().find(row => row.kind === 'paused');
  let guide=faultGuidance(state,pause,operator);
  if(guide&&!blocked&&pause?.module==='A'&&pause.command_type==='speech.listen'&&pause.code==='ASR_FAILED'){
    guide={owner:'A',title:'语音识别失败',action:'核对音频话题是否有数据，并按任务编号查识别日志。',next:'语音恢复、任务结束后，再恢复本局。'};
  }
  $('recovery-guidance').hidden=!guide;
  if(guide && !diagnosis.blocked) setText('recovery-title',guide.title);
  setText('recovery-guidance',guide ? `${diagnosis.blocked ? guide.title+'\n' : ''}由 ${guide.owner} 处理：${guide.action}\n${guide.next}` : '');
  const causes = {TASK_FAILED:'任务失败',TASK_TIMEOUT:'任务超时',MODULE_OFFLINE:'模块离线',EXPLICIT_PAUSE:'显式暂停'};
  setText('recovery-origin',pause ? `本次暂停起因：${pause.module || (pause.modules || []).join('、') || '操作请求'} · ${causes[pause.reason] || pause.reason || '待核对'}${pause.code ? ` · ${pause.code}` : ''}` : '暂停起因暂不可用，请解锁 C 后刷新诊断；不要仅按当前任务归责。');
  setText('pause-origin', state?.paused ? (pause ? '最近暂停记录：' + diagnosticEventText(pause) : '暂无本次暂停原因记录；旧版本产生的事件不能事后补造。') : '当前未暂停，可查看本局最近任务事件。');
  setText('diagnostic-status', diagnosticsUnavailable ? '当前服务尚未提供诊断接口，或诊断暂不可用。升级后需协调重启裁判才能记录新事件；当前对局不受页面升级影响。' : '仅显示本局最近 20 条事件；导出最多 200 条，不包含语音原文、牌值、图片或令牌。');
  $('diagnostic-events').replaceChildren(...rows.slice(-20).reverse().map(row => {const li=document.createElement('li');li.textContent=diagnosticEventText(row);return li;}));
  $('export-diagnostics').disabled = !token || !connected || !diagCurrent;
  $('uncertain').hidden = !uncertain;
  if (uncertain) { setText('uncertain-text', `请求 ${uncertain.id} 的结果尚未确认。请核对当前状态，或原样重试；不要重复创建新请求。`); $('retry').disabled = busy || !connected || uncertain.serverId !== serverId || !token; }
  renderV2();
  setText('server-instance', `服务实例 ${serverId?.slice(0,12) || '—'}`);
}
function refresh() {
  if (!pendingRefresh) pendingRefresh = refreshSnapshot().finally(() => { pendingRefresh = null; });
  return pendingRefresh;
}
async function refreshSnapshot() {
  polling = true;
  try {
    const results = await Promise.allSettled([api('/api/v1/health'), api('/api/v1/state/public')]);
    if (results.some(r => r.status !== 'fulfilled')) throw new Error('无法连接裁判服务，请检查地址或服务终端。');
    const previousPaused = state?.paused;
    const previousGame = state?.game_id;
    health = results[0].value.data; state = results[1].value.data.state;
    if (serverId && serverId !== health.server_instance_id) { viewing = null; archivedState = null; notice('裁判服务已重启，请核对当前状态；不会自动重发上次操作。','warning'); }
    if (serverId !== health.server_instance_id) diagnostics = null;
    serverId = health.server_instance_id; connected = true;
    if (token) {
      try { operator = (await api('/api/v1/operator/modules',{auth:true})).data; sampledAt=performance.now(); state = (await api('/api/v1/state/public')).data.state; }
      catch (error) { operator = null; notice(error.message,'error'); }
    }
    if (token) {
      try { diagnostics = (await api('/api/v1/operator/diagnostics',{auth:true})).data; diagnosticsUnavailable = false; }
      catch { diagnostics = null; diagnosticsUnavailable = true; }
    } else diagnostics = null;
    if(token) { try { v2 = (await api('/api/v1/operator/v2-session',{auth:true})).data; } catch { v2=null; } } else v2=null;
    setText('update-time', `最近更新 ${new Date().toLocaleTimeString('zh-CN',{hour12:false})} · 每 2 秒刷新`);
    if (previousPaused && previousGame === state?.game_id && !state.paused) { recoveryFailure = null; notice((state.phase === 'finished' ? '本局已结束，当前阶段：' : '对局已恢复，当前阶段：') + (labels.phases[state.phase] || state.phase)); }
    else if (!state?.paused && $('notice').textContent.startsWith('对局已暂停') && noticeKind !== 'error') notice('公开状态已同步。');
    else if (Date.now() - noticeAt > 9000 && !(recoveryFailureVisible(recoveryFailure,state,serverId))) notice(!state ? '裁判服务在线。准备好模块后，可创建第一局。' : state.paused ? state.resume_requested ? '恢复请求已收到，正在等待收尾，无需重复点击。' : '对局已暂停，请查看下方暂停诊断和恢复条件。' : '公开状态已同步。');
    return true;
  } catch (error) { connected = false; operator = null; notice(error.message,'error'); return false; }
  finally { polling = false; render(); }
}
$('stats-load').onclick=async()=>{
  const button=$('stats-load'),out=$('stats-out');
  button.disabled=true;out.textContent='正在读取公开战绩…';
  try{
    const games=(await api('/api/v1/games?limit=20')).data.games;
    const rows=[];
    for(const g of games.filter(g=>g.phase==='finished')){
      const s=(await api('/api/v1/games/'+encodeURIComponent(g.game_id)+'/public')).data.state;
      if(s?.phase==='finished'&&['guesser_win','hider_win'].includes(s.result?.outcome))rows.push(s);
    }
    out.textContent='仅统计有胜负的对局 · '+new Date().toLocaleTimeString('zh-CN');
    for(const mode of ['robot','mock']){
      const part=rows.filter(r=>r.runtime_mode===mode);
      if(!part.length)continue;
      const wins=part.filter(r=>(r.mode==='player_hides')===(r.result.outcome==='guesser_win')).length;
      const avg=part.reduce((a,r)=>a+r.history.length,0)/part.length;
      const row=document.createElement('div'),bar=document.createElement('progress');
      row.textContent=(mode==='robot'?'实机':'模拟')+' · '+part.length+' 局　机器人胜 '+wins+' 局（'+Math.round(wins/part.length*100)+'%）　平均 '+avg.toFixed(1)+' 问';
      bar.max=part.length;bar.value=wins;row.append(bar);out.append(row);
    }
    if(!rows.length)out.textContent='最近 20 局暂无正式胜负记录。';
  }catch{out.textContent='公开记录读取不完整，请稍后重试。';}
  finally{button.disabled=false;}
};
async function archives() {
  if(projecting)return;
  try {
    const games = (await api('/api/v1/games?limit=20')).data.games;
    const nodes = games.map(game => { const b = document.createElement('button'); b.type = 'button'; b.textContent = `${labels.modes[game.mode] || game.mode} · ${labels.phases[game.phase] || game.phase}\n${game.started_at?.replace('T',' ').slice(0,19) || ''} / ${game.game_id.slice(0,8)}`; b.addEventListener('click',async () => { try { const record = await api(`/api/v1/games/${encodeURIComponent(game.game_id)}/public`); archivedState = record.data.state; viewing = game.game_id; render(); } catch (e) { notice(e.message,'error'); } }); return b; });
    if (!nodes.length) { const p = document.createElement('span'); p.className = 'muted'; p.textContent = '暂无记录'; nodes.push(p); }
    $('archives').replaceChildren(...nodes);
  } catch { /* Current status is still usable when the optional history call fails. */ }
}
function confirmAction(title, description, idle = false, idleText = '我已确认旧进程停止，设备空闲') {
  setText('idle-check-text',idleText);
  const dialog = $('confirm-dialog'); setText('confirm-title', title); setText('confirm-description', description); setText('confirm-error','');
  $('idle-check-row').hidden = !idle; $('idle-check').checked = false;
  return new Promise(resolve => {
    const validate = event => { if (idle && !$('idle-check').checked) { event.preventDefault(); setText('confirm-error','请先完成现场检查并勾选确认。'); } };
    $('confirm-accept').addEventListener('click',validate);
    dialog.addEventListener('close',() => { $('confirm-accept').removeEventListener('click',validate); resolve(dialog.returnValue === 'accept'); },{once:true});
    dialog.returnValue = 'cancel'; dialog.showModal();
  });
}
async function sendAttempt(attempt) {
  if (busy || !token) return;
  busy = true; render();
  try {
    await api(attempt.path,{auth:true,body:attempt.body,headers:{'Content-Type':'application/json',...attempt.headers}});
    uncertain = null; if (attempt.action === 'resume') recoveryFailure = null; notice('操作已受理，正在刷新当前状态。');
  } catch (error) {
    if (!error.code) { uncertain = attempt; notice('网络返回不确定，请核对状态或原样重试。','warning'); }
    else { if (attempt.action === 'resume') recoveryFailure = {gameId:attempt.gameId,epoch:attempt.epoch,serverId:attempt.serverId,code:error.code,message:error.message}; notice(error.message,'error'); }
  } finally { busy = false; await refresh(); await archives(); render(); }
}
async function mutation(action) {
  if (busy || uncertain || !token || viewing) return;
  if (!await refresh()) return;
  const activeId = state?.game_id;
  const originalEpoch = state?.input_epoch;
  const originalServer = serverId;
  const id = uuid();
  if (action === 'create') {
    const mode = $('game-mode').value, runtime = $('runtime-mode').value;
    if (state && state.phase !== 'finished') { notice('当前仍有活动对局。','error'); return; }
    const missing = roles.filter(role => health.modules[role] !== 'ready');
    const detail = `原版 7 问 / 最多 1 次说谎。${labels.modes[mode]} / ${runtime.toUpperCase()}。${mode === 'player_hides' ? '开局不看牌，最后揭牌。' : '开局先让机器人识牌记住。'}${missing.length ? ` 当前 ${missing.join('、')} 尚未就绪，任务可能超时暂停。` : ''}`;
    if (!await confirmAction('创建原版规则对局',detail)) return;
    if (!await refresh() || originalServer !== serverId || (state && state.phase !== 'finished')) { notice('确认期间服务或对局已变化，请重新核对。','warning'); return; }
    await sendAttempt({id,path:'/api/v1/games',body:JSON.stringify({protocol_version:'1.0',mode,runtime_mode:runtime}),headers:{'Idempotency-Key':id},serverId});
  } else {
    if (!activeId || state.phase === 'finished') return;
    const caption = {pause:state.resume_requested ? '取消等待恢复' : '暂停对局',resume:'恢复对局',exit:'结束本局'}[action];
    if (!await confirmAction(caption,action === 'exit' ? '结束当前对局，不将尚未完成的游戏判为正常胜负。' : action === 'resume' ? '等待当前任务结束后恢复对局；状态未知时仍需处理。可用“保持暂停”取消等待。' : state.resume_requested ? '撤销尚未完成的恢复请求，保持对局暂停。' : '取消当前输入窗口并请求执行器停止；不能停止的播报可能继续完成。')) return;
    if (!await refresh() || serverId !== originalServer || state?.game_id !== activeId || state?.input_epoch !== originalEpoch || state?.phase === 'finished') { notice('确认期间对局已变化，请重新核对。','warning'); return; }
    await sendAttempt({id,action,gameId:state.game_id,epoch:state.input_epoch,path:'/api/v1/events',body:JSON.stringify(controlEvent(action,state,id)),headers:{},serverId});
  }
}
$('auth-form').addEventListener('submit', async event => {
  event.preventDefault(); if (busy) return;
  const value = $('token').value.trim(); if (!value || /[^\x21-\x7e]/.test(value)) { notice('请输入有效的 ASCII 令牌。','error'); return; }
  token = value; $('token').value = ''; busy = true;
  try { operator = (await api('/api/v1/operator/modules',{auth:true})).data; notice('已解锁 C 操作权限。'); }
  catch (error) { lock(); notice(error.message,'error'); }
  finally { busy = false; await refresh(); }
});
$('lock').addEventListener('click',lock);
$('runtime-mode').addEventListener('change',render);
$('refresh').addEventListener('click',async () => { await refresh(); await archives(); });
$('back-live').addEventListener('click',() => { viewing = null; archivedState = null; render(); });
$('game-mode').addEventListener('change',() => setText('mode-description',$('game-mode').value === 'player_hides' ? '开局不看牌，锁定最终猜测后揭牌。' : '开局先让机器人识牌记住，玩家不看牌面。'));
for (const action of ['create','pause','resume','exit']) $(action).addEventListener('click',() => mutation(action).catch(e => notice(e.message,'error')));
for (const role of roles) $(`reset-${role}`).addEventListener('click',async () => {
  if (busy || uncertain || !token || !await refresh()) return;
  const previous = operator?.modules?.[role]?.instance_id;
  if (!previous) return;
  const accepted = await confirmAction(`复位 ${role} 模块`, `旧实例 ${previous}。请先停止旧进程并人工确认设备空闲。复位会撤销旧任务，保留已确认记录，不自动恢复对局。`,true);
  if (!accepted || !await refresh()) return;
  if (operator?.modules?.[role]?.instance_id !== previous) { notice('绑定已改变，请重新查询后操作。','warning'); return; }
  const id = uuid(); await sendAttempt({id,path:'/api/v1/events',body:JSON.stringify(resetEvent(role,previous,state,id)),headers:{},serverId});
});
$('motion-reenable').addEventListener('click',async () => {
  if(busy || uncertain || !token || viewing || !await refresh()) return;
  const binding={server:serverId,game:state?.game_id,epoch:state?.input_epoch,instance:operator?.modules?.D?.instance_id,fault:operator?.motion_fault?.command_id};
  if(!motionPresentation(state,operator,health).canReenable) return;
  if(!await confirmAction('重新启用本局动作','请先由 D 处理控制权限、检查设备空闲。启用后只执行后续动作，不重放失败动作，对局仍保持暂停。',true,'我已确认 D 完成权限检查，设备空闲')) return;
  if(!await refresh() || serverId!==binding.server || state?.game_id!==binding.game || state?.input_epoch!==binding.epoch || operator?.modules?.D?.instance_id!==binding.instance || operator?.motion_fault?.command_id!==binding.fault) { notice('对局或 D 状态已改变，请重新核对。','warning');return; }
  const id=uuid();
  await sendAttempt({id,path:'/api/v1/events',body:JSON.stringify(motionReenableEvent(state,operator,id)),headers:{},serverId});
});
$('retry').addEventListener('click',() => { if (uncertain && uncertain.serverId === serverId) sendAttempt(uncertain); });
$('dismiss-retry').addEventListener('click',async () => { if (await confirmAction('放弃本地重试记录','这不会撤销服务端已发生的操作。请先核对当前状态，避免再次提交同一意图。')) { uncertain = null; render(); } });
window.addEventListener('pagehide',() => { token = ''; });
async function downloadReport(path, filename) {
  const abort = new AbortController();
  const timeout = setTimeout(() => abort.abort(),10000);
  try {
    const response = await fetch(path,{cache:'no-store',signal:abort.signal});
    if (!response.ok) { const error = await response.json(); throw new Error(errors[error.code] || `导出失败：${error.code || response.status}`); }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a'); link.href = url; link.download = filename;
    document.body.append(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url),1000);
    notice('公开记录已导出；模拟对局与真实设备验收需分别记录。');
  } catch (error) { notice(error.name === 'AbortError' ? '导出超时，请稍后重试。' : error.message,'error'); }
  finally { clearTimeout(timeout); }
}
$('export-game').addEventListener('click',() => {
  const display = viewing ? archivedState : state;
  if (!display?.game_id || !connected) return;
  const format = $('export-format').value;
  downloadReport(`/api/v1/games/${encodeURIComponent(display.game_id)}/export?format=${format}`,`roban_${display.game_id}.${format}`);
});
$('export-summary').addEventListener('click',() => { if (connected) downloadReport('/api/v1/games/export?format=csv&limit=20','roban_recent_games.csv'); });
function updateChoices(){
  setText('pick-mode',$('game-mode').selectedOptions[0].textContent);
  setText('pick-env',$('runtime-mode').value==='robot'?'真实设备':'模拟联调');
  const q=$('max-questions'), l=$('max-lies');
  setText('pick-rules',$('rule-source').value==='voice'?'语音协商':!q.value||!l.value||!q.validity.valid||!l.validity.valid||+l.value>+q.value?'请核对次数':q.value+' 问 · 最多 '+l.value+' 次说谎');
}
$('inspect').addEventListener('click',()=>{
  $('preflight-panel').open=true;
  $('preflight-title').focus();
  $('preflight-panel').scrollIntoView({block:'center'});
});
for(const id of ['game-mode','max-lies','max-questions']) $(id).addEventListener('input',updateChoices);
function renderV2() {
  updateChoices();
  const available=Boolean(token)&&connected&&!busy&&!uncertain&&!viewing;
  const view=sessionView(v2,available);
  const canStart=view.canStart&&(!state||state.phase==='finished');
  $('v2-start').disabled=!canStart;
  $('create').disabled=$('create').disabled||view.active;
  $('manual-rules').hidden=$('rule-source').value==='voice';
  for(const id of ['game-mode','runtime-mode','rule-source','max-questions','max-lies','voice-next']) $(id).disabled=view.active||busy;
  $('v2-availability').textContent=!token?'解锁后可使用 V2 会话。':!v2?'当前服务未提供 V2 工作台入口，请核对部署版本。':!v2.enabled?'服务未启用增强会话，请使用 V2 启动配置。':'由本页管理会话，请勿重复启动终端会话。';
  $('v2-session').hidden=!v2?.enabled||Boolean(viewing)||(['idle','playing'].includes(v2?.phase)&&!v2?.review&&!v2?.error);
  $('v2-session').classList.toggle('fault',v2?.phase==='error');
  $('v2-keep').hidden=v2?.phase!=='awaiting_next';
  $('v2-new-player').hidden=!v2?.review;
  $('auth-status').closest('section').classList.toggle('unlocked',!!token);
  setText('v2-title',view.title);setText('v2-rules',view.rules);
  const nextHint = {
    cancelled:'玩家已取消续局，本局已结束。无需操作。',
    unclear:'没听到明确的续局答复。请先向玩家确认，再选择下方规则。',
    stale:'语音回执与本轮续局请求不匹配，已忽略。请重新向玩家确认。',
    NO_SPEECH:'续局时没有收到语音。请向玩家确认后手动续局。',
    ASR_FAILED:'续局识别失败。请 A 检查音频流和识别服务，玩家确认后可手动续局。',
    listen_failed:'续局收音任务未成功，请核对 A 的任务终态后再操作。',
    manual:'本局未开启语音续局。玩家同意后可在下方选择规则。',
    no_recommendation:'本局没有下一局建议。玩家同意后可沿用本局规则。'
  }[v2?.next_status];
  const hints={idle:'选择玩法和规则，从左侧开始 V2 对局。',negotiating:'请依次回答提问次数、谎言次数，并确认读回的规则。取消或收音失败不会创建对局。',playing:'按下方当前阶段提示进行；正式终局后自动复盘。',reviewing:'等待终局播报和动作收尾，再播报复盘。',confirming_next:'听完提示说“继续”或“确认”，自动按建议开局。说“取消”则停在复盘页。',awaiting_next:(v2?.recap_status && v2.recap_status!=='succeeded' ? '复盘播报未完成，没有自动询问续局。请检查 A 的播报任务。' : nextHint) || '可以保留本局规则，或明确接受建议后再开始。修改左侧规则后也可重新开局。',error:v2?.error==='V2_RULE_COUNT_UNCONFIRMED'?'连续三次未收到有效次数，本局尚未创建。重新开始时请依次说单个数字，例如“七”“一”，说谎次数不能超过提问次数。也可选“在工作台设置”。':v2?.error==='V2_RULE_CONFIRM_UNAVAILABLE'?'规则已读回，但未收到有效确认。请重新开始，听完规则后说“确认”或“取消”。':v2?.error==='ASR_FAILED'?'请 A 检查 /audio/stream 是否有数据，再核对识别服务回执。任务结束后可选择手动设置规则。':'会话已停止自动推进，请核对任务终态。'};
  const waiting=v2?.waiting_modules?.join('、');
  if(waiting) hints.starting='正在等待 '+waiting+' 的空闲心跳，最多 5 秒。就绪后自动开局。';
  if(v2?.error==='MODULE_NOT_READY') hints.error=(waiting?'上次未就绪：'+waiting+'。':'')+'已停止等待。核对模块连接和活动任务后，可按上方规则手动开局。';
  setText('v2-message',(hints[v2?.phase]||'正在准备增强会话。')+(v2?.error?` 错误码：${v2.error}`:''));
  setText('v2-summary',v2?.review?.summary||'');
  $('v2-observations').replaceChildren(...[...(v2?.review?.observations||[]),...(v2?.review?.memory_observations||[])].map(text=>{const li=document.createElement('li');li.textContent=text;return li;}));
  const recommendation=v2?.review?.recommendation;
  $('v2-recommendation').hidden=!recommendation;setText('v2-recommendation',recommendation?.text||'');
  setText('v2-recap-status',v2?.recap_status?`复盘播报：${v2.recap_status==='succeeded'?'已完成':v2.recap_status+'（页面复盘仍可查看）'}`:'');
  $('v2-keep').disabled=!view.canNext;
  $('v2-accept').hidden=!recommendation?.changed;
  $('v2-accept').disabled=!view.canNext||!recommendation?.changed;
  $('v2-new-player').disabled=!available||view.active||!v2?.review;
  $('v2-recover').hidden=!(v2?.phase==='error'&&v2?.recoverable);
  $('v2-recover').disabled=!available;
}
async function v2Action(action) {
  if(busy||uncertain||!token||viewing||!await refresh()) return;
  if(action==='start'&&$('rule-source').value==='manual'&&(!$('max-questions').value||!$('max-lies').value)) throw new Error('请填写提问和说谎次数。');
  const options=action==='start'?optionsFrom({mode:$('game-mode').value,runtime_mode:$('runtime-mode').value,rule_source:$('rule-source').value,max_questions:$('rule-source').value==='voice'?7:$('max-questions').value,max_lies:$('rule-source').value==='voice'?1:$('max-lies').value,voice_next:$('voice-next').checked}):{};
  const id=uuid();
  await sendAttempt({id,path:'/api/v1/operator/v2-session',body:JSON.stringify({request_id:id,server_instance_id:serverId,revision:v2.revision,action,options}),headers:{},serverId});
}
for(const [id,action] of [['v2-start','start'],['v2-keep','next_keep'],['v2-accept','next_accept'],['v2-new-player','new_player'],['v2-recover','recover']]) $(id).addEventListener('click',()=>v2Action(action).catch(e=>notice(e.message,'error')));
$('rule-source').addEventListener('change',renderV2);

function reconstruct(s){
  if(s?.phase!=='finished'||!Array.isArray(s.history))return null;
  const budget=Object.hasOwn(s,'rules')?s.rules?.max_lies:1;
  if(!Number.isInteger(budget)||budget<0||budget>32)return null;
  const numbers=Array.from({length:10},(_,i)=>i+1);
  const misses=numbers.map(()=>0), frames=[];
  function snapshot(){frames.push({misses:[...misses],choices:numbers.filter((n,i)=>misses[i]<=budget),budget});}
  snapshot();
  for(const q of s.history){
    if(!q||typeof q.answer!=='boolean'||!['gt','lt','eq'].includes(q.comparison)||!Number.isInteger(q.number)||q.number<1||q.number>10)return null;
    numbers.forEach((n,i)=>{
      const yes=q.comparison==='gt'?n>q.number:q.comparison==='lt'?n<q.number:n===q.number;
      if(yes!==q.answer)misses[i]++;
    });
    snapshot();
  }
  return frames;
}
function timingRows(rows,id){
  const starts=new Map(),values=new Map();
  const names={'speech.listen':'收音与识别','speech.say':'语音播报','vision.capture':'识牌','registration.confirm':'私密确认','motion.execute':'动作','strategy.decide':'策略'};
  for(const r of rows){
    if(!r.command_id||r.game_id!==id||!Object.hasOwn(names,r.command_type))continue;
    const time=Date.parse(r.at);
    if(!Number.isFinite(time))continue;
    if(r.kind==='task.started'&&!starts.has(r.command_id))starts.set(r.command_id,time);
    if(r.kind!=='task.result'||!starts.has(r.command_id))continue;
    const secs=(time-starts.get(r.command_id))/1000;starts.delete(r.command_id);
    if(secs<0)continue;
    const label=names[r.command_type],v=values.get(label)||{n:0,sum:0,other:0};
    if(r.status==='succeeded'){v.n++;v.sum+=secs;}else v.other++;
    values.set(label,v);
  }
  return [...values].map(([name,v])=>[name,v.n+' 次成功',v.n?(v.sum/v.n).toFixed(1)+' 秒':'—',v.other+' 次未成功']);
}
function addPart(root,tag,text,cls=''){
  const node=document.createElement(tag);node.textContent=text;node.className=cls;root.append(node);return node;
}
function renderReview(s,events){
  const root=$('review-body');
  $('replay').hidden=s?.phase!=='finished';
  if($('replay').hidden){root.replaceChildren();delete root.dataset.key;return;}
  const timings=timingRows(events,s.game_id);
  const key=JSON.stringify([s.game_id,s.result,s.history,timings,s.acceptance]);
  if(root.dataset.key===key)return;
  root.dataset.key=key;root.replaceChildren();
  const history=s.history||[],frames=reconstruct(s);
  const elapsed=(Date.parse(s.ended_at)-Date.parse(s.started_at))/1000;
  const valid=['guesser_win','hider_win'].includes(s.result?.outcome);
  addPart(root,'h2',(labels.modes[s.mode]||'对局')+' · '+(labels.outcomes[s.result?.outcome]||'已结束'));
  addPart(root,'p',(s.runtime_mode==='robot'?'实机':'模拟')+'　'+(s.started_at||'').replace('T',' ')+'　'+gameRulesView(s).text);
  const metrics=addPart(root,'div','','rv-metrics');
  for(const [label,value] of [['正式问答',history.length+' 轮'],['用时（含暂停）',elapsed>=0?Math.round(elapsed)+' 秒':'—'],['最终猜测',s.final_submission??'未提交'],['公开牌值',s.result?.revealed_number??'未核验']]){
    const item=addPart(metrics,'div',label);addPart(item,'strong',value);
  }
  addPart(root,'p',resultText(s));
  if(frames){
    addPart(root,'h3','逐轮候选分析');
    addPart(root,'p','按正式回答重新计算。每个数字下方是与回答冲突的次数，超过说谎额度即排除。');
    const legend=addPart(root,'div','','rv-legend');
    for(const [cls,text] of [['exact','全部一致'],['possible','允许范围内'],['out','已排除']])addPart(legend,'span',text,cls);
    const caption=addPart(root,'strong','','rv-caption'),grid=addPart(root,'div','','rv-grid');
    const slider=addPart(root,'input','','rv-slider');slider.type='range';slider.min=0;slider.max=history.length;slider.value=history.length;slider.disabled=!history.length;slider.setAttribute('aria-label','回放到第几轮');
    const line=addPart(root,'div','','rv-line');
    function show(i){
      slider.value=i;
      const f=frames[i];caption.textContent=(i?'第 '+i+' 轮后':'初始')+'　剩余 '+f.choices.length+' 个候选';
      grid.replaceChildren();
      f.misses.forEach((n,j)=>{const tile=addPart(grid,'div',j+1,n===0?'exact':n<=f.budget?'possible':'out');addPart(tile,'small',n+' 次');});
      [...line.children].forEach((el,j)=>el.setAttribute('aria-pressed',String(i===j)));
    }
    frames.forEach((f,i)=>{
      const q=history[i-1],label=i?i+'　'+questionText(q)+'　'+(q.answer?'是':'不是'):'初始候选';
      const row=addPart(line,'button',label);row.type='button';addPart(row,'span',f.choices.join('、')||'无候选');
      row.onclick=()=>show(i);
    });
    slider.oninput=()=>show(+slider.value);show(history.length);
  }else addPart(root,'p','规则或问答字段不完整，无法重建候选。');
  addPart(root,'p',valid?'按改口后的正式答案计算，仅表示逻辑相容性。':'本局无正式胜负，候选仅供核对。');
  addPart(root,'h3','任务耗时');
  if(timings.length){
    const table=addPart(root,'table','','rv-table');
    for(const cells of [['任务','样本','平均用时','其他回执'],...timings]){
      const row=addPart(table,'tr','');cells.forEach(t=>addPart(row,'td',t));
    }
    addPart(root,'p','仅统计本局可配对的开始与结果事件，均值只计成功任务。诊断最多保留 200 条，时间精度为秒。');
  }else addPart(root,'p','暂无可配对的本局诊断记录。历史局不借用当前局数据。');
  addPart(root,'p',acceptanceText(s)||'','rv-note');
}
$('save-review').onclick=()=>{
  const s=viewing?archivedState:state;
  if(s?.phase!=='finished')return;
  const doc=document.implementation.createHTMLDocument('Roban · 赛后报告');
  const charset=doc.createElement('meta');charset.setAttribute('charset','utf-8');doc.head.prepend(charset);
  const viewport=doc.createElement('meta');viewport.name='viewport';viewport.content='width=device-width,initial-scale=1';doc.head.append(viewport);
  const style=doc.createElement('style');style.textContent=reviewStyle;doc.head.append(style);
  addPart(doc.body,'header','ROBAN　/　赛后报告');
  const clone=$('review-body').cloneNode(true);clone.removeAttribute('data-key');
  clone.querySelectorAll('input,.rv-grid,.rv-caption,.rv-legend').forEach(n=>n.remove());
  const line=clone.querySelector('.rv-line');
  if(line){
    const intro=line.previousElementSibling;
    intro.textContent='按正式回答重建每轮仍符合说谎额度的数字，右侧为候选列表。';
    line.querySelectorAll('button').forEach(n=>{const row=document.createElement('div');row.append(...n.childNodes);n.replaceWith(row);});
  }
  doc.body.append(clone);addPart(doc.body,'footer','对局编号　'+s.game_id+'　·　公开记录，实机效果需现场核实。');
  const blob=new Blob(['<!doctype html>',doc.documentElement.outerHTML],{type:'text/html;charset=utf-8'});
  const link=document.createElement('a');link.href=URL.createObjectURL(blob);link.download='Roban-'+s.game_id.slice(0,8)+'.html';link.click();setTimeout(()=>URL.revokeObjectURL(link.href),30000);
};
const reviewStyle='body{font:15px/1.65 "Microsoft YaHei",sans-serif;margin:4vw auto;max-width:900px;padding:0 4vw;color:#142d50}header{background:#173c75;color:white;font-size:22px;padding:24px;border-radius:14px}footer{margin-top:30px;overflow-wrap:anywhere}table{width:100%}td{padding:8px;border-bottom:1px solid #dee7f3}tr:first-child{font-weight:bold}h3{break-after:avoid}tr,.rv-line div{break-inside:avoid}@media print{body{font-size:12px;margin:0}header{color:#173c75;background:white;padding:0}}'+"\n.rv-metrics{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:16px 0}\n.rv-metrics div{padding:16px;border-radius:12px;background:#eef4fc;color:#526886;font-size:13px}\n.rv-metrics strong{display:block;font-size:22px;color:#163969;margin-top:6px}\n#review-body h2{margin:22px 0 8px;font-size:22px}#review-body h3{margin:22px 0 10px}\n#review-body p{font-size:13px;color:#536985;line-height:1.7}\n.rv-note{white-space:pre-line}.rv-line>*{font:inherit;display:flex;justify-content:space-between;gap:12px;align-items:center;padding:12px 8px;border:0;border-bottom:1px solid #dee7f3;border-radius:0;width:100%;box-sizing:border-box;font-size:14px;text-align:left}\n.rv-line span{font-size:13px;text-align:right;color:#275cae;max-width:55%}\n@media(max-width:670px){.rv-metrics{grid-template-columns:repeat(2,1fr)}.rv-line>*{font-size:12px}}\n";
render(); await refresh(); await archives();
let archivePoll = 0;
setInterval(async () => { await refresh(); if (++archivePoll % 5 === 0) await archives(); },2000);

$('export-diagnostics').addEventListener('click',async () => {
  if (!token || viewing || !connected) return;
  try {
    const report = (await api('/api/v1/operator/diagnostics',{auth:true})).data;
    const blob = new Blob([JSON.stringify(report,null,2)],{type:'application/json;charset=utf-8'});
    const url = URL.createObjectURL(blob);const link=document.createElement('a');link.href=url;link.download=`roban_diagnostics_${report.game_id || 'idle'}.json`;
    document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
    notice('诊断 JSON 已导出；不包含令牌、牌值、语音原文或图片。');
  } catch(error) {notice(error.message,'error');}
});

$('run-preflight').addEventListener('click',async()=>{await refresh();$('preflight-panel').open=true;notice('已更新配置与任务自检；这不代表真实识别或动作质量已验收。');});
