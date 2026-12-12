export const labels = {
  phases: {idle:'等待创建', registration_capture:'等待开局识牌', registration_confirm:'等待私密确认', waiting_question:'等待玩家提问', waiting_question_confirm:'等待问题确认', waiting_strategy:'策略计算中', waiting_answer:'等待玩家回答', waiting_answer_confirm:'等待回答确认', waiting_final_confirm:'等待最终猜测确认', reveal_capture:'等待最终揭牌', reveal_confirm:'等待揭牌确认', paused:'对局已暂停', finished:'本局已结束'},
  modes: {player_hides:'机器人猜牌', robot_hides:'玩家猜牌'},
  statuses: {ready:'已就绪', busy:'执行中', offline:'离线', degraded:'未就绪', unknown:'状态未知'},
  outcomes: {guesser_win:'猜牌方获胜', hider_win:'藏牌方获胜', invalid:'本局无效', exited:'已主动结束', interrupted:'对局中断'},
};
export const descriptions = {
  idle:'选择玩法，在模块准备好后开始。', registration_capture:'卡牌正面朝机器人，玩家不要看牌面。', registration_confirm:'由 B 的私密界面确认识别结果，公开页面不显示牌值。', waiting_question:'机器人已记住卡牌，等待玩家提出问题。', waiting_question_confirm:'旧版待确认问题，请确认或取消。普通新问题直接提交。', waiting_strategy:'D 仅提供策略建议，C 核验后才提交。', waiting_answer:'请直接回答“是”或“不是”；没听清时会提示重答。', waiting_answer_confirm:'回答等待确认，取消不扣次数。', waiting_final_confirm:'最终猜测等待确认，尚未结束对局。', reveal_capture:'最终猜测已锁定，现在把牌面展示给摄像头。', reveal_confirm:'确认公开揭牌结果后，裁判才能判定胜负。', paused:'请处理暂停原因，再恢复或结束对局。', finished:'可查看公开记录，或准备下一局。',
};
export function questionText(q) {
  const operation = {gt:'大于',lt:'小于',eq:'等于'}[q?.comparison];
  return operation && Number.isInteger(q.number) ? `数字${operation} ${q.number} 吗？` : '—';
}
export function pendingText(p) {
  if (!p) return '';
  if (p.kind === 'register') return '私密识牌确认中，牌值不公开。';
  if (p.kind === 'answer') return `待确认回答：${p.answer === true ? '是' : p.answer === false ? '不是' : '—'}`;
  if (p.kind === 'question') return `待确认问题：${questionText(p)}`;
  if (p.kind === 'final_submit') return `待确认最终猜测：${p.number ?? '—'}`;
  if (p.kind === 'reveal') return `待确认公开揭牌：${p.number ?? '—'}`;
  if (p.kind === 'exit') return '等待确认退出本局。';
  return '有待确认操作。';
}
export function resultText(state) {
  if (state?.phase !== 'finished' || !state.result) return '';
  const r = state.result;
  const parts = [labels.outcomes[r.outcome] || '本局结束'];
  if (Number.isInteger(r.revealed_number)) parts.push(`真实数字 ${r.revealed_number}`);
  if (Number.isInteger(r.lie_count)) parts.push(`假话 ${r.lie_count} 次`);
  return parts.join(' · ');
}
export function controlEvent(action, state, id) {
  if (!state?.game_id || state.phase === 'finished') throw new Error('当前没有活动对局');
  return {protocol_version:'1.0', request_id:id, game_id:state.game_id, input_epoch:state.input_epoch, source:'C', command_id:null, event_type:`control.${action}`, payload:action === 'exit' ? {confirmed:true} : {}};
}
export function resetEvent(module, previous, state, id) {
  if (!['A','B','D'].includes(module) || !/^[a-f0-9]{32}$/.test(previous || '')) throw new Error('模块绑定信息无效');
  const active = state?.game_id && state.phase !== 'finished';
  return {protocol_version:'1.0', request_id:id, game_id:active ? state.game_id : null, input_epoch:active ? state.input_epoch : null, source:'C', command_id:null, event_type:'control.module_reset', payload:{module,previous_instance_id:previous,confirmed_idle:true}};
}
export function allowedControls(state, writable, viewingHistory = false) {
  const active = Boolean(state?.game_id && state.phase !== 'finished');
  return {create:writable && !active && !viewingHistory, pause:writable && active && (!state.paused || state.resume_requested === true) && !viewingHistory, resume:writable && active && state.paused === true && !state.resume_requested && !viewingHistory, exit:writable && active && !viewingHistory};
}
export const errors = {
  INSTANCE_RETIRED:'C 已重启或旧实例已复位，请重新启动客户端并生成新实例号。', UNAUTHORIZED:'令牌无效或已更换，请重新解锁。', FORBIDDEN:'需要 C 操作员权限。', MODULE_OFFLINE:'必要模块离线，请检查 A、B、D 的心跳。', MODULE_NOT_READY:'模块尚未就绪或仍有任务在执行。', CAPABILITY_UNAVAILABLE:'模块缺少本轮所需能力。', RUNTIME_MODE_MISMATCH:'A/B 必须使用真实设备模式；D 仅纯策略可用 mock。', ROBOT_MODE_DISABLED:'服务未通过 --enable-robot 开放真实设备模式。', GAME_ACTIVE:'当前仍有活动或暂停中的对局。', STALE_INPUT:'对局阶段已变化，已刷新状态，请重新确认操作。', EXECUTOR_NOT_IDLE:'仍有执行中或状态未知的任务，请先等待终态或核对后复位。', MODULE_STILL_ONLINE:'旧实例仍有心跳，请先停止旧进程，并等待至少六秒。', INSTANCE_MISMATCH:'模块绑定已改变，请重新查询再复位。', MODULE_NOT_BOUND:'模块当前没有绑定，不需要复位。', JOURNAL_UNAVAILABLE:'日志保存失败，本次操作已回滚，请检查磁盘与权限。', REQUEST_CONFLICT:'请求编号与内容冲突，请核对操作记录。', INVALID_PHASE:'当前阶段不允许执行该操作。',
};

