# V2 纯策略 D 的恢复诊断修正（2026-12-12）

原问题：开局自检已允许 D 在 mock 下声明 strategy.decide、strategy.configured_rules.v1、strategy.v2_session.v1，恢复诊断却仍要求 capabilities 恰好只有 strategy.decide，导致同一客户端前后判定不同。

修正：恢复诊断复用 pureStrategyMock，与后端允许的能力集合一致。C 启用动作时仍要求 motion.execute 及 D 实机模式；不把纯策略能力当作动作能力。A/B 的 robot 要求、真实终态和未知执行器保护均保持。

新增回归覆盖：V2 三项纯策略能力可用于无动作恢复；开启动作时该客户端不满足条件；mock 声明动作能力仍不通过。页面模型共 27 项测试通过。

现场对 04719ad 做了两处已知页面热修（能力要求与模式判断），备份及哈希放在机器人 roban_transfer_20261212/hotfix_backups。只改静态页面，未重启 C、A、B、D、千问或隧道。Ctrl+F5 即可刷新。

后续正式更新需在 C 停止后进行，更新入口只允许自动还原“版本=04719ad、唯一改动=model.mjs、内容哈希完全匹配”的本次热修，再快进到正式候选。其他本地改动一律拒绝覆盖。

B 的 MODULE_CONFLICT 是独立问题：必须确认旧 B 进程停止、相机任务空闲后，由 C 使用实际旧实例号执行模块复位。offline 与空任务列表不能替代现场空闲确认。A ASR_FAILED 的网络原因仍未证实，由 A 检查实际日志。
