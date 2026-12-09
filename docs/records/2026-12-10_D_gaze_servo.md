# 2026-12-10 · 基于视觉伺服的主动注视与目标搜索（离线设计与首版核心）

> 分支：feat/d-motion-prep（开发分支，未实机）。本阶段完成资源调查 + 纯函数核心 + 状态机 + 16 项单测；
> ROS 检测前端、头部执行器、与现有动作仲裁、实机验证为下一步。

## 一、可复用的课程实验与厂家资源（已查证）

| 资源 | 位置 | 复用点 |
| --- | --- | --- |
| 厂家人脸检测 | `haarcascade_frontalface_alt2.xml`（机器人本机 `ros_actions_node/scripts/tracking/`） | **Haar Cascade，无需下载模型** |
| 人脸检测服务 | `ros_face_node/face_detect`（`facedetect_node.py`） | 返回 `[cx, cy, area]`（人脸中心+面积） |
| 厂家人脸追踪案例 | `ros_actions_node/scripts/人脸追踪案例.py` | 完整 IBVS：检测→中心→像素误差→比例控制(step 0.01)+死区(15px)+限幅(pan±90/tilt±25)→`HeadPosition` 话题 |
| 相机内参 | `ar_tag_detect/camera_info/head_camera.yaml` | 640×480，fx=581.53/fy=586.66/cx=332.72/cy=243.34，plumb_bob 畸变 |
| B 的 ArUco | `robot_cards/detect_camera.py` | `DICT_4X4_50`，`detectMarkers` 返回 `corners`（4 角点，可求中心），话题 `/camera/color/image_raw` |

**关键结论**：
1. 厂家有人脸检测 = Haar Cascade，模型已在机器人本机，**无需额外下载**。
2. 相机话题 `/camera/color/image_raw`，人脸检测节点 `ros_face_node` 已随 `run_hlw_mic.launch`/`run.launch` 启动（launch 第 33-35 行）。
3. 摄像头随头部运动（`head_camera` 是头部相机），所以转头会改变观察方向——正是视觉伺服的前提。

## 二、B 的 ArUco 能否用于视觉伺服（结论）

`detectMarkers` 返回 `corners`（4 角点），对 4 角点取均值即得卡牌中心，**无需额外训练模型**。但当前 B 的 `detect_camera.py` 只打印 ID→牌值，**没有对外输出中心坐标**。因此 D 的卡牌对准需要：
- 短期：D 用独立适配器/模拟坐标先验证控制能力（本次已完成）；
- 正式：请 B 在 `vision.capture` 结果或独立话题里附带 `marker_center_px`（或角点），见文末接口清单。

## 三、控制方案及选择依据

**方案：像素比例控制为主 + 相机内参角度估计为辅（对照实验），死区 + 单步限幅 + EMA 平滑 + 状态机 + 九点搜索。**

- **像素比例控制**：`step = gain × error_px`，gain=0.01、死区 15px、单步限幅 2°。选择理由：厂家人脸追踪案例已实机验证此思路，简单稳定，不依赖精确内参。
- **相机内参角度估计**：`angle = atan2(error_px, fx)`，作为对照实验（研究内参估计是否比纯像素比例更准）。
- **死区 15px**：人脸/卡牌在中心附近时保持不动，避免几像素抖动频繁摆头。
- **EMA 平滑（α=0.3）**：抑制检测框抖动。
- **单步限幅 2°**：防过冲，配合低速执行。
- **限幅 pan±90 / tilt±25**：沿用厂家追踪案例的安全范围。
- **状态机**：`idle/search/track/hold/lost`——目标丢失先保持 15 帧（不立即搜索），超时才搜索；搜索九点扫描，扫完无目标则失败退出（idle），避免无限制摆头。
- **多人**：优先距离上一目标最近（连续性），其次距离中心最近，不引入身份识别。

## 四、本次已完成的离线工作

- 新增 `robot_strategy/src/robot_strategy/gaze_controller.py`：
  - 纯函数：`pixel_error` / `angle_from_pixels` / `control_step` / `smooth` / `clamp_angle` / `pick_target`
  - 状态机 `GazeController`：`start/stop/step`，实现 search→track→hold→lost→search 的切换与九点搜索
- 新增 `robot_strategy/tests/test_gaze_controller.py`：**16 项单测通过**，覆盖误差计算、角度估计、死区/增益/限幅、平滑、多人选择、状态切换、搜索找到即停、搜索耗尽退出、丢失保持。

## 五、待实机验证（下次进实验室）

1. 头部关节方向：`pan`/`tilt` 的正负与"左转/右转/抬头/低头"的对应（需标定，符号在 `pixel_error` 注释里已留待确认）。
2. 控制速度/反馈延迟：HeadPosition 发布频率、检测服务 `face_detect` 的调用耗时。
3. 人脸检测在真实光照/距离下的稳定性、多人时的目标保持。
4. 卡牌对准：B 提供中心坐标后，验证 D 转头让卡牌完整进入识别区、提升识牌成功率。
5. 与固定动作仲裁：表情动作（nod/shake/think）时暂停跟踪、结束后恢复、识牌时切卡牌观察。

## 六、与 B/C 的接口与接入清单（待沟通）

**B（刘九尔）**：
1. 卡牌识别结果能否在 `vision.capture` 回执里附带 `marker_center_px`（或 4 角点）？D 只需位置，**不碰牌值**（秘密牌值不能给猜牌策略）。
2. 识别有效区域（ROI/尺寸）是多少？D 的目标是把卡牌中心对准该区域，而非整图几何中心。

**C（刘杰）**：
1. 游戏流程里哪些环节允许 D 主动搜索卡牌？规则禁止在不能观察秘密牌的环节搜索——需要 C 明确允许触发 `look_at_card`/`search_target` 的 phase。
2. 能否把「我想好了」的固定抬头（`head_toward_face`）升级为 D 的 `look_at_person`（视觉注视玩家）？需要 C 在 `motion.execute` 的 action 里新增或替换，或 D 侧在 think 动作里内嵌视觉注视。

以上均需与队友协商后再改，本次未动 B/C 代码。
