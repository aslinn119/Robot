"""Public acceptance counters: task receipts are evidence, never hardware certification."""
STATUSES = {'disabled','not_executed','pending','unknown','degraded','failed','reported_success','cancelled'}


def project(state, tasks):
    raw = state.get('acceptance')
    if not isinstance(raw,dict) or raw.get('version') != 1:
        return None
    motions = [t for t in tasks.values() if t['command']['game_id']==state['game_id'] and t['command']['command_type']=='motion.execute']
    counts = {name:sum(t['status']==name for t in motions) for name in ('succeeded','failed','cancelled')}
    unknown = sum(t['executor_state']=='unknown' for t in motions)
    pending = sum(t['status'] in ('queued','accepted','running') for t in motions)
    enabled = raw.get('motion_enabled') is True
    status = ('disabled' if not enabled else 'unknown' if unknown else 'pending' if pending else 'degraded' if state.get('motion_degraded') else 'failed' if counts['failed'] else 'cancelled' if counts['cancelled'] else 'reported_success' if counts['succeeded'] else 'not_executed')
    return dict(version=1,pause_count=raw.get('pause_count',0),motion_enabled=enabled,motion_ever_degraded=raw.get('motion_ever_degraded') is True,
                motion_status=status,motion_success_count=counts['succeeded'],motion_failed_count=counts['failed'],motion_cancelled_count=counts['cancelled'],motion_unknown_count=unknown,motion_pending_count=pending)


def public_summary(state):
    raw = state.get('acceptance')
    if not isinstance(raw,dict) or raw.get('version') != 1:
        return None
    output = {key:raw.get(key) if type(raw.get(key)) is int and raw[key]>=0 else None for key in ('pause_count','motion_success_count','motion_failed_count','motion_cancelled_count','motion_unknown_count','motion_pending_count')}
    output.update(motion_status=raw.get('motion_status') if raw.get('motion_status') in STATUSES else 'unknown',motion_ever_degraded=raw.get('motion_ever_degraded') is True)
    return output
