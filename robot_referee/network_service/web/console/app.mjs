import {labels,descriptions,questionText,pendingText,resultText,controlEvent,resetEvent,allowedControls,errors,recoveryDiagnostics,recoveryFailureVisible,diagnosticEventText,nextStep,preflight,motionPresentation,motionReenableEvent,acceptanceText,faultGuidance,gameRulesView,v2SessionView} from './model.mjs';
const $ = id => document.getElementById(id);
let token = '', health = null, state = null, operator = null, viewing = null, archivedState = null;
let busy = false, polling = false, connected = false, serverId = null, uncertain = null, noticeAt = 0;
let pendingRefresh = null, recoveryFailure = null, noticeKind = '', diagnostics = null, diagnosticsUnavailable = false, diagnosticGameId = null;
const roles = ['A','B','D'];
function uuid() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2,'0')).join('');
}
function notice(text, kind = '') { noticeKind = kind; $('notice').textContent = text; $('notice').className = `notice ${kind}`; noticeAt = Date.now(); }
function lock() { token = ''; operator = null; recoveryFailure = null; diagnostics = null; $('token').value = ''; render(); }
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
  setText('connection', connected ? '服务已连接' : '连接中断'); $('connection').className = `chip ${connected ? 'ready' : 'offline'}`;
  $('auth-form').hidden = Boolean(token); $('lock').hidden = !token;
  setText('auth-status', token ? 'C 操作员已解锁' : '当前为只读观察模式');
  const sessionView=v2SessionView(state,operator);
  $('v2-session-panel').hidden=Boolean(viewing);
  setText('v2-features',sessionView.features);setText('v2-session-state',sessionView.text);
  const step = viewing ? {owner:'历史记录',title:'当前为只读历史，返回当前对局后再操作。'} : connected && sessionView.step ? sessionView.step : nextStep(state,operator,connected);
  setText('next-owner',`现在该谁：${step.owner}`); setText('next-title',step.title);
  const motionView=motionPresentation(state,operator,health);
  setText('motion-mode',motionView.text);
  $('motion-reenable').hidden=!motionView.showReenable || Boolean(viewing);
  $('motion-reenable').disabled=!motionView.canReenable || !token || !connected || busy || Boolean(uncertain);
  const robotAllowed = operator?.robot_enabled === true;
  $('runtime-mode').querySelector('[value="robot"]').disabled = !robotAllowed;
  if (!robotAllowed && $('runtime-mode').value === 'robot') $('runtime-mode').value = 'mock';
  setText('runtime-hint', !token ? '解锁后可查询服务是否开放真实设备模式。' : robotAllowed ? '真实设备模式需 A/B robot、三方必要能力均就绪。' : '当前服务仅开放模拟模式；动作保持禁用。');
  for (const role of roles) {
    const status = connected ? health?.modules?.[role] || 'unknown' : 'offline';
    setText(`status-${role}`, labels.statuses[status] || status); $(`status-${role}`).className = `chip ${status}`;
    const m = operator?.modules?.[role];
    setText(`detail-${role}`, m?.instance_id ? `${m.runtime_mode?.toUpperCase() || '—'} · 实例 ${m.instance_id.slice(0,8)}` : token ? '暂无实例绑定' : '解锁后可查看绑定与模式');
    $(`reset-${role}`).disabled = !token || !connected || busy || Boolean(uncertain) || !m?.instance_id || status !== 'offline';
  }
  const check = preflight({state,operator,health,connected,runtimeMode:$('runtime-mode').value});
  setText('preflight-title',check.ready ? '开局自检：配置已就绪（展开查看）' : '开局自检：有条件待处理（展开查看）');
  $('preflight-items').replaceChildren(...check.checks.map(item=>{const li=document.createElement('li');li.textContent=`${item.ok ? '✓' : '待处理'} ${item.text}：${item.action}`;return li;}));
  const display = viewing ? archivedState : state;
  const phase = display?.phase || 'idle';
  setText('game-title', display ? labels.modes[display.mode] || display.mode : '还没有开始对局');
  setText('game-id', `局号 ${display?.game_id || '—'}`);
  setText('phase', labels.phases[phase] || phase);
  setText('phase-description', viewing ? '正在浏览历史记录，操作按钮已停用。' : descriptions[phase] || '等待下一阶段。');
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
  setText('action-hint', viewing ? '历史记录只读，返回当前对局后才能操作。' : !token ? '解锁操作员后可管理对局。' : !connected ? '服务离线，写操作已停止。' : uncertain ? '上次请求结果不确定，请先核对或原样重试。' : '暂停不扣次；恢复仍需服务端检查执行器状态。');
  const diagnosis = recoveryDiagnostics(state, operator, health, connected);
  $('recovery-panel').hidden = Boolean(viewing) || !diagnosis.visible;
  setText('recovery-title', diagnosis.title || '暂停诊断');
  setText('recovery-summary', diagnosis.summary || '');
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
  const pause = [...rows].reverse().find(row => row.kind === 'paused');
  const guide=faultGuidance(state,pause,operator);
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
      try { operator = (await api('/api/v1/operator/modules',{auth:true})).data; state = (await api('/api/v1/state/public')).data.state; }
      catch (error) { operator = null; notice(error.message,'error'); }
    }
    if (token) {
      try { diagnostics = (await api('/api/v1/operator/diagnostics',{auth:true})).data; diagnosticsUnavailable = false; }
      catch { diagnostics = null; diagnosticsUnavailable = true; }
    } else diagnostics = null;
    setText('update-time', `最近更新 ${new Date().toLocaleTimeString('zh-CN',{hour12:false})} · 每 2 秒刷新`);
    if (previousPaused && previousGame === state?.game_id && !state.paused) { recoveryFailure = null; notice((state.phase === 'finished' ? '本局已结束，当前阶段：' : '对局已恢复，当前阶段：') + (labels.phases[state.phase] || state.phase)); }
    else if (!state?.paused && $('notice').textContent.startsWith('对局已暂停') && noticeKind !== 'error') notice('公开状态已同步。');
    else if (Date.now() - noticeAt > 9000 && !(recoveryFailureVisible(recoveryFailure,state,serverId))) notice(!state ? '裁判服务在线。准备好模块后，可创建第一局。' : state.paused ? state.resume_requested ? '恢复请求已收到，正在等待收尾，无需重复点击。' : '对局已暂停，请查看下方暂停诊断和恢复条件。' : '公开状态已同步。');
    return true;
  } catch (error) { connected = false; operator = null; notice(error.message,'error'); return false; }
  finally { polling = false; render(); }
}
async function archives() {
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