// Explain current recovery gates; never infer physical idleness from a heartbeat.
export function recoveryDiagnostics(state, operator, health, connected = true) {
  if (!state || state.phase === 'finished' || !state.paused) return {visible:false, items:[], blocked:false};
  const items = [];
  const add = (text, action, blocking = true) => items.push({text, action, blocking});
  if (!connected) add('裁判服务连接中断，无法核对恢复条件。','检查 SSH 服务终端和网络，连接恢复后刷新。');
  else if (!operator) add('尚未取得操作员诊断，无法确认执行器是否空闲。','解锁 C 操作权限；若已解锁，请刷新重试。');
  else {
    const names = {'speech.listen':'收音','speech.say':'播报','vision.capture':'识牌','registration.confirm':'私密确认','strategy.decide':'策略计算','motion.execute':'动作'};
    for (const t of operator.blocking_tasks || []) {
      const unknown = t.executor_state === 'unknown';
      add(`${t.target} · ${names[t.command_type] || t.command_type}：${unknown ? '执行状态未知' : t.cancel_requested ? '已请求停止，等待真实终态' : '等待结束回执'}${!unknown && Number.isFinite(t.remaining_ms) ? `；回执窗口剩余 ${Math.ceil(t.remaining_ms/1000)} 秒` : ''}（任务 ${t.command_id}）`,
        unknown ? '请对应成员检查原任务并补报终态；无法补报时，先停止旧进程、人工核对设备空闲，再复位对应模块。' : '等待模块回报完成、失败或取消。不要重复点击恢复；模块 ready 不能代替任务终态。');
    }
    if (state.runtime_mode === 'robot' && !operator.robot_enabled) add('当前裁判未开放真实设备模式。','先协调结束当前任务，再由 C 检查启动配置。');
    const needed = {A:['speech.say','speech.listen'],B:['vision.capture','registration.confirm'],D:operator.motion_enabled?['strategy.decide','motion.execute']:['strategy.decide']};
    for (const role of ['A','B','D']) {
      const m = operator.modules?.[role];
      const status = health?.modules?.[role] ?? m?.module_status ?? 'offline';
      const required = state.runtime_mode === 'robot';
      if (!m?.instance_id || status === 'offline') {
        add(`${role} 模块离线或尚未绑定。`, `请 ${role} 成员连接当前裁判；新实例绑定冲突时，按流程核对后复位。`, required);
        continue;
      }
      if (required && (status !== 'ready' || m.active_command_ids?.length)) add(`${role} 模块尚未就绪或仍上报活动任务。`,'等待该模块结束任务并更新心跳；不要把任务直接标为完成。');
      if (required && needed[role].some(c => !m.capabilities?.includes(c))) add(`${role} 缺少本轮必要能力。`,'请该成员核对客户端能力配置。');
      if (required && ((role !== 'D' && m.runtime_mode !== 'robot') || (role === 'D' && m.runtime_mode !== 'robot' && (operator.motion_enabled || !pureStrategyMock(m))))) add(`${role} 运行模式与真实设备对局不匹配。`,'A/B 需 robot；D 只有纯策略客户端可以使用 mock。');
    }
  }
  if (state.resume_wait_error) add(`上次等待恢复已停止：${errors[state.resume_wait_error] || state.resume_wait_error}`,'处理异常后重新点击恢复；当前仍保持暂停。');
  const blocked = items.some(i => i.blocking);
  return {visible:true, blocked, title:blocked ? '恢复前仍有条件待处理' : '当前未发现恢复阻塞项', items,
    summary:state.resume_requested ? '正在等待任务结束，随后恢复；可点“保持暂停”取消。' : blocked ? '点击恢复可请求收尾；状态未知时需核对处理后再恢复。' : '任务已结束。处理上述原因后，可重试恢复。'};
}
export function recoveryFailureVisible(failure, state, serverId) {
  return Boolean(failure && state?.paused && state.phase !== 'finished' && failure.gameId === state.game_id && failure.serverId === serverId && failure.epoch === state.input_epoch);
}

