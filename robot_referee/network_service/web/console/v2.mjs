export const phases = {idle:'等待开局',starting:'正在准备',negotiating:'正在语音协商规则',playing:'V2 对局进行中',reviewing:'正在生成并播报复盘',confirming_next:'等待玩家语音决定续局',awaiting_next:'复盘已生成，等待选择',error:'会话需要处理'};
export function optionsFrom(values) {
  const q=Number(values.max_questions), l=Number(values.max_lies);
  if(!Number.isInteger(q)||!Number.isInteger(l)||q<0||q>32||l<0||l>q) throw new Error('提问次数须为 0～32 的整数，谎言次数须为 0～提问次数。');
  return {mode:values.mode,runtime_mode:values.runtime_mode,rule_source:values.rule_source,max_questions:q,max_lies:l,voice_next:values.voice_next===true};
}
export function sessionView(session, available) {
  const phase=session?.phase||'idle';
  const active=['starting','negotiating','playing','reviewing','confirming_next'].includes(phase);
  return {title:phases[phase]||phase,active,canStart:available&&session?.enabled===true&&!active,
    canNext:available&&phase==='awaiting_next'&&Boolean(session?.review),
    rules:session?.rules ? `${session.rules.max_questions} 问 / 最多 ${session.rules.max_lies} 次说谎` : '规则在正式开局时冻结。'};
}
