# C 本局动作降级（2026-12-10）

## 行为

D 的策略和动作分开处理。普通动作（nod、shake、think、celebrate、bow）明确失败后，C 记录本局动作降级，取消尚未执行的动作，后续仅保留原语音与猜牌策略。不会把失败动作记为成功，不重放，不自动抢占控制权限。

失败回执含 EXECUTOR_STATE_UNKNOWN，或显式 settled=false 时，执行器保持 unknown，对局暂停；ready 心跳不能代替真实终态。新注视/寻牌动作继续沿用原有 settled 约定与无目标回退规则，不作为普通动作失败吞掉。

排队寻牌动作被降级撤销时，转原地静态识牌，避免 B 等待不存在的后续命令。已接收、执行中的其他动作只请求取消，仍需真实终态。暂停时不新增收音。

降级只针对本局；新局从原配置开始。工作台显示“本局动作已停用”，同时独立显示 D 策略通道状态。D 的通知接口增加 motion_degraded 通知，仍需 D 启动原有通知监听工具才能在终端看到。

## 人工重新启用

先暂停本局，由 D 核对控制权限并完成设备空闲检查。在工作台点击“重新启用本局动作”，勾选已完成检查。C 再校验 D 当前绑定、在线、robot 模式、motion.execute 能力、ready 心跳和无遗留动作任务。

只启用后续动作，不补播失败动作、不自动恢复对局；需要继续游戏时再点击恢复。

事件入口：POST /api/v1/events，Authorization 使用 C 令牌。事件类型 control.motion_reenable。外层 game_id/input_epoch 必须绑定当前暂停对局，command_id=null；payload 精确如下：

```json
{
  "module_instance_id": "D当前实例号",
  "failed_command_id": "operator.motion_fault.command_id",
  "confirmed_idle": true
}
```

request_id 为新的 32 位小写 hex；重试沿用原 request_id 与完全相同内容。成功返回 disposition=applied，不修改失败任务终态。非 C 返回 FORBIDDEN；未暂停/未降级返回 INVALID_PHASE；不同 D 绑定返回 INSTANCE_MISMATCH；故障或代次变化返回 STALE_INPUT；未确认空闲返回 IDLE_CONFIRMATION_REQUIRED；动作未结束或未知返回 EXECUTOR_NOT_IDLE；D 离线返回 MODULE_OFFLINE，能力/模式不符返回 CAPABILITY_UNAVAILABLE。

## 部署

只改 C。同步代码不会改变运行中的 Python 进程，需要结束本局、重启 C，工作台 Ctrl+F5 刷新后生效。D 控制 ID 不为 2 的实际问题仍由 D 处理，本功能只避免同一故障导致本局动作连续失败。
