#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""可重复的离线四模块（A+B_mock+C_durable+D_strategy）整局验收脚本。

特点：
1. 每次运行创建独立目录 `runtime/offline_acceptance/run-<ts>-<id>/`，绝不触碰或删除 C 默认持久化文件。
2. 四个子进程输出全部重定向到本次目录的独立日志文件，失败或超时打印各进程退出码与日志末尾。
3. 通过 A 在完成 `drain()` 后输出的 `listen.ready` 事件（按 `command_id` 去重）驱动输入，不使用固定 sleep。
4. 对结束状态、结束原因、揭牌值、提问历史与计次、盲猜阶段无视觉采集等做严格断言，并记录随机性说明与启动参数。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple
from urllib.request import Request, urlopen

REPO_ROOT = Path(__file__).resolve().parents[2]
REFEREE_SRC = REPO_ROOT / "robot_referee" / "network_service" / "src"
REFEREE_TOOLS = REPO_ROOT / "robot_referee" / "network_service" / "tools"
SPEECH_SCRIPTS = REPO_ROOT / "robot_speech" / "scripts"
ACCEPTANCE_BASE = REPO_ROOT / "runtime" / "offline_acceptance"


def _http_json(url: str, *, method: str = "GET", headers: dict | None = None, body: dict | None = None) -> dict:
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = Request(url, data=data, method=method, headers=headers or {})
    with urlopen(req, timeout=5) as resp:
        return json.load(resp)


def _wait_health(base_url: str, timeout: float = 15.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            res = _http_json(f"{base_url}/api/v1/health")
            modules = (res.get("data") or {}).get("modules") or {}
            if all(modules.get(r) == "ready" for r in ("A", "B", "D")):
                return res
        except Exception:
            pass
        time.sleep(0.2)
    raise TimeoutError(f"等待 A/B/D 在线超时：{base_url}")


def _create_game(base_url: str, token_c: str, mode: str) -> dict:
    return _http_json(
        f"{base_url}/api/v1/games",
        method="POST",
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Authorization": f"Bearer {token_c}",
            "X-Roban-Instance": uuid.uuid4().hex,
            "Idempotency-Key": uuid.uuid4().hex,
        },
        body={"protocol_version": "1.0", "mode": mode, "runtime_mode": "mock"},
    )["data"]["state"]


def _eval_question(secret: int, q: dict) -> bool:
    comp = q["comparison"]
    num = q["number"]
    if comp == "gt":
        return secret > num
    if comp == "lt":
        return secret < num
    return secret == num


def _wait_listen_ready(
    base_url: str,
    a_log_path: Path,
    seen_commands: Set[str],
    *,
    timeout: float = 15.0,
) -> Tuple[Optional[str], List[str]]:
    """等待 A 完成 drain() 后发出新的 `listen.ready` 事件，按 command_id 去重；若对局已结束则返回 (None, [])。"""
    deadline = time.monotonic() + timeout
    last_state_check = 0.0
    while time.monotonic() < deadline:
        if a_log_path.exists():
            for line in a_log_path.read_text(encoding="utf-8", errors="replace").splitlines():
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if rec.get("event") == "listen.ready":
                    cmd_id = rec.get("request_id")
                    if isinstance(cmd_id, str) and cmd_id not in seen_commands:
                        seen_commands.add(cmd_id)
                        allowed = (rec.get("data") or {}).get("allowed_intents") or []
                        return cmd_id, list(allowed)
        now = time.monotonic()
        if now - last_state_check >= 0.2:
            last_state_check = now
            state = _http_json(f"{base_url}/api/v1/state/public")["data"]["state"]
            if state and state.get("phase") == "finished":
                return None, []
        time.sleep(0.05)
    raise TimeoutError(f"等待 A 发出 listen.ready 超时（{timeout}s）")


def _send_line(proc_a: subprocess.Popen, text: str) -> None:
    assert proc_a.stdin is not None
    proc_a.stdin.write(text + "\n")
    proc_a.stdin.flush()


def _wait_game_finished(base_url: str, timeout: float = 15.0) -> dict:
    deadline = time.monotonic() + timeout
    last = {}
    while time.monotonic() < deadline:
        last = _http_json(f"{base_url}/api/v1/state/public")["data"]["state"]
        if last.get("phase") == "finished":
            return last
        time.sleep(0.1)
    raise TimeoutError(f"等待对局结束超时，最后状态：{last}")


