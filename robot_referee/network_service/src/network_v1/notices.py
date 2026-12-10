"""Owner-scoped fault notices; deliberately excludes task inputs and private card data."""
import hashlib,json
from .transport import ProtocolError

def module_notices(coordinator, role, module):
    if module not in ('A','B','D'):raise ProtocolError(400,'BAD_REQUEST')
    if role not in ('C',module):raise ProtocolError(403,'FORBIDDEN')
    with coordinator.lock:
        gid=coordinator.state['game_id'] if coordinator.state else None
        notices=[]
        for row in coordinator.diagnostic_events:
            if row.get('game_id')!=gid:continue
            if row.get('module')!=module and module not in row.get('modules',[]):continue
            kind=row.get('kind');reason=row.get('reason');code=row.get('code')
            if kind=='task_fault':text='你的模块上报任务失败。请检查本机设备或日志；C 可能正在按规则重试，请勿重复启动客户端。'
            elif kind=='paused' and reason=='MODULE_OFFLINE':text='C 检测到你的模块心跳离线。请检查网络和客户端进程；离线不等于设备已经停止。'
            elif kind=='paused' and reason in ('TASK_FAILED','TASK_TIMEOUT'):text='你的任务失败或超时，已导致对局暂停。请检查模块日志并补报真实终态，不要直接把任务标为成功。'
            elif kind=='motion_degraded':text='本局普通动作已停用，语音与策略继续。请检查动作权限；处理后由 C 暂停并人工重新启用，不重放失败动作。'
            elif kind=='result_rejected':text='你的任务回执被 C 拒绝。请核对原命令绑定字段，保留待处理终态，不要仅切回 ready。'
            elif kind=='connection_rejected':text='连接实例被拒绝。C 重启或复位后需生成新实例号；若旧绑定仍在线，先停止旧客户端。'
            else:continue
            key=hashlib.sha256(json.dumps(row,sort_keys=True).encode()).hexdigest()[:24]
            notices.append(dict(id=key,module=module,at=row.get('at'),game_id=gid,command_id=row.get('command_id'),command_type=row.get('command_type'),code=code or reason,message=text,differences=row.get('differences',[])))
        return dict(server_instance_id=coordinator.instance,module=module,game_id=gid,notices=notices[-50:])
