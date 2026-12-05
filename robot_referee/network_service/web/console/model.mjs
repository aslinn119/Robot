export const labels = {
  phases: {idle:'等待创建', registration_capture:'等待开局识牌', registration_confirm:'等待私密确认', waiting_question:'等待玩家提问', waiting_question_confirm:'等待问题确认', waiting_strategy:'策略计算中', waiting_answer:'等待玩家回答', waiting_answer_confirm:'等待回答确认', waiting_final_confirm:'等待最终猜测确认', reveal_capture:'等待最终揭牌', reveal_confirm:'等待揭牌确认', paused:'对局已暂停', finished:'本局已结束'},
  modes: {player_hides:'机器人猜牌', robot_hides:'玩家猜牌'},
  statuses: {ready:'已就绪', busy:'执行中', offline:'离线', degraded:'未就绪', unknown:'状态未知'},
  outcomes: {guesser_win:'猜牌方获胜', hider_win:'藏牌方获胜', invalid:'本局无效', exited:'已主动结束', interrupted:'对局中断'},
};
export const descriptions = {
  idle:'选择玩法，在模块准备好后开始。', registration_capture:'卡牌正面朝机器人，玩家不要看牌面。', registration_confirm:'由 B 的私密界面确认识别结果，公开页面不显示牌值。', waiting_question:'机器人已记住卡牌，等待玩家提出问题。', waiting_question_confirm:'问题复述后需确认；确认前不消耗提问次数。', waiting_strategy:'D 仅提供策略建议，C 核验后才提交。', waiting_answer:'请直接回答“是”或“不是”；没听清时会提示重答。', waiting_answer_confirm:'回答等待确认，取消不扣次数。', waiting_final_confirm:'最终猜测等待确认，尚未结束对局。', reveal_capture:'最终猜测已锁定，现在把牌面展示给摄像头。', reveal_confirm:'确认公开揭牌结果后，裁判才能判定胜负。', paused:'先排查模块或任务状态，再由操作员显式恢复。', finished:'可查看公开记录，或准备下一局。',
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
  return {create:writable && !active && !viewingHistory, pause:writable && active && !state.paused && !viewingHistory, resume:writable && active && state.paused === true && !viewingHistory, exit:writable && active && !viewingHistory};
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
      add(`${t.target} · ${names[t.command_type] || t.command_type}：${unknown ? '执行状态未知' : '等待结束回执'}（任务 ${t.command_id}）`,
        unknown ? '请对应成员检查原任务并补报终态；无法补报时，先停止旧进程、人工核对设备空闲，再复位对应模块。' : '等待模块回报完成、失败或取消。不要重复点击恢复；模块 ready 不能代替任务终态。');
    }
    if (state.runtime_mode === 'robot' && !operator.robot_enabled) add('当前裁判未开放真实设备模式。','先协调结束当前任务，再由 C 检查启动配置。');
    const needed = {A:['speech.say','speech.listen'],B:['vision.capture','registration.confirm'],D:['strategy.decide']};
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
      if (required && ((role !== 'D' && m.runtime_mode !== 'robot') || (role === 'D' && m.runtime_mode === 'mock' && (m.capabilities?.length !== 1 || m.capabilities[0] !== 'strategy.decide')))) add(`${role} 运行模式与真实设备对局不匹配。`,'A/B 需 robot；D 只有纯策略客户端可以使用 mock。');
    }
  }
  const blocked = items.some(i => i.blocking);
  return {visible:true, blocked, title:blocked ? '恢复前仍有条件待处理' : '当前未发现恢复阻塞项', items,
    summary:blocked ? '按下列提示处理后刷新，再显式恢复对局。' : '执行器记录已空闲。可点击“恢复对局”，服务端仍会再次核验；不会自动恢复。'};
}
export function recoveryFailureVisible(failure, state, serverId) {
  return Boolean(failure && state?.paused && state.phase !== 'finished' && failure.gameId === state.game_id && failure.serverId === serverId && failure.epoch === state.input_epoch);
}

export function diagnosticEventText(row) {
  const reason = {TASK_FAILED:'任务失败',TASK_TIMEOUT:'任务超时',MODULE_OFFLINE:'模块心跳离线',EXPLICIT_PAUSE:'显式暂停请求'};
  const kinds = {game_cleanup:'本局任务已请求清理',module_rebound:'离线空闲实例自动接替',paused:'对局暂停',resume:'恢复对局',exit:'结束对局','task.accepted':'任务已接收','task.started':'任务已开始','task.result':'任务已结束',result_rejected:'回执被拒绝'};
  const text = [row.at || '', kinds[row.kind] || '诊断事件', row.source ? `来源 ${row.source}` : '', reason[row.reason] || '', row.module || (row.modules || []).join('、'), row.command_type || '', row.code || '', row.status || '', Number.isInteger(row.input_epoch) ? `对局代次 ${row.input_epoch}` : '', Number.isInteger(row.command_epoch) ? `原任务代次 ${row.command_epoch}` : '', row.command_id ? `任务 ${row.command_id}` : ''].filter(Boolean).join(' · ');
  const differences = (row.differences || []).map(d => `${d.field}：原命令=${JSON.stringify(d.expected)}，回执=${JSON.stringify(d.actual)}`).join('；');
  return text + (differences ? '；字段差异：' + differences : '');
}