def _run_robot_hides(
    base_url: str,
    token_c: str,
    proc_a: subprocess.Popen,
    a_log_path: Path,
    seen_commands: Set[str],
) -> dict:
    """玩家猜机器人牌（B 登记 7）：由 listen.ready 精确驱动提问与确认。"""
    _create_game(base_url, token_c, "robot_hides")
    deadline = time.monotonic() + 30.0
    while time.monotonic() < deadline:
        cmd_id, allowed = _wait_listen_ready(base_url, a_log_path, seen_commands, timeout=15.0)
        state = _http_json(f"{base_url}/api/v1/state/public")["data"]["state"]
        if cmd_id is None or state["phase"] == "finished":
            return state
        phase = state["phase"]
        if phase == "waiting_question":
            text = "大于五吗" if len(state["history"]) == 0 else "我确定是七"
            _send_line(proc_a, text)
        elif phase in ("waiting_question_confirm", "waiting_final_confirm") or "confirm" in allowed:
            _send_line(proc_a, "确认")
        else:
            raise AssertionError(f"robot_hides 遇到意外监听状态：phase={phase}, allowed={allowed}")
    return _wait_game_finished(base_url)


def _run_player_hides(
    base_url: str,
    token_c: str,
    proc_a: subprocess.Popen,
    a_log_path: Path,
    seen_commands: Set[str],
    *,
    player_secret: int = 7,
) -> dict:
    """机器人猜玩家牌（仅模拟玩家自己知道 7）：盲猜期绝不向 B 派发采集。"""
    _create_game(base_url, token_c, "player_hides")
    deadline = time.monotonic() + 45.0
    while time.monotonic() < deadline:
        cmd_id, allowed = _wait_listen_ready(base_url, a_log_path, seen_commands, timeout=15.0)
        state = _http_json(f"{base_url}/api/v1/state/public")["data"]["state"]
        if cmd_id is None or state["phase"] == "finished":
            return state
        phase = state["phase"]
        if phase == "waiting_answer":
            ans = "是的" if _eval_question(player_secret, state["locked_question"]) else "不是"
            _send_line(proc_a, ans)
        elif phase in ("waiting_answer_confirm", "waiting_final_confirm", "reveal_confirm") or "confirm" in allowed:
            _send_line(proc_a, "确认")
        else:
            raise AssertionError(f"player_hides 遇到意外监听状态：phase={phase}, allowed={allowed}")
    return _wait_game_finished(base_url)


def _tail_text(path: Path, lines: int = 25) -> str:
    if not path.exists():
        return "<日志文件不存在>"
    content = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return "\n".join(content[-lines:]) if content else "<空>"


def _start_c_isolated_cmd(port: int, journal_dir: Path) -> List[str]:
    """在独立持久化目录下启动与 run_referee_server.py 等价的 ManagedCoordinator 服务。"""
    code = (
        "import os, sys; "
        f"sys.path.insert(0, {str(REFEREE_SRC)!r}); "
        "from pathlib import Path; from threading import Event, Thread; "
        "from network_v1.managed import ManagedCoordinator; "
        "from network_v1.transport import ProtocolError, create_server; "
        "tokens = {r: os.environ['ROBAN_TOKEN_' + r] for r in 'ABCD'}; "
        f"coord = ManagedCoordinator(tokens, Path({str(journal_dir)!r})); "
        f"srv = create_server(coord, {port}, '127.0.0.1'); "
        "stop = Event(); "
        "Thread(target=lambda: [coord.tick() for _ in iter(lambda: stop.wait(0.25), True)], daemon=True).start(); "
        "print('Mock coordinator ready on', srv.server_port, flush=True); "
        "srv.serve_forever()"
    )
    return [sys.executable, "-c", code]


