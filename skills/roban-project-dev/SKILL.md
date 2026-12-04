---
name: roban-project-dev
description: 开发 Roban 多轮猜牌课程项目时使用，涵盖银灯的 D 模块、A/B/C 对接、同机实验复用、Git 协作、机器人部署及验收。
---

# Roban 多轮猜牌项目开发

## 接手续做

先读 ChatGPT 项目工作区 `AGENTS.md` 的当前交接，再读对应模块的 README 与 `docs/records/` 最新专项记录。12 月 5 日从 `.work/Alice_D_motion/docs/records/2026-12-05_D_lab_runbook.md` 起步。课程资料根目录为 `D:\黑猫的银灯\Documents\目前的任务\机器人交互`，个人仓库位于其下的 `大作业选题\大作业\Alice_D`。当前可写工作树位于 ChatGPT 项目目录。遇到不同版本的记录，按代码版本、运行地点和实际验证结果判断。

| 开发问题 | 直接查阅 |
| --- | --- |
| 产品行为、分工和验收 | 课程目录下《大作业选题/Roban多轮猜牌交互机器人计划书.pdf》。第 2 页看交互，第 3–5 页看架构、千问和算力，第 6–8 页看接口、里程碑和验收 |
| 关节编号、方向、角度单位、限幅与控制接口 | 课程目录下《项目记忆.md》和《记录md/Roban关节参数与控制接口_第六章_2026-10-14.md》，可回查《仿人机器人建模与控制》PDF 第 273–318 页及第 18–20 页 |
| 连接和既往操作 | 课程目录下《记录md/机器人交互_连接与检测记录_2026-09-24.md》及相应实验目录。查零点、离线镜像的厂商手册位于“大作业选题” |
| 已有动作、控制入口及效果 | 仓库 docs/reference/robot_actions_2026-11-19/README.md、robot_strategy/README.md 和 docs/records/2026-11-19_D_stage1.md |
| 2.0 公共接口与部署 | 从 GitHub 最新 `main` 读取根目录 `TEAM_INTERFACE.md` 与 `robot_referee/network_service/docs/`。先对照 `CARD_GAME_RULES.md`、`MODULE_RESET_AND_ROBOT_MODE.md` 和 `ANSWER_FLOW.md` 的最新流程。旧 v0.2/v0.3 文档供历史回查 |

## 在个人分支开发

读取仓库、查看队友提交、执行 git fetch 或 git pull 更新代码可直接进行。执行 git commit 或 git push 前，先取得银灯对本次操作的明确同意。已一次授权“提交并推送”时直接执行两步；仅获准提交时，推送前再确认。拉取时保留已有本地修改。

用 `git rev-parse --show-toplevel`、`git remote get-url origin` 和 `git status -sb` 核对位置、远端及已有改动。团队远端为 https://github.com/aslinn119/Robot 。工作区 `.work/Alice_D_stable` 上的 `feat/d-platform-strategy` 是稳定基线，`.work/Alice_D_motion` 上的 `feat/d-motion-prep` 保留联调与未实机候选。先查看最新分支再编辑。两份工作树共享本地 D 引用，课程盘仓库另有原开发分支。工作区根目录的 `D_stage1` 及 `.work/Alice_D` 供早期历史对照。提交前按路径检查暂存差异，涉及 main 的合并或历史调整按项目授权处理。

## 离线与联调

在相应 D 工作树根目录设置 PYTHONPATH 为 `robot_strategy/src`，用 D 盘 Anaconda 运行 `python -m unittest discover -s robot_strategy/tests -v` 及 `python robot_strategy/scripts/verify_strategy.py --all-openings`。修改猜牌策略后核对每个秘密数、全真及一次假答路径的唯一性，按版本记录路径数和最大深度。提前分支提供 `robot_strategy/tools/verify_team_flow.py`，用 C 主线、A 恢复分支与 B 阶段二源码测试完整软件对局。

猜牌端只消费 C 已提交的公开历史，改口后从修正历史重新推导。玩家藏牌开局盲猜，锁定最终猜测后才揭牌。机器人藏牌先由 B 登记，再由 D 基于本方牌值和本局回答计划生成建议，C 负责提交计次。当前 C 主线的实机对局关闭动作派发，Windows 使用 `d_team_agent.py --strategy-only`，先加 `--check-only` 核对版本和角色权限。动作联调由现场负责 C 启用独立实例，与 A 分别记录播报和动作结果。观察牌区先确认姿态到位，再由 B 取得新帧。按模拟闭环、单向实机、双向实机推进，用连续十局覆盖两种角色。

## 同一台机器的动作复用

沿用 10.129.108.111 的实验配置与已验证操作，优先复用已有脚本和动作。区分教材值、换算值与现场观察。资料已标出肩肘方向、关节 ID 及头部 pitch 限幅疑点，改动涉及这些轴时查对应记录。每次上机只核对会变化的条件，如控制者、队列、当前姿态和脚本版本。课程旧环境记录与 D 程序在机器人 Python 3.8.10 的运行记录分别适用，部署时选用对应解释器。

动作先预览，现场确认停止方式并取得控制权后逐个执行。队列清空、控制器完成和肉眼观察分项记录。12 月 3 日已通过原版点头 10°、摇头左右各 12°，独立语音测试的动作启动到请求播报等待为 0.30/0.50 秒。抬头接回正、加快偷笑和示教鞠躬接新局也已独立实测。更多证据见 `docs/records/2026-12-04_D_lab_review.md`。每次完成开发，将分支版本、命令、环境、现象及待验事项写入 D 仓库 `docs/records/` 并更新项目交接。