export function diagnosticEventText(row) {
  const reason = {TASK_FAILED:'任务失败',TASK_TIMEOUT:'任务超时',MODULE_OFFLINE:'模块心跳离线',EXPLICIT_PAUSE:'显式暂停请求'};
  const kinds = {motion_degraded:'本局动作已停用，策略继续',motion_reenabled:'已人工重新启用动作',resume_waiting:'已请求恢复，等待任务收尾',resume_cancelled:'已撤销等待恢复',resume_wait_failed:'恢复等待已停止，请核对',game_cleanup:'本局任务已请求清理',module_rebound:'离线空闲实例自动接替',paused:'对局暂停',resume:'恢复对局',exit:'结束对局','task.accepted':'任务已接收','task.started':'任务已开始','task.result':'任务已结束',result_rejected:'回执被拒绝'};
  const text = [row.at || '', kinds[row.kind] || '诊断事件', row.source ? `来源 ${row.source}` : '', reason[row.reason] || '', row.module || (row.modules || []).join('、'), row.command_type || '', row.code || '', row.status || '', Number.isInteger(row.input_epoch) ? `对局代次 ${row.input_epoch}` : '', Number.isInteger(row.command_epoch) ? `原任务代次 ${row.command_epoch}` : '', row.command_id ? `任务 ${row.command_id}` : ''].filter(Boolean).join(' · ');
  const differences = (row.differences || []).map(d => `${d.field}：原命令=${JSON.stringify(d.expected)}，回执=${JSON.stringify(d.actual)}`).join('；');
  return text + (differences ? '；字段差异：' + differences : '');
}

