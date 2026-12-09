# 公开验收记录导出

2026-12-03。只导出公开状态，不读取私密日志、令牌、任务 payload 或图片。

## 控制台使用

在“已确认问答”下面选择 Markdown 报告、CSV 表格或 JSON 数据，点击“导出本局”。查看历史时导出所选历史局，不会误导出当前局。“最近对局”右上角可导出最近二十局汇总 CSV。

导出只读，不需要 C 令牌，不创建任务、不扣次数，不触发任何设备。更新代码并重启服务后生效。

## API

- GET `/api/v1/games/<game_id>/export?format=md`：Markdown 报告。
- GET `/api/v1/games/<game_id>/export?format=csv`：UTF-8 BOM CSV，可由 Excel 打开。
- GET `/api/v1/games/<game_id>/export?format=json`：公开结构化记录，默认格式。
- GET `/api/v1/games/export?format=csv&limit=20`：最近对局汇总，limit 为 1～100，默认 20。

成功为实际下载内容，带 Content-Disposition: attachment，不再套统一 JSON 信封。失败仍使用标准 JSON 错误信封；不支持的格式/limit 返回 400，非法或不存在的局号为 404。

## 包含的信息

局号、玩法、runtime_mode、阶段、开始/结束时间、可计算的用时、已确认问答、剩余次数、最终猜测。只有 phase=finished 时包含已公开的结果、牌值和假话次数。

进行中记录标 active；正常猜中/猜错标 normal；invalid、exited、interrupted 分别记录。mock/robot 分列，不混合计算真实设备成功率。空问答局也有一行 CSV 概要，不能当成完整对局。

时间缺失、格式不合法或结束早于开始时，用时留空，不猜测数值。导出采用字段白名单；即使原始状态误含私密字段，也不会直接序列化整个源对象。CSV 对可能被解释为公式的文本进行转义。

## 不代表什么

`runtime_mode=robot` 仅表示运行配置，并不证明硬件已经验收。JSON 固定标注 hardware_validation=not_assessed。真实语音、识牌质量、人工介入、故障次数及视频编号应人工补充，不从公开状态编造这些指标。

本导出不统计暂停总时长或模块响应延时，也不承诺每条历史记录都有完整运行证据。任务计时与设备验证应使用各模块自己的证据。

## 验收证据建议

把单局报告、控制台截图、参与模块版本和现场观察放在同一个验收目录；公开材料不要包含 runtime/team_tokens.sh、network_private.json 或原始识牌图片。
