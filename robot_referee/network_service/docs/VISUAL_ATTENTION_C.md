# C 视觉注视/搜牌接入约定（2026-12-10）

状态：C 代码与离线测试已完成；D/B 客户端未由 C 修改，新增动作尚未实机验收。默认保持原 think 与静态识牌，现场启动脚本未自动打开新开关。不能仅凭 C 代码就声称新的视觉闭环已经完成。

## 1. 显式启用与能力握手
C 新参数：`--thinking-action look_at_person`、`--enable-card-search`。都要求既有 `--enable-robot --enable-motion`；默认分别为 think、关闭。

D 在原 capabilities 外显式声明 `motion.look_at_person`、`motion.search_card`（按实际支持声明）。仍保留 strategy.decide 与 motion.execute。旧 D 未声明时，C 不会发送未知动作：首问使用 think；识牌沿用静态 capture。无需为了兼容旧版伪造能力。

A/B 原接口不变。C 的新配置必须协调重启才生效。当前动作包的 start_c.sh 已补可选参数透传，原来不带参数的启动方式保持默认 think、不开搜牌。D 新客户端完成能力与回执约定后，可显式运行：
```bash
bash /home/lemon/team_project_d/next_game_auto_1g7xIY/start_c.sh --thinking-action look_at_person --enable-card-search
```
不要在 D 还未实现该合同前宣称新动作已联调通过。只想使用人脸注视时省略 --enable-card-search。

## 2. look_at_person
仅机器人猜牌的首问（player_hides、waiting_answer、history 为空、未暂停）允许，替换现有首问 think。其余 nod/shake/celebrate/bow 不变。
```json
{"action":"look_at_person","reason":"thinking","answer_id":null,"sync_group_id":"<32hex>"}
```
继续用原 motion.execute，game_id/input_epoch/command_id 沿用原命令信封。C 在该动作完成且回正/停稳、过渡播报结束后才宣读首问；不提前开首问收音。执行窗口沿用 15 秒，D 应预留收尾回传时间，不在超时边界才开始停止。

## 3. search_card
仅以下条件允许，其他情况拒绝：
- registration_capture 且 mode=robot_hides。
- reveal_capture 且 mode=player_hides，最终猜测已锁定为 1～10 的整数。
- paused/finished/确认阶段/策略阶段/答题阶段一律不搜。
```json
{"action":"search_card","reason":"card_search","answer_id":null,"sync_group_id":"<32hex>","phase":"reveal_capture","purpose":"reveal"}
```
不含 value、secret、marker_id、evidence_id 或人脸特征。D 只可使用位置，不可读秘密牌值。收到命令后按 command_id 检查取消/过期并持续响应；phase 或 epoch 失效时停下，不能把旧任务续到下一阶段。

C 顺序：D 搜索→D 确认停稳→B vision.capture→原私密确认或揭牌确认。B 连续帧采集与 motion 通道互斥，避免转头时采集；C 不让两者同时开工。D 动作未结束或状态未知时不放行 B。

## 4. 新动作的成功/失败回执（D 需配合）
旧动作仍使用原 `{action, executed}`，不强制改变旧客户端。两个新动作成功的 result 必须恰好为：
```json
{"action":"look_at_person","executed":true,"settled":true}
```
search_card 同理替换 action。settled=true 表示已实际停稳，并完成本动作约定的回正/安全姿态收尾，不是仅发布了关节指令。即使原任务已因暂停变旧代次，成功回执仍需满足该条件；回执不能推进旧流程。

失败使用原 status=failed/result=null/error 信封；新动作 error 增加 settled：
```json
{"code":"NO_FACE","message":"未找到可用人脸，已停稳","settled":true}
```
- look_at_person：NO_FACE 或 CAPABILITY_UNAVAILABLE 且 settled=true，C 才回退原 think，并重新绑定首问等待屏障。
- search_card：NO_TARGET、NO_CARD 或 CAPABILITY_UNAVAILABLE 且 settled=true，C 才回退静态 B 识牌。
- 无法确认停稳：`code=EXECUTOR_STATE_UNKNOWN, settled=false`；失败/取消缺少 settled=true 也视为状态未知。C 保持 unknown、暂停，不强制释放或续发动作；需现场核对后复位。
- 成功但 settled=false/缺字段会 BAD_RESULT，不接受为已完成。

## 5. B 可选 marker_center_px
B 原七字段回执继续接受。可额外增加且仅增加：
```json
{"marker_center_px":[320,240]}
```
与原七字段放在同一个 result，坐标必须为有限数字、不能是 bool，0≤x<640、0≤y<480。无可靠坐标时省略字段；未知字段、非法坐标仍拒绝。

坐标只存 C 内部候选元数据，不公开牌值、不把整份识牌回执转给 D。**单次成功 capture 的坐标不等于搜索过程的实时位置输入**：此时已接近进入确认阶段。D 的主动搜索/注视闭环仍需与 B 协调只含位置的实时通道，或自己的位置感知；本次 C 不虚构持续位置流，不将旧坐标当作实时观测。若使用其他图像分辨率，需另行约定，不能直接当 640×480 使用。

## 6. 验收范围
先跑离线协议，再单独实机验证 D 新动作的停稳/回正、丢失目标、取消和超时；最后再启用整局。C 只验证接入时序、回执和隐私边界，不能以软件测试替代视觉效果与关节方向标定。原可用版本与启动路径保留。