export function nextStep(state, operator, connected = true) {
  if (!connected) return {owner:'操作员',title:'服务连接中断，请先检查网络和裁判终端。'};
  if (!state) return {owner:'操作员',title:'选择玩法，查看开局自检后创建对局。'};
  if (state.pending?.kind === 'exit') return {owner:'玩家',title:'请确认退出，或说“取消”继续本局。'};
  if (state.paused) return {owner:'操作员',title:state.resume_requested ? '正在收尾，完成后执行已请求的恢复；无需重复点击。' : '对局已暂停，请处理原因后恢复或结束。'};
  const tasks = (operator?.blocking_tasks || []).filter(t => t.game_id === state.game_id);
  if (state.phase === 'finished') return {owner:tasks.length ? '机器人 / D、A' : '操作员',title:tasks.length ? '本局已结束，等待动作与播报完成后再开新局。' : '本局已结束，可查看结果或开始下一局。'};
  if (tasks.some(t=>t.command_type==='speech.say')) return {owner:'A / 机器人',title:'机器人正在播报，请听完提示后再回答。'};
  if (tasks.some(t=>t.command_type==='motion.execute') && !tasks.some(t=>t.command_type==='speech.listen')) return {owner:'D / 机器人',title:'机器人正在执行动作，请等待动作结束和下一步提示。'};
  const text = {
    registration_capture:['玩家 / B','请把牌面识别标记朝向摄像头，自己不要看牌面；保持不动。'],
    registration_confirm:['B 操作员','请在 B 的私密界面核对识牌结果，公开工作台不显示牌值。'],
    waiting_question:['玩家','请直接提问，例如“大于五吗”；无需确认。'],
    waiting_question_confirm:['玩家','请说“确认”提交问题，或说“取消”重新提问。'],
    waiting_strategy:['D / 机器人','正在计算下一步，请等待机器人提问或回答。'],
    waiting_answer:['玩家','请直接回答“是”或“不是”，不需要再次确认。'],
    waiting_answer_confirm:['玩家','当前旧版窗口仍需说“确认”或“取消”。'],
    waiting_final_confirm:['玩家','请听清最终猜测；准备好后说“确认”，有误可取消。'],
    reveal_capture:['玩家 / B','请出示本局最初藏的卡牌，标记完整朝向摄像头并保持不动。'],
    reveal_confirm:['玩家','请核对揭牌播报，说“确认”或“取消”重新出示卡牌。']
  }[state.phase] || ['操作员','请查看当前阶段与模块状态。'];
  return {owner:text[0],title:text[1]};
}
export function preflight({state,operator,health,connected,runtimeMode}) {
  const checks=[];const add=(ok,text,action)=>checks.push({ok:Boolean(ok),text,action:ok?'已满足':action});
  add(connected,'C 服务连接','检查网络与裁判终端。');
  add(Boolean(operator),'C 操作权限','先解锁操作员。');
  add(!state || state.phase==='finished','上一局已结束','先结束当前对局。');
  if (operator) {
    add(!(operator.blocking_tasks || []).length,'无遗留执行中或未知任务','等待真实终态；未知任务需核对后处理。');
    if(runtimeMode==='robot') add(operator.robot_enabled,'允许真实设备模式','由 C 核对启动参数。');
    const needed={A:['speech.say','speech.listen'],B:['vision.capture','registration.confirm'],D:operator.motion_enabled && runtimeMode==='robot'?['strategy.decide','motion.execute']:['strategy.decide']};
    for(const role of ['A','B','D']) {
      const m=operator.modules?.[role];
      add(m?.instance_id && (health?.modules?.[role] ?? m.module_status)==='ready' && !m.active_command_ids?.length,`${role} 已绑定、就绪且无活动任务`,`请 ${role} 检查客户端、当前 C 地址及实例号。`);
      add(needed[role].every(c=>m?.capabilities?.includes(c)),`${role} 必要能力齐全`,`请 ${role} 核对能力声明：${needed[role].join('、')}。`);
      if(runtimeMode==='robot') add(m && (role!=='D'?m.runtime_mode==='robot':m.runtime_mode==='robot' || (!operator.motion_enabled && pureStrategyMock(m))),`${role} 模式匹配`,`请 ${role} 使用正确模式；动作 D 需 robot。`);
    }
  }
  return {ready:checks.every(c=>c.ok),checks};
}

export function motionPresentation(state,operator,health) {
  const degraded=operator?.motion_status==='degraded';
  const d=operator?.modules?.D;
  const blocked=(operator?.blocking_tasks||[]).some(t=>t.command_type==='motion.execute');
  return {
    text: !operator ? '动作状态待查询' : degraded ? `本局动作已停用 · D ${health?.modules?.D==='ready' ? '策略通道就绪' : '状态待检查'}` : operator.motion_enabled ? '动作联动已启用' : '动作未启用',
    showReenable: degraded && Boolean(state?.game_id) && state.phase!=='finished',
    canReenable: degraded && state?.paused===true && health?.modules?.D==='ready' && !d?.active_command_ids?.length && !blocked,
  };
}
export function motionReenableEvent(state,operator,id) {
  if(!state?.paused || !operator?.motion_fault?.command_id || !operator?.modules?.D?.instance_id) throw new Error('请先暂停并检查 D 动作状态');
  return {protocol_version:'1.0',request_id:id,game_id:state.game_id,input_epoch:state.input_epoch,source:'C',command_id:null,event_type:'control.motion_reenable',payload:{module_instance_id:operator.modules.D.instance_id,failed_command_id:operator.motion_fault.command_id,confirmed_idle:true}};
}

