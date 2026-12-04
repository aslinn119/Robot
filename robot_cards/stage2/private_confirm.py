import sys
import time
import select
import os


def private_confirm(candidate, timeout=30.0, cancel_event=None):

    # 提取裁判发送的候选信息
    candidate_id = candidate["candidate_id"]
    version = candidate["candidate_version"]
    value = candidate["value"]
    evidence_id = candidate["evidence_id"]

    if type(value) is not int or not 1 <= value <= 10:
        raise ValueError("无效的候选牌值")

    # 只能在独立私密终端执行
    if not sys.stdin.isatty():
        raise RuntimeError("需要独立交互终端")

    print("\n========== 私密登记确认 ==========")
    print("请仅由藏牌玩家查看以下内容")
    print("识别到的数字:", value)
    print("证据编号:", evidence_id)
    print("y: 确认")
    print("n: 拒绝")

    print("请输入 y/n: ", end="", flush=True)
    deadline = time.monotonic() + timeout

    try:
        while True:

            if cancel_event is not None and cancel_event.is_set():
                raise InterruptedError("任务已取消")

            remaining = deadline - time.monotonic()

            if remaining <= 0:
                raise TimeoutError("私密确认超时")

            print("请输入 y/n: ", end="", flush=True)

            # 设置输入等待上限，避免一直阻塞
            if os.name == "nt":
                import msvcrt
                if not msvcrt.kbhit():
                    time.sleep(min(remaining, 0.05))
                    continue
                line = msvcrt.getwch()
                if line == "\x03":
                    raise InterruptedError("任务已取消")
            else:
                ready, _, _ = select.select(
                    [sys.stdin], [], [], min(remaining, 0.25)
                )
                if not ready:
                    continue
                line = sys.stdin.readline()

            if not line:
                raise EOFError("私密终端已关闭")

            answer = line.strip().lower()

            if answer not in ("y", "n"):
                print("无效输入，请重新输入")
                continue

            # 只返回候选编号、版本及确认结果
            return {
                "candidate_id": candidate_id,
                "candidate_version": version,
                "confirmed": answer == "y"
            }

    finally:
        # 清除当前终端显示，减少秘密牌泄露
        print("\033[2J\033[3J\033[H", end="", flush=True)
