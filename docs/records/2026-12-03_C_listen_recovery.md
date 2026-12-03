# C：现场静默导致暂停与执行器阻塞修复

现场证据：2026-12-03 对局 13aeacd47f734828809f2fa15cda4129，无已确认问答，剩余七次，后由操作员退出。A/B/D 心跳均可正常，A 报 robot、B/D 报 mock。

故障链：普通 speech.listen 返回 NO_SPEECH → C 立即 pause → 暂停控制窗口过期为 unknown → 晚到失败被“重复 pause”拒绝回滚 → 新局被旧 unknown 阻塞。

原回归测试在修复前出现两项断言失败和一项 INVALID_PHASE 异常。修复后同一反馈链通过，并增加有限重试、计次保持、回滚与阻塞定位测试。详情及启动配置见 [LISTEN_RECOVERY.md](../../robot_referee/network_service/docs/LISTEN_RECOVERY.md)。

C 不把 unknown 无条件改成 idle：只有真实终态、人工确认空闲后的复位，或服务器重启归档旧局才释放。未修改 A 的识别算法、D 的策略或设备动作。