export function acceptanceText(state) {
  if(state?.phase!=='finished') return '';
  const a=state.acceptance;
  const count=value=>Number.isInteger(value) && value>=0 ? String(value) : '未记录';
  const base=`${labels.modes[state.mode]||'未知玩法'} · 正式问答 ${Array.isArray(state.history)?state.history.length:0} 次`;
  if(a?.version!==1) return `${base}\n旧记录未采集暂停及动作统计。`;
  const status={disabled:'未启用',not_executed:'无执行回执',pending:'等待收尾',unknown:'执行状态未知',degraded:'本局已停用',failed:'有失败回执',reported_success:'收到成功回执',cancelled:'有取消回执'}[a.motion_status]||'未记录';
  return `${base} · 暂停 ${count(a.pause_count)} 次\n动作：${status}${a.motion_ever_degraded?' · 本局曾降级':''}\n成功回执 ${count(a.motion_success_count)} / 失败 ${count(a.motion_failed_count)} / 待收尾 ${count(a.motion_pending_count)} / 未知 ${count(a.motion_unknown_count)}\n动作回执不代表现场效果已验证。`;
}
export function faultGuidance(state,pause,operator) {
  if(!state?.paused || pause?.kind!=='paused' || pause.game_id!==state.game_id || pause.input_epoch!==state.input_epoch) return null;
  const owner=['A','B','D'].includes(pause.module)?pause.module:'操作员';
  const unknown=(operator?.blocking_tasks||[]).some(t=>t.executor_state==='unknown' && (t.command_id===pause.command_id || t.target===pause.module));
  if(unknown || pause.code==='EXECUTOR_STATE_UNKNOWN') return {owner,title:'执行状态尚未确定',action:`请 ${owner} 核对原任务并补报真实终态；无法补报时，先停止旧进程、确认设备空闲，再由 C 复位。`,next:'状态查清前保持暂停，不要强制标记完成。'};
  if(pause.reason==='EXPLICIT_PAUSE') return {owner:'操作员',title:'对局已手动暂停',action:'查看当前是否还有任务等待收尾。',next:'准备继续时点击恢复；服务端会再次核验。'};
  if(pause.reason==='MODULE_OFFLINE') return {owner:pause.modules?.filter(r=>['A','B','D'].includes(r)).join('、')||owner,title:'模块连接中断',action:'请对应成员检查客户端和网络，确认连接的是当前裁判实例。',next:'处理实例冲突并恢复就绪后，再恢复对局。'};
  const kind=pause.command_type,code=pause.code;
  if(owner==='B' && kind==='registration.confirm' && code==='CAPABILITY_UNAVAILABLE') return {owner,title:'B 私密确认不可用',action:'请 B 检查客户端是否在前台交互终端运行、Y/N 输入是否可用；也可能是输入已关闭，具体异常需查 B 日志。',next:'处理后点击恢复，重试私密确认；通常无需重启 C。'};
  if(owner==='B' && kind==='registration.confirm' && code==='TIMEOUT') return {owner,title:'B 私密确认等待超时',action:'请藏牌玩家查看 B 的私密窗口，按 Y 确认或 N 重新识别。',next:'恢复后按新一轮确认窗口操作，不使用旧窗口的结果。'};
  if(owner==='B' && kind==='vision.capture' && code==='NO_CARD') return {owner,title:'B 未获得稳定牌面',action:'请完整展示卡牌标记，放稳并减少遮挡、反光，B 检查相机画面。',next:'调整后点击恢复，重新识牌。'};
  if(owner==='B' && kind==='vision.capture' && code==='CAPABILITY_UNAVAILABLE') return {owner,title:'B 识牌能力或配置不匹配',action:'请 B 核对相机话题、标记字典和检测阈值是否与 C 命令一致；该错误不等于识牌超时。',next:'配置处理好并就绪后，再恢复重试。'};
  if(owner==='A' && kind==='speech.listen' && code==='NO_SPEECH') return {owner,title:'A 未取得语音回答',action:'请 A 检查录音服务与收音日志；漏听原因尚未确定。',next:'恢复后，玩家在新的收音窗口直接重答当前问题。'};
  if(owner==='A' && kind==='speech.say' && ['TTS_FAILED','TIMEOUT','CAPABILITY_UNAVAILABLE'].includes(code)) return {owner,title:'A 播报未正常完成',action:'请 A 检查播报服务和完成回执，确认旧播报已结束。',next:'处理后恢复，由 C 重述当前待办。'};
  if(owner==='D' && kind==='motion.execute') return {owner,title:'D 动作未正常完成',action:'请 D 查看本地动作日志，核对控制权限、设备状态和停稳情况；错误码不足以判定具体原因。',next:operator?.motion_status==='degraded'?'本局动作已停用；处理后可按需人工重新启用，不重放失败动作。':'真实终态和停稳确认后，再按恢复条件处理。'};
  if(code==='TIMEOUT' || pause.reason==='TASK_TIMEOUT') return {owner,title:'任务等待超时',action:`请 ${owner} 检查原任务是否仍在执行，并回报完成、失败或取消。`,next:'按下方收尾条件处理，不重复启动同一任务。'};
  return {owner,title:'任务故障待排查',action:`请 ${owner} 核对该任务的本地日志；当前错误码不足以确定底层原因。`,next:'处理原因并满足下方恢复条件后，再点击恢复。'};
}