def main() -> int:
    run_id = f"run-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    out_dir = ACCEPTANCE_BASE / run_id
    c_private_dir = out_dir / "c_private"
    out_dir.mkdir(parents=True, exist_ok=True)
    c_private_dir.mkdir(parents=True, exist_ok=True)

    port = 18780
    base_url = f"http://127.0.0.1:{port}"
    tokens = {
        "A": f"mock-a-{uuid.uuid4().hex[:12]}",
        "B": f"mock-b-{uuid.uuid4().hex[:12]}",
        "C": f"mock-c-{uuid.uuid4().hex[:12]}",
        "D": f"mock-d-{uuid.uuid4().hex[:12]}",
    }
    env = os.environ.copy()
    for role, tok in tokens.items():
        env[f"ROBAN_TOKEN_{role}"] = tok
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"

    a_log_jsonl = out_dir / "speech_agent_mock.jsonl"
    env_a = env.copy()
    env_a["ROBAN_LOG_PATH"] = str(a_log_jsonl)

    cmds: Dict[str, List[str]] = {
        "C_referee": _start_c_isolated_cmd(port, c_private_dir),
        "D_strategy": [sys.executable, str(REFEREE_TOOLS / "run_d_strategy_client.py"), "--server", base_url],
        "B_mock": [sys.executable, str(SPEECH_SCRIPTS / "mock_b_client.py"), "--server", base_url, "--value", "7"],
        "A_speech_mock": [sys.executable, str(SPEECH_SCRIPTS / "speech_agent.py"), "--mock", "--base-url", base_url],
    }
    log_paths: Dict[str, Path] = {
        "C_referee": out_dir / "c_referee.log",
        "D_strategy": out_dir / "d_strategy.log",
        "B_mock": out_dir / "b_mock.log",
        "A_speech_mock": out_dir / "a_speech.log",
    }

    procs: List[Tuple[str, subprocess.Popen, object]] = []
    seen_commands: Set[str] = set()
    try:
        for name in ("C_referee", "D_strategy", "B_mock", "A_speech_mock"):
            fh = open(log_paths[name], "w", encoding="utf-8")
            proc_env = env_a if name == "A_speech_mock" else env
            stdin_opt = subprocess.PIPE if name == "A_speech_mock" else subprocess.DEVNULL
            p = subprocess.Popen(
                cmds[name],
                env=proc_env,
                stdin=stdin_opt,
                stdout=fh,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
            )
            procs.append((name, p, fh))

        health = _wait_health(base_url)

        # 1) 玩家猜牌（robot_hides）
        s_robot = _run_robot_hides(base_url, tokens["C"], procs[-1][1], a_log_jsonl, seen_commands)
        assert s_robot["phase"] == "finished"
        assert s_robot["result"]["outcome"] == "guesser_win"
        assert s_robot["result"]["reason_code"] == "CORRECT_GUESS"
        assert s_robot["result"]["revealed_number"] == 7
        assert len(s_robot["history"]) == 1 and s_robot["remaining_questions"] == 6
        assert s_robot["history"][0]["comparison"] == "gt" and s_robot["history"][0]["number"] == 5
        assert s_robot["final_submission"] == 7

        b_lines_after_robot = log_paths["B_mock"].read_text(encoding="utf-8").splitlines()
        robot_captures = [ln for ln in b_lines_after_robot if "vision.capture" in ln]
        assert len(robot_captures) == 1 and "purpose=registration" in robot_captures[0]

        # 2) 机器人猜牌（player_hides）
        s_player = _run_player_hides(base_url, tokens["C"], procs[-1][1], a_log_jsonl, seen_commands, player_secret=7)
        assert s_player["phase"] == "finished"
        assert s_player["result"]["outcome"] == "guesser_win"
        assert s_player["result"]["reason_code"] == "CORRECT_GUESS"
        assert s_player["result"]["revealed_number"] == 7
        assert 1 <= len(s_player["history"]) <= 7
        assert len(s_player["history"]) == 7 - s_player["remaining_questions"]
        assert s_player["final_submission"] == 7

        b_lines_all = log_paths["B_mock"].read_text(encoding="utf-8").splitlines()
        player_captures = [ln for ln in b_lines_all[len(b_lines_after_robot) :] if "vision.capture" in ln]
        assert len(player_captures) == 1 and "purpose=reveal" in player_captures[0], (
            f"player_hides 盲猜阶段不应出现额外视觉采集：{player_captures}"
        )

        summary = {
            "run_id": run_id,
            "scope": "offline_mock_acceptance (DurableCoordinator + A_mock + B_mock + D_strategy_only)",
            "isolated_dir": str(out_dir),
            "random_config": {
                "b_mock_card_value": 7,
                "player_mock_secret": 7,
                "note": "DurableCoordinator 使用 secrets 决定 robot_hides 秘密与是否说谎（lie_count 可能为 0 或 1）；猜中结果与计次由规则确定。",
            },
            "launch_params": {
                "port": port,
                "A": "speech_agent.py --mock --base-url ...",
                "B": "mock_b_client.py --value 7",
                "C": "DurableCoordinator (isolated c_private)",
                "D": "run_d_strategy_client.py (strategy.decide only)",
            },
            "health": health["data"]["modules"],
            "robot_hides": {
                "game_id": s_robot["game_id"],
                "phase": s_robot["phase"],
                "remaining_questions": s_robot["remaining_questions"],
                "history": s_robot["history"],
                "final_submission": s_robot["final_submission"],
                "result": s_robot["result"],
            },
            "player_hides": {
                "game_id": s_player["game_id"],
                "phase": s_player["phase"],
                "remaining_questions": s_player["remaining_questions"],
                "history": s_player["history"],
                "final_submission": s_player["final_submission"],
                "result": s_player["result"],
                "b_captures_during_game": player_captures,
            },
            "logs": {k: str(v) for k, v in log_paths.items()},
            "a_event_log": str(a_log_jsonl),
        }
        (out_dir / "acceptance_summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
    except Exception:
        print("\n=== 验收失败，输出各进程状态与日志末尾 ===", file=sys.stderr)
        for name, p, fh in procs:
            fh.flush()
            rc = p.poll()
            print(f"\n--- {name} (returncode={rc}) ---", file=sys.stderr)
            print(_tail_text(log_paths[name]), file=sys.stderr)
        raise
    finally:
        for _, p, fh in reversed(procs):
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    p.kill()
            fh.close()


if __name__ == "__main__":
    raise SystemExit(main())
