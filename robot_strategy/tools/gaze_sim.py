"""头部视觉伺服的离线闭环仿真（模拟目标 + 模拟执行器，不连机器人）。

用线性小孔近似模拟"头部转 pan 度 → 目标在画面移动约 FX·tan(pan) 像素"，
演示控制器从初始偏差收敛到死区内、目标丢失后搜索、目标重现后重新跟踪。
仅用于离线验证控制方向与状态切换，真实像素-角度关系待实机标定。
"""
import math

from robot_strategy.gaze_controller import FX, GazeController

PX_PER_DEG = FX * math.tan(math.radians(1.0))  # ≈ 10.15 px/度


def simulate_track(offset_px, steps=40):
    c = GazeController()
    print(f"== 目标初始偏右 {offset_px}px，闭环跟踪 ==")
    for i in range(steps):
        # 自洽约定：pan 增 → 目标在画面右移（即头部朝目标反方向转则目标更偏）。
        # 控制器 pixel_error = center - target 使"目标偏右 → pan 减"，
        # 故 pan 减 → 目标像素回中。真实 pan 正负与左右转的对应需实机标定。
        cur_px = offset_px + c.pan * PX_PER_DEG
        pan, tilt = c.step((320 + cur_px, 240))
        if i % 5 == 0 or c.state == 'hold':
            print(f"  步{i:2d} pan={pan:7.2f} 剩余误差={cur_px:6.1f}px 状态={c.state}")
            if c.state == 'hold':
                print(f"  → 在第 {i} 步收敛进入 hold")
                break
    return c


def simulate_lost_and_search():
    c = simulate_track(120.0)
    print("== 目标丢失 20 帧（应保持→超时搜索）==")
    for i in range(20):
        c.step(None)
        if i in (3, 15, 19):
            print(f"  丢帧{i:2d} pan={c.pan:7.2f} 状态={c.state}")
    print("== 目标重现（搜索中检测到，应切回 track/hold）==")
    c.step((320, 240))
    print(f"  重现后 pan={c.pan:7.2f} 状态={c.state}")


if __name__ == '__main__':
    simulate_track(120.0)
    print()
    simulate_lost_and_search()