export function gameRulesView(state) {
  if(!state) return {maximum:null,text:'等待创建对局。'};
  if(!Object.hasOwn(state,'rules')) return {maximum:7,text:'本局规则：原版 7 问 / 最多 1 次说谎；问法：大于、小于、等于。'};
  const r=state.rules;
  if(!r || !Number.isInteger(r.max_questions) || r.max_questions<0 || r.max_questions>32 || !Number.isInteger(r.max_lies) || r.max_lies<0 || r.max_lies>r.max_questions || !Array.isArray(r.question_types) || !r.question_types.length || r.question_types.some(k=>!['gt','lt','eq'].includes(k))) return {maximum:null,text:'规则字段不完整，请核对操作端；不按原版规则补记。'};
  const kinds=r.question_types.map(k=>({gt:'大于',lt:'小于',eq:'等于'}[k])).join('、');
  return {maximum:r.max_questions,text:`本局规则：最多 ${r.max_questions} 问 / 最多 ${r.max_lies} 次说谎；问法：${kinds}。${r.max_questions===0?'本局不提问，直接最终猜测。':''}`};
}
export function pureStrategyMock(module) {
  const allowed=new Set(['strategy.decide','strategy.configured_rules.v1','strategy.v2_session.v1']);
  return module?.runtime_mode==='mock' && Array.isArray(module.capabilities) && module.capabilities.includes('strategy.decide') && module.capabilities.every(cap=>allowed.has(cap));
}

export function v2SessionView(state,operator) {
  if(!operator) return {features:'解锁 C 后查询功能开关。',text:'会话任务状态待查询。',step:null};
  const flag=value=>value===true?'已启用':value===false?'未启用':'待查询';
  const features=`自定义规则：${flag(operator.configurable_rules_enabled)} · 增强会话：${flag(operator.v2_session_enabled)} · 动作：${flag(operator.motion_enabled)}`;
  const o=operator.session_overview;
  if(!o || o.game_id!==state?.game_id || o.input_epoch!==state?.input_epoch) return {features,text:state?'尚未取得当前对局的会话任务状态。':'等待创建对局。',step:null};
  const messages={no_game:'等待创建对局。',ordinary_game:'当前不是增强会话局；开启服务开关不代表普通开局自动进入 V2。',in_game:'本局进行中，局后任务尚未开始。',awaiting_operator:'本局已结束，等待操作端安排复盘或续局；也可能仅在操作终端展示。',recap_queued:'复盘播报已排队，等待 A 接收。',recap_accepted:'A 已接收复盘播报。',recap_running:'A 正在播报本局复盘。',recap_succeeded:'复盘播报成功回执已到，等待操作端安排下一步。',next_confirm_queued:'续局语音确认已排队，等待 A 接收。',next_confirm_accepted:'A 已接收续局收音任务。',next_confirm_running:'请玩家按操作端提示回答确认或取消。',next_confirm_succeeded:'续局收音回执已到；是否接受建议及下一局规则以操作端提交、C 实际开局为准。'};
  let text=messages[o.phase];
  if(!text) {
    const name=o.task?.kind==='recap'?'复盘播报':'续局语音确认';
    const status={failed:'失败',cancelled:'已取消',expired:'超时',unknown:'执行状态未知'}[o.task?.status]||'状态待核对';
    text=`${name}${status}。请 A 和操作端核对任务；原对局胜负不变。`;
  }
  const active=/(queued|accepted|running)$/.test(o.phase);
  const problem=['failed','cancelled','expired','unknown'].includes(o.task?.status);
  const step=state?.phase==='finished' && o.enhanced_game ? {owner:active ? o.phase==='next_confirm_running'?'玩家':'A' : problem?'A / 操作端':'操作端',title:text} : null;
  return {features,text,step};
}
