"""命令循环：拉任务 → 接单 → 开工 → 回传结果（TEAM_INTERFACE §5.2）。

顺序是规范定的，不能省：

    queued → accepted → （查状态）→ started → running → succeeded/failed/cancelled

1. 拉到命令先查本地处理记录；相同 `command_id` 不重复执行。
2. POST `task.accepted`；C 拒绝时**不得开始执行**。
3. 执行前再 GET 命令状态；已取消或已过期就回传 cancelled，不动硬件。
4. POST `task.started` 之后再执行。
5. POST `task.result`，payload 固定三字段 `status/result/error`。

同一执行通道一次只跑一项任务；心跳由独立线程维持，避免长收音把模块判离线。
"""

from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from .eventlog import EventLog
from .http_client import HttpRefereeClient, RefereeHttpError
from .team_protocol import (
    A_CAPABILITIES,
    ERR_CANCELLED,
    ERR_INTERNAL,
    EVENT_TASK_ACCEPTED,
    EVENT_TASK_RESULT,
    EVENT_TASK_STARTED,
    SOURCE_A,
    STATUS_CANCELLED,
    STATUS_FAILED,
    STATUS_SUCCESS,
    build_event,
    build_heartbeat,
    new_id,
)

DEFAULT_HEARTBEAT_INTERVAL = 2.0
DEFAULT_CANCEL_POLL = 0.4
_TERMINAL = frozenset({"cancel_requested", "cancelled", "expired"})


@dataclass(frozen=True)
class HandlerOutcome:
    """一条命令的执行结果。"""

    status: str
    result: Optional[Dict[str, Any]] = None
    error: Optional[Dict[str, Any]] = None

    @classmethod
    def success(cls, result: Mapping[str, Any]) -> "HandlerOutcome":
        return cls(STATUS_SUCCESS, dict(result), None)

    @classmethod
    def failure(cls, code: str, message: str) -> "HandlerOutcome":
        # schema 限制 error.message ≤160，超长整条会被 C 拒收
        return cls(STATUS_FAILED, None, {"code": code, "message": str(message)[:160]})

    @classmethod
    def cancelled(cls, message: str = "任务已取消") -> "HandlerOutcome":
        return cls(STATUS_CANCELLED, None, {"code": ERR_CANCELLED, "message": message})

    def to_payload(self) -> Dict[str, Any]:
        return {"status": self.status, "result": self.result, "error": self.error}


class CommandContext:
    """handler 拿到的上下文：命令本身 + 取消检查 + 截止时间。"""

    def __init__(
        self,
        command: Mapping[str, Any],
        client: HttpRefereeClient,
        *,
        clock: Callable[[], float] = time.monotonic,
        cancel_poll_interval: float = DEFAULT_CANCEL_POLL,
    ) -> None:
        self.command = dict(command)
        self._client = client
        self._clock = clock
        self._interval = cancel_poll_interval
        self._last_poll = 0.0
        self._cancelled = False
        self.started_at = clock()
        self.deadline = self.started_at + command["timeout_ms"] / 1000.0

    # -- 便捷属性 ----------------------------------------------------------

    @property
    def payload(self) -> Mapping[str, Any]:
        return self.command["payload"]

    @property
    def command_id(self) -> str:
        return self.command["command_id"]

    @property
    def command_type(self) -> str:
        return self.command["command_type"]

    @property
    def game_id(self) -> str:
        return self.command["game_id"]

    @property
    def input_epoch(self) -> int:
        return self.command["input_epoch"]

    @property
    def timeout_ms(self) -> int:
        return self.command["timeout_ms"]

    def remaining(self) -> float:
        return max(0.0, self.deadline - self._clock())

    def expired(self) -> bool:
        return self._clock() >= self.deadline

    # -- 取消 --------------------------------------------------------------

    def cancel_state(self, *, force: bool = False) -> str:
        """返回 `"running"` / `"cancel_requested"` / `"expired"`。

        按规范每 250～500ms 查一次；`force=True` 立即查。
        """
        if self._clock() >= self.deadline:
            return "expired"
        now = self._clock()
        if not force and (now - self._last_poll) < self._interval:
            return "cancel_requested" if self._cancelled else "running"
        self._last_poll = now
        try:
            state = self._client.command_status(self.command_id)
        except RefereeHttpError:
            # 查不到不等于取消；按超时/本地状态继续
            return "cancel_requested" if self._cancelled else "running"
        if state.get("cancel_requested") or str(state.get("status")) in _TERMINAL:
            self._cancelled = True
            return "cancel_requested"
        return "running"

    def should_stop(self, *, force: bool = False) -> bool:
        return self.cancel_state(force=force) != "running"

    @property
    def cancelled(self) -> bool:
        return self._cancelled


Handler = Callable[[CommandContext], HandlerOutcome]


class CommandAgent:
    """A 的命令循环。"""

    def __init__(
        self,
        client: HttpRefereeClient,
        handlers: Mapping[str, Handler],
        *,
        source: str = SOURCE_A,
        module: Optional[str] = None,
        capabilities: Any = A_CAPABILITIES,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        log: Optional[EventLog] = None,
        runtime_mode: str = "mock",
        heartbeat_interval: float = DEFAULT_HEARTBEAT_INTERVAL,
        cancel_poll_interval: float = DEFAULT_CANCEL_POLL,
        rejected_log_path: Optional[str] = None,
        device_degraded_check: Optional[Callable[[], bool]] = None,
    ) -> None:
        self._client = client
        self._handlers = dict(handlers)
        self._source = source
        self._module = module or source
        self._capabilities = tuple(capabilities)
        self._clock = clock
        self._sleep = sleep
        self._log = log
        self._runtime_mode = runtime_mode
        self._heartbeat_interval = heartbeat_interval
        self._cancel_poll = cancel_poll_interval
        self._rejected_log_path = rejected_log_path
        self._device_degraded_check = device_degraded_check

        self._done: set = set()
        self._pending_result: Optional[Tuple[Dict[str, Any], Dict[str, Any], HandlerOutcome]] = None
        self._pending_stage: Optional[Tuple[Dict[str, Any], str, Dict[str, Any]]] = None
        self._blocked_result: Optional[Tuple[Dict[str, Any], Dict[str, Any], HandlerOutcome, str]] = None
        self._rejected_results: List[Dict[str, Any]] = []
        self._active: Optional[str] = None
        self._last_heartbeat = 0.0
        self._heartbeat_error: Optional[str] = None
        self._pull_error: Optional[str] = None
        self._server_instance_id: Optional[str] = None
        self._stop = threading.Event()
        self._heartbeat_thread: Optional[threading.Thread] = None

    # -- 心跳 --------------------------------------------------------------

    def post_heartbeat(self, module_status: Optional[str] = None) -> Dict[str, Any]:
        # 只读一次快照，避免两次读取之间主线程改了 active，发出自相矛盾的心跳
        active_id = self._active
        degraded = self._blocked_result is not None or (
            self._device_degraded_check is not None and self._device_degraded_check()
        )
        status = module_status or ("busy" if active_id else ("degraded" if degraded else "ready"))
        event = build_heartbeat(
            instance_id=self._client.instance_id,
            source=self._source,
            module_status=status,
            active_command_ids=[active_id] if active_id else [],
            capabilities=self._capabilities,
            runtime_mode=self._runtime_mode,
        )
        response = self._client.post_event(event)
        self._record_server_instance(response.get("server_instance_id"))
        self._last_heartbeat = self._clock()
        self._emit("heartbeat", result="ok", data={"status": status})
        return response

    def start_heartbeat(self) -> None:
        """长收音会阻塞主循环，心跳必须独立线程（6 秒无心跳即判离线）。"""
        if self._heartbeat_thread is not None:
            return
        self._stop.clear()

        def _loop() -> None:
            while not self._stop.is_set():
                try:
                    self.post_heartbeat()
                    self._report_heartbeat_problem(None)
                except RefereeHttpError as exc:
                    self._emit("heartbeat", result="failed", data={"code": exc.code})
                    self._report_heartbeat_problem(exc)
                self._stop.wait(self._heartbeat_interval)

        self._heartbeat_thread = threading.Thread(target=_loop, name="heartbeat", daemon=True)
        self._heartbeat_thread.start()

    def stop_heartbeat(self) -> None:
        self._stop.set()
        self._heartbeat_thread = None

    def _report_heartbeat_problem(self, exc: Optional[RefereeHttpError]) -> None:
        """心跳失败时在终端留一句话。

        只看 JSONL 日志的话，进程看起来「正常在跑」，其实一个命令都拉不到。
        同一个错误只报一次，恢复时再说一句。
        """
        code = exc.code if exc is not None else None
        if code == self._heartbeat_error:
            return
        self._heartbeat_error = code
        if exc is None:
            print("[A] 心跳已恢复，模块重新在线", flush=True)
            return
        hint = ""
        if exc.code == "MODULE_CONFLICT":
            hint = (
                "（同角色已有实例注册着，通常是上次进程残留；"
                "需要 C 确认空闲后执行 control.module_reset 或重启服务）"
            )
        elif exc.code == "INSTANCE_RETIRED":
            hint = "（当前实例已被 C 复位退役，请停止本进程并用新实例重连）"
        elif exc.status == 401:
            hint = "（令牌不是服务当前使用的那个）"
        print(f"[A] 心跳失败 {exc.code}{hint}，继续重试", flush=True)

    def _report_pull_problem(self, exc: Optional[RefereeHttpError]) -> None:
        """拉取命令连续失败时在终端提示一次，恢复后再提示一次。"""
        code = exc.code if exc is not None else None
        if code == self._pull_error:
            return
        self._pull_error = code
        if exc is None:
            print("[A] 命令拉取已恢复", flush=True)
            return
        print(f"[A] 拉取命令失败 {exc.code}（HTTP {exc.status}），继续重试", flush=True)

    def stop(self) -> None:
        self._stop.set()

    # -- 主循环 ------------------------------------------------------------

    def flush_pending(self) -> bool:
        """先补发结果、核对服务端阻塞状态，再检查设备降级以决定是否允许新任务。"""
        if self._blocked_result is not None:
            if not self._check_blocked_result():
                return False
        if self._pending_result is not None:
            if not self._flush_pending_result():
                return False
        if self._device_degraded_check is not None and self._device_degraded_check():
            return False
        if self._pending_stage is not None:
            return self._flush_pending_stage()
        return True

    def run_once(self, *, wait_ms: int = 1000) -> Optional[str]:
        """先补发未确认事件，再拉一条命令处理。返回命令编号；无任务或仍在补发返回 None。"""
        if not self.flush_pending():
            return None
        command = self._client.pull_command(module=self._module, lane="main", wait_ms=wait_ms)
        if command is None:
            return None
        return command["command_id"] if self.handle(command) else None

    def run_forever(self, *, poll_ms: int = 250) -> None:
        self.start_heartbeat()
        try:
            while not self._stop.is_set():
                try:
                    self.run_once(wait_ms=1000)
                    self._report_pull_problem(None)
                except RefereeHttpError as exc:
                    self._emit(
                        "pull.failed",
                        result="failed",
                        data={"status": exc.status, "code": exc.code},
                    )
                    self._report_pull_problem(exc)
                if not self._stop.is_set():
                    self._sleep(max(0.05, poll_ms / 1000.0))
        finally:
            self.stop_heartbeat()

    # -- 单条命令 ----------------------------------------------------------

    def handle(self, command: Mapping[str, Any], *, _resume_after: Optional[str] = None) -> bool:
        """执行一条已校验的命令。返回是否真正跑过（重复/拒绝/待重试返回 False）。"""
        command_id = command["command_id"]

        if _resume_after is None:
            if command_id in self._done:
                self._emit("command.duplicate", request_id=command_id, result="skipped")
                return False
            if self._pending_result is not None and self._pending_result[0]["command_id"] == command_id:
                self._flush_pending_result()
                return False
            if self._active is not None:
                self._emit("command.busy", request_id=command_id, result="skipped")
                return False

            # ① accepted —— 暂态网络失败不标记 _done，保留原事件待主动重试
            accept_event = self._build_event(command, EVENT_TASK_ACCEPTED, {})
            ok, exc = self._send_event(accept_event)
            if not ok:
                if exc is not None and _is_transient_error(exc):
                    self._pending_stage = (dict(command), "accepted", accept_event)
                    self._emit("command.accepted_pending", request_id=command_id, result="failed")
                else:
                    self._emit("command.accepted", request_id=command_id, result="rejected")
                    self._done.add(command_id)
                return False

        handler = self._handlers.get(command["command_type"])

        if _resume_after in (None, "accepted"):
            # ② 执行前再查一次状态：已取消/过期就不动硬件
            try:
                state = self._client.command_status(command_id)
            except RefereeHttpError:
                state = {}
            if state.get("cancel_requested") or str(state.get("status")) in _TERMINAL:
                self._finish_with_outcome(command, HandlerOutcome.cancelled(), executed=False)
                self._emit("command.cancelled", request_id=command_id, result="cancelled")
                return False

            if handler is None:
                self._finish_with_outcome(
                    command,
                    HandlerOutcome.failure(ERR_INTERNAL, f"未注册的命令类型 {command['command_type']}"),
                    executed=False,
                )
                return False

            # ③ started 之后才能执行；暂态网络失败不标记 _done
            start_event = self._build_event(command, EVENT_TASK_STARTED, {})
            ok, exc = self._send_event(start_event)
            if not ok:
                if exc is not None and _is_transient_error(exc):
                    self._pending_stage = (dict(command), "started", start_event)
                    self._emit("command.started_pending", request_id=command_id, result="failed")
                else:
                    self._done.add(command_id)
                return False

        if handler is None:
            self._finish_with_outcome(
                command,
                HandlerOutcome.failure(ERR_INTERNAL, f"未注册的命令类型 {command['command_type']}"),
                executed=False,
            )
            return False

        self._active = command_id
        context = CommandContext(
            command, self._client, clock=self._clock, cancel_poll_interval=self._cancel_poll
        )
        try:
            outcome = handler(context)
        except Exception as exc:  # handler 不能让整个循环挂掉
            outcome = HandlerOutcome.failure(ERR_INTERNAL, f"{type(exc).__name__}: {exc}")
        finally:
            self._active = None

        # ④ 结果：保存完整事件（含原 request_id），发送失败由主循环主动补发
        self._finish_with_outcome(command, outcome, executed=True)
        return True

    # -- 内部 --------------------------------------------------------------

    def _build_event(self, command: Mapping[str, Any], event_type: str, payload: Mapping[str, Any]) -> Dict[str, Any]:
        return build_event(
            request_id=new_id(),
            game_id=command["game_id"],
            input_epoch=command["input_epoch"],
            source=self._source,
            command_id=command["command_id"],
            event_type=event_type,
            payload=payload,
        )

    def _record_server_instance(self, server_id: Any) -> None:
        if not server_id:
            return
        sid = str(server_id)
        if self._server_instance_id is not None and sid != self._server_instance_id:
            self._emit(
                "server.instance_changed",
                result="changed",
                data={"old": self._server_instance_id, "new": sid},
            )
        self._server_instance_id = sid

    def _send_event(self, event: Mapping[str, Any]) -> Tuple[bool, Optional[RefereeHttpError]]:
        try:
            response = self._client.post_event(event)
        except RefereeHttpError as exc:
            self._emit(
                "event.failed",
                request_id=event.get("command_id"),
                result="failed",
                data={"event": event.get("event_type"), "code": exc.code, "status": exc.status},
            )
            return False, exc
        self._record_server_instance(response.get("server_instance_id"))
        return bool(response.get("ok")), None

    def _finish_with_outcome(self, command: Mapping[str, Any], outcome: HandlerOutcome, *, executed: bool) -> bool:
        command_id = command["command_id"]
        event = self._build_event(command, EVENT_TASK_RESULT, outcome.to_payload())
        ok, exc = self._send_event(event)
        if ok:
            self._done.add(command_id)
            if executed:
                self._emit(
                    "command.result",
                    request_id=command_id,
                    result=outcome.status,
                    data={"type": command["command_type"]},
                )
            return True
        if exc is not None and _is_transient_error(exc):
            self._pending_result = (dict(command), event, outcome)
            self._emit(
                "command.result_pending",
                request_id=command_id,
                result="failed",
                data={"type": command["command_type"]},
            )
            return False
        self._handle_rejected_result(command, event, outcome, exc)
        return False

    def _record_rejected_result(
        self,
        command: Mapping[str, Any],
        event: Mapping[str, Any],
        outcome: HandlerOutcome,
        exc: Optional[RefereeHttpError],
        *,
        server_state: Mapping[str, Any],
    ) -> None:
        cmd_payload = command.get("payload") or {}
        record = {
            "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "command_id": command.get("command_id"),
            "request_id": event.get("request_id"),
            "game_id": command.get("game_id"),
            "input_epoch": command.get("input_epoch"),
            "pending_id": cmd_payload.get("pending_id"),
            "pending_version": cmd_payload.get("pending_version"),
            "question_id": cmd_payload.get("question_id"),
            "result_status": outcome.status,
            "code": exc.code if exc else None,
            "status": exc.status if exc else None,
            "message": exc.message if exc else "",
            "server_status": server_state.get("status"),
            "executor_state": server_state.get("executor_state"),
            "command": dict(command),
            "event": dict(event),
        }
        self._rejected_results.append(record)
        if self._rejected_log_path:
            os.makedirs(os.path.dirname(os.path.abspath(self._rejected_log_path)), exist_ok=True)
            with open(self._rejected_log_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
                fh.flush()

    def _handle_rejected_result(
        self,
        command: Mapping[str, Any],
        event: Mapping[str, Any],
        outcome: HandlerOutcome,
        exc: Optional[RefereeHttpError],
    ) -> None:
        command_id = command["command_id"]
        code = exc.code if exc else "UNKNOWN"
        try:
            state = self._client.command_status(command_id)
        except RefereeHttpError as state_exc:
            if state_exc.status == 404:
                state = {"status": "not_found", "executor_state": "idle"}
            else:
                state = {"status": "unknown", "executor_state": "unknown"}
        self._record_rejected_result(command, event, outcome, exc, server_state=state)
        server_status = str(state.get("status") or "")
        executor_state = str(state.get("executor_state") or "")
        if not _is_server_task_released(state):
            self._blocked_result = (dict(command), dict(event), outcome, code)
            self._emit(
                "command.result_blocked",
                request_id=command_id,
                result="blocked",
                data={"code": code, "server_status": server_status, "executor_state": executor_state},
            )
            print(
                f"[A] 终态回执被拒（{code}），服务端任务 {command_id} 仍为 "
                f"status={server_status or 'unknown'} / executor_state={executor_state or 'unknown'}，保留待诊断状态",
                flush=True,
            )
            return
        self._done.add(command_id)
        self._emit(
            "command.result_rejected",
            request_id=command_id,
            result="failed",
            data={"type": command["command_type"], "code": code, "server_status": server_status},
        )

    def _check_blocked_result(self) -> bool:
        assert self._blocked_result is not None
        command, _event, _outcome, code = self._blocked_result
        command_id = command["command_id"]
        try:
            state = self._client.command_status(command_id)
        except RefereeHttpError as state_exc:
            if state_exc.status == 404:
                state = {"status": "not_found", "executor_state": "idle"}
            else:
                return False
        if not _is_server_task_released(state):
            return False
        server_status = str(state.get("status") or "")
        self._blocked_result = None
        self._done.add(command_id)
        self._emit(
            "command.result_unblocked",
            request_id=command_id,
            result="released",
            data={"code": code, "server_status": server_status},
        )
        return True

    def _flush_pending_result(self) -> bool:
        assert self._pending_result is not None
        command, event, outcome = self._pending_result
        command_id = command["command_id"]
        ok, exc = self._send_event(event)
        if ok:
            self._pending_result = None
            self._done.add(command_id)
            self._emit(
                "command.result",
                request_id=command_id,
                result=outcome.status,
                data={"type": command["command_type"], "retried": True},
            )
            return True
        if exc is not None and _is_transient_error(exc):
            return False
        # 非暂态拒绝（如 400/404/409）：保存完整原始事件并核对服务端状态，确认是否仍阻塞
        self._pending_result = None
        self._handle_rejected_result(command, event, outcome, exc)
        return self._blocked_result is None

    def _flush_pending_stage(self) -> bool:
        assert self._pending_stage is not None
        command, stage, event = self._pending_stage
        command_id = command["command_id"]
        ok, exc = self._send_event(event)
        if ok:
            self._pending_stage = None
            self.handle(command, _resume_after=stage)
            return True
        if exc is not None and _is_transient_error(exc):
            return False
        # 身份冲突、实例已退役或鉴权失败：当前实例未获准执行，绝不能因为服务端状态为 running/accepted 就动设备
        if exc is not None and (
            exc.code in ("MODULE_CONFLICT", "INSTANCE_RETIRED") or exc.status in (401, 403)
        ):
            self._pending_stage = None
            self._done.add(command_id)
            self._emit(
                "command.stage_rejected",
                request_id=command_id,
                result="rejected",
                data={"stage": stage, "code": exc.code, "status": exc.status},
            )
            print(
                f"[A] 阶段 {stage} 被拒绝（{exc.code} / HTTP {exc.status}），停止执行命令 {command_id}",
                flush=True,
            )
            return True
        # 其他 4xx（如 COMMAND_NOT_RUNNABLE）：核对服务端状态决定恢复或放弃
        try:
            state = self._client.command_status(command_id)
        except RefereeHttpError as state_exc:
            if _is_transient_error(state_exc):
                return False
            self._pending_stage = None
            self._done.add(command_id)
            return True
        server_status = str(state.get("status") or "")
        if (stage == "accepted" and server_status == "accepted") or (
            stage == "started" and server_status == "running"
        ):
            self._pending_stage = None
            self.handle(command, _resume_after=stage)
            return True
        self._pending_stage = None
        self._done.add(command_id)
        self._emit(
            "command.stage_dropped",
            request_id=command_id,
            result="dropped",
            data={"stage": stage, "server_status": server_status},
        )
        return True

    def _emit(self, event: str, *, request_id: Optional[str] = None, result: str = "ok",
              data: Optional[Dict[str, Any]] = None) -> None:
        if self._log is not None:
            self._log.emit(event, request_id=request_id, result=result, data=data)


_RELEASED_TASK_STATUSES = frozenset({"succeeded", "failed", "cancelled", "expired"})


def _is_server_task_released(state: Mapping[str, Any]) -> bool:
    """仅当服务端明确返回终态且 executor_state=='idle'（或 404 not_found）时才放行；缺字段一律继续核对。"""
    if not isinstance(state, Mapping) or not state:
        return False
    server_status = str(state.get("status") or "")
    if server_status == "not_found":
        return True
    executor_state = str(state.get("executor_state") or "")
    return server_status in _RELEASED_TASK_STATUSES and executor_state == "idle"


def _is_transient_error(exc: RefereeHttpError) -> bool:
    return exc.status == 0 or exc.status == 429 or exc.status >= 500


__all__ = [
    "CommandAgent",
    "CommandContext",
    "HandlerOutcome",
]
