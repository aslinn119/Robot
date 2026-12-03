"""A 的两条命令与命令循环的测试（对真 HTTP 假服务）。"""

from __future__ import annotations

import time

import pytest

from robot_speech.command_agent import CommandAgent, CommandContext
from robot_speech.http_client import HttpRefereeClient
from robot_speech.simulated_devices import ScriptedInput, SimulatedSpeaker
from robot_speech.speech_commands import (
    SpeechListenHandler,
    SpeechSayHandler,
    build_listen_result,
    next_utterance,
)
from robot_speech.speech_parser import parse
from robot_speech.team_protocol import (
    COMMAND_SPEECH_LISTEN,
    COMMAND_SPEECH_SAY,
    LISTEN_RESULT_FIELDS,
    PROTOCOL_VERSION,
    new_id,
)
from support.fake_c_server import FakeCReferee

TOKEN = "test-token"


class _StubClient:
    instance_id = "0" * 32

    def command_status(self, command_id):  # noqa: ARG002
        return {"status": "running", "cancel_requested": False}

    def post_event(self, event):  # noqa: ARG002
        return {"ok": True}


def make_ctx(payload, *, command_type=COMMAND_SPEECH_LISTEN, timeout_ms=15000, client=None):
    command = {
        "protocol_version": PROTOCOL_VERSION,
        "command_id": new_id(),
        "game_id": new_id(),
        "input_epoch": 0,
        "target": "A",
        "command_type": command_type,
        "timeout_ms": timeout_ms,
        "payload": payload,
    }
    return CommandContext(command, client or _StubClient(), clock=time.monotonic)


SAY_PAYLOAD = {"text": "请提出你的问题。", "purpose": "prompt", "answer_id": None, "sync_group_id": None}
LISTEN_PAYLOAD = {
    "allowed_intents": ["question", "final_submit", "pause", "exit", "repeat_last", "help"],
    "pending_id": None,
    "pending_version": None,
    "question_id": None,
    "max_listen_ms": 15000,
}


# ---------------------------------------------------------------------------
# speech.say：必须真的播完才回 success
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "script, expected_status, expected_code",
    [
        (["completed"], "success", None),
        (["unverified"], "failed", "CAPABILITY_UNAVAILABLE"),
        (["failed"], "failed", "TTS_FAILED"),
        (["timeout"], "failed", "TIMEOUT"),
    ],
)
def test_say_reports_real_outcome(script, expected_status, expected_code):
    handler = SpeechSayHandler(SimulatedSpeaker(script))
    outcome = handler(make_ctx(SAY_PAYLOAD, command_type=COMMAND_SPEECH_SAY))

    assert outcome.status == expected_status
    if expected_code is None:
        assert outcome.result == {"spoken": True}
    else:
        assert outcome.error["code"] == expected_code


def test_say_requires_text():
    outcome = SpeechSayHandler(SimulatedSpeaker())(make_ctx({"text": ""}, command_type=COMMAND_SPEECH_SAY))
    assert outcome.status == "failed"
    assert outcome.error["code"] == "BAD_REQUEST"


# ---------------------------------------------------------------------------
# speech.listen：十个字段 + allowed_intents 约束
# ---------------------------------------------------------------------------


def _listen(text, payload=None, scripts=None):
    payload = dict(payload or LISTEN_PAYLOAD)
    handler = SpeechListenHandler(ScriptedInput([text]))
    return handler(make_ctx(payload))


def test_question_maps_comparison_and_number():
    outcome = _listen("大于五吗")
    assert outcome.status == "success"
    result = outcome.result
    assert tuple(result) == LISTEN_RESULT_FIELDS
    assert result["intent"] == "question"
    assert result["comparison"] == "gt"
    assert result["number"] == 5
    assert result["pending_id"] is None
    assert result["parser"] == "rule"


def test_final_submit_maps_number():
    result = _listen("我确定是七").result
    assert result["intent"] == "final_submit"
    assert result["number"] == 7
    assert result["comparison"] is None


def test_answer_returns_question_id():
    payload = dict(LISTEN_PAYLOAD, allowed_intents=["answer"], question_id=new_id())
    result = _listen("是的", payload).result
    assert result["intent"] == "answer"
    assert result["answer"] is True
    assert result["question_id"] == payload["question_id"]

    denied = _listen("不是", payload).result
    assert denied["answer"] is False


def test_confirm_echoes_pending_binding():
    pending_id = new_id()
    payload = dict(
        LISTEN_PAYLOAD,
        allowed_intents=["confirm", "cancel", "pause", "exit", "help"],
        pending_id=pending_id,
        pending_version=3,
    )
    result = _listen("确认", payload).result
    assert result["intent"] == "confirm"
    assert result["pending_id"] == pending_id
    assert result["pending_version"] == 3

    cancelled = _listen("取消", payload).result
    assert cancelled["intent"] == "cancel"
    assert cancelled["pending_id"] == pending_id


def test_confirm_window_maps_yes_no_to_confirm_cancel():
    """确认窗口里玩家说「是/不是」，必须变成 confirm/cancel，而不是 answer。"""
    pending_id = new_id()
    payload = dict(
        LISTEN_PAYLOAD,
        allowed_intents=["confirm", "cancel", "pause", "exit", "help"],
        pending_id=pending_id,
        pending_version=2,
    )

    yes = _listen("是的", payload).result
    assert yes["intent"] == "confirm"
    assert yes["pending_id"] == pending_id
    assert yes["pending_version"] == 2

    no = _listen("不对", payload).result
    assert no["intent"] == "cancel"
    assert no["pending_id"] == pending_id


def test_confirm_window_without_pending_binding_is_rejected():
    payload = dict(
        LISTEN_PAYLOAD,
        allowed_intents=["confirm", "cancel"],
        pending_id=None,
        pending_version=None,
    )
    outcome = _listen("确认", payload)
    assert outcome.status == "failed"
    assert outcome.error["code"] == "BAD_REQUEST"


def test_answer_window_without_question_id_is_rejected():
    payload = dict(LISTEN_PAYLOAD, allowed_intents=["answer"], question_id=None)
    outcome = _listen("是的", payload)
    assert outcome.status == "failed"
    assert outcome.error["code"] == "BAD_REQUEST"


def test_intent_outside_allowed_becomes_unsupported():
    # 当前窗口只允许答案，玩家却说了一个问题
    payload = dict(LISTEN_PAYLOAD, allowed_intents=["answer"], question_id=new_id())
    result = _listen("大于五吗", payload).result
    assert result["intent"] == "unsupported"
    assert result["reason"] == "unsupported"


@pytest.mark.parametrize(
    "text, expected_reason",
    [
        ("大于五而且小于八吗", "ambiguous"),
        ("是不是七", "ambiguous"),
        ("大于十五吗", "ambiguous"),
        ("今天天气不错", "unsupported"),
    ],
)
def test_reject_reasons_are_classified(text, expected_reason):
    result = _listen(text).result
    assert result["intent"] == "unsupported"
    assert result["reason"] == expected_reason


def test_no_speech_is_task_failure_not_intent():
    handler = SpeechListenHandler(ScriptedInput([]))
    outcome = handler(make_ctx(dict(LISTEN_PAYLOAD, max_listen_ms=50)))
    assert outcome.status == "failed"
    assert outcome.error["code"] == "NO_SPEECH"


def test_listen_drains_stale_backlog_before_polling():
    class DrainableInput:
        drain_before_listen = True

        def __init__(self) -> None:
            self.drained = False

        def drain(self) -> int:
            self.drained = True
            return 1

        def poll(self, timeout: float = 0.0):  # noqa: ARG002
            from robot_speech.ports import Utterance

            return Utterance(text="大于五吗") if self.drained else Utterance(text="旧回声")

    outcome = SpeechListenHandler(DrainableInput())(make_ctx(LISTEN_PAYLOAD))
    assert outcome.status == "success"
    assert outcome.result["number"] == 5


def test_listen_cancelled_mid_wait_returns_cancelled():
    class CancellingClient(_StubClient):
        def __init__(self) -> None:
            self.calls = 0

        def command_status(self, command_id):  # noqa: ARG002
            self.calls += 1
            return {"status": "cancel_requested" if self.calls >= 2 else "running", "cancel_requested": self.calls >= 2}

    class SilentPollInput:
        def poll(self, timeout: float = 0.0):  # noqa: ARG002
            time.sleep(0.02)
            return None

    ctx = CommandContext(
        {
            "protocol_version": PROTOCOL_VERSION,
            "command_id": new_id(),
            "game_id": new_id(),
            "input_epoch": 0,
            "target": "A",
            "command_type": COMMAND_SPEECH_LISTEN,
            "timeout_ms": 15000,
            "payload": LISTEN_PAYLOAD,
        },
        CancellingClient(),
        cancel_poll_interval=0.0,
    )
    outcome = SpeechListenHandler(SilentPollInput())(ctx)
    assert outcome.status == "cancelled"
    assert outcome.error["code"] == "CANCELLED"


def test_next_utterance_respects_deadline():
    class NeverInput:
        def stream(self):
            while True:
                time.sleep(0.02)
                yield None  # 永远不会给出语音

    deadline = time.monotonic() + 0.1
    assert next_utterance(NeverInput(), deadline) is None


def test_build_listen_result_is_pure():
    result = build_listen_result(parse("是七吗"), LISTEN_PAYLOAD, "是七吗")
    assert result["comparison"] == "eq" and result["number"] == 7


# ---------------------------------------------------------------------------
# 命令循环（真 HTTP 假 C）
# ---------------------------------------------------------------------------


@pytest.fixture()
def referee():
    server = FakeCReferee(token=TOKEN)
    base_url = server.start()
    server.base_url = base_url  # type: ignore[attr-defined]
    try:
        yield server
    finally:
        server.stop()


def _agent(referee, speaker_script=("completed",), utterances=("大于五吗",)):
    client = HttpRefereeClient(referee.base_url, TOKEN, source="A", sleep=lambda _s: None)
    speaker = SimulatedSpeaker(list(speaker_script))
    agent = CommandAgent(
        client,
        {
            COMMAND_SPEECH_SAY: SpeechSayHandler(speaker),
            COMMAND_SPEECH_LISTEN: SpeechListenHandler(ScriptedInput(list(utterances))),
        },
    )
    return agent, client


def test_agent_runs_command_lifecycle(referee):
    agent, _ = _agent(referee)
    referee.enqueue(COMMAND_SPEECH_SAY, SAY_PAYLOAD)

    command = referee.commands[0]
    assert agent.handle(command) is True

    assert [e["event_type"] for e in referee.events] == ["task.accepted", "task.started", "task.result"]
    result = referee.results()[0]["payload"]
    assert result["status"] == "success"
    assert result["result"] == {"spoken": True}
    assert result["error"] is None


def test_agent_reports_listen_result_over_http(referee):
    agent, _ = _agent(referee)
    referee.enqueue(COMMAND_SPEECH_LISTEN, LISTEN_PAYLOAD)

    agent.handle(referee.commands[0])

    result = referee.results()[0]["payload"]["result"]
    assert result["intent"] == "question"
    assert result["number"] == 5


def test_agent_does_not_repeat_same_command_id(referee):
    agent, _ = _agent(referee)
    referee.enqueue(COMMAND_SPEECH_SAY, SAY_PAYLOAD)
    command = referee.commands[0]

    assert agent.handle(command) is True
    assert agent.handle(command) is False
    assert len(referee.results()) == 1


def test_agent_skips_command_cancelled_before_start(referee):
    agent, _ = _agent(referee)
    referee.enqueue(COMMAND_SPEECH_SAY, SAY_PAYLOAD)
    command = referee.commands[0]
    referee.request_cancel(command["command_id"])

    assert agent.handle(command) is False
    events = [e["event_type"] for e in referee.events]
    assert events == ["task.accepted", "task.result"]
    assert referee.results()[0]["payload"]["status"] == "cancelled"


def test_agent_does_not_run_when_c_refuses_accept(referee):
    agent, _ = _agent(referee)
    referee.enqueue(COMMAND_SPEECH_SAY, SAY_PAYLOAD)
    command = referee.commands[0]
    referee.rejected_accepts.add(command["command_id"])

    assert agent.handle(command) is False
    started = [e for e in referee.events if e["event_type"] == "task.started"]
    assert started == []


def test_agent_reports_failure_for_unknown_command_type(referee):
    agent, _ = _agent(referee)
    referee.enqueue("speech.unknown", {})

    agent.handle(referee.commands[0])
    result = referee.results()[0]["payload"]
    assert result["status"] == "failed"
    assert result["error"]["code"] == "INTERNAL_ERROR"


def test_heartbeat_payload_matches_spec(referee):
    agent, _ = _agent(referee)
    agent.post_heartbeat()
    heartbeat = referee.events_of("module.heartbeat")[0]
    payload = heartbeat["payload"]
    assert set(payload) == {"instance_id", "module_status", "active_command_ids", "capabilities", "runtime_mode"}
    assert payload["capabilities"] == ["speech.say", "speech.listen"]


def test_client_requires_token(referee):
    from robot_speech.http_client import RefereeHttpError

    client = HttpRefereeClient(referee.base_url, "wrong-token", source="A", sleep=lambda _s: None)
    with pytest.raises(RefereeHttpError) as excinfo:
        client.pull_command(wait_ms=0)
    assert excinfo.value.status == 401


@pytest.mark.parametrize("bad_token", ["把令牌填这里", "Bearer 令牌", ""])
def test_client_rejects_unusable_token_early(bad_token):
    """令牌里混中文或为空时，要报一句人话，不要炸在 urllib 的 latin-1 里。"""
    from robot_speech.team_protocol import ProtocolError

    with pytest.raises(ProtocolError) as excinfo:
        HttpRefereeClient("http://127.0.0.1:1", bad_token, source="A")
    assert excinfo.value.reason == "BAD_TOKEN"


def test_client_pull_returns_none_when_empty(referee):
    client = HttpRefereeClient(referee.base_url, TOKEN, source="A", sleep=lambda _s: None)
    assert client.pull_command(wait_ms=0) is None


# ---------------------------------------------------------------------------
# 故障恢复与离线入口（不依赖 ROS）
# ---------------------------------------------------------------------------


def test_run_forever_survives_pull_error_and_recovers(referee):
    """pull_command 网络异常耗尽重试时，run_forever() 不应崩溃退出。"""
    from robot_speech.http_client import RefereeHttpError

    agent, client = _agent(referee)
    referee.enqueue(COMMAND_SPEECH_SAY, SAY_PAYLOAD)
    original_pull = client.pull_command
    calls = {"n": 0}

    def flaky_pull(*, module=None, lane="main", wait_ms=1000):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RefereeHttpError(503, "SERVICE_UNAVAILABLE", "transient")
        cmd = original_pull(module=module, lane=lane, wait_ms=0)
        if cmd is not None:
            agent.stop()
        return cmd

    client.pull_command = flaky_pull  # type: ignore[method-assign]
    agent._sleep = lambda _s: None
    agent.run_forever(poll_ms=50)

    assert calls["n"] >= 2
    assert len(referee.results()) == 1
    assert referee.results()[0]["payload"]["status"] == "success"


def test_result_post_failure_does_not_mark_done_and_retries_without_reexecuting(referee):
    """task.result 回传失败时不得加入 _done；下次 run_once() 主动沿用原 request_id 补发，不重播 TTS。"""
    from robot_speech.http_client import RefereeHttpError

    client = HttpRefereeClient(referee.base_url, TOKEN, source="A", sleep=lambda _s: None)
    speaker = SimulatedSpeaker(["completed"])
    agent = CommandAgent(
        client,
        {COMMAND_SPEECH_SAY: SpeechSayHandler(speaker)},
    )
    referee.enqueue(COMMAND_SPEECH_SAY, SAY_PAYLOAD)
    command = referee.commands[0]

    original_post = client.post_event
    seen_result_request_ids = []
    fail_result_once = {"pending": True}

    def flaky_post(event):
        if event["event_type"] == "task.result":
            seen_result_request_ids.append(event["request_id"])
            if fail_result_once["pending"]:
                fail_result_once["pending"] = False
                raise RefereeHttpError(503, "SERVICE_UNAVAILABLE", "drop result")
        return original_post(event)

    client.post_event = flaky_post  # type: ignore[method-assign]

    assert agent.run_once(wait_ms=0) == command["command_id"]
    assert command["command_id"] not in agent._done
    assert speaker.call_count == 1
    assert referee.results() == []

    # 正常轮询入口主动补发，沿用原 request_id，不依赖 C 重新派发
    assert agent.run_once(wait_ms=0) is None
    assert command["command_id"] in agent._done
    assert speaker.call_count == 1
    assert len(seen_result_request_ids) == 2
    assert seen_result_request_ids[0] == seen_result_request_ids[1]
    assert len(referee.results()) == 1
    assert referee.results()[0]["payload"]["status"] == "success"


def test_queue_input_is_non_blocking_and_supports_drain():
    from robot_speech import QueueInput

    q = QueueInput()
    assert q.poll(timeout=0.01) is None
    q.push("旧语音")
    assert q.drain() == 1
    assert q.poll(timeout=0.01) is None
    q.push("大于五吗")
    utterance = q.poll(timeout=0.05)
    assert utterance is not None and utterance.text == "大于五吗"


def test_speech_agent_mock_mode_builds_without_rospy(tmp_path):
    """ROBAN_RUNTIME_MODE=mock / --mock 不应导入 rospy，可直接初始化设备。"""
    import importlib.util
    from pathlib import Path

    agent_script = Path(__file__).resolve().parents[1] / "scripts" / "speech_agent.py"
    spec = importlib.util.spec_from_file_location("speech_agent_mod", agent_script)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)

    from robot_speech import EventLog

    with open(tmp_path / "log.jsonl", "w", encoding="utf-8") as fh:
        log = EventLog(fh, session="test")
        speaker, inp = mod._build_devices("mock", log, ["大于五吗"])
        assert speaker.speak("你好").status.value == "completed"
        assert inp.poll(0.01).text == "大于五吗"


def test_real_c_referee_mock_game_say_and_listen_roundtrip():
    """用仓库里 C 的真实 HTTP 裁判服务（network_v1）跑通一次 A 的 say -> listen 闭环。"""
    import sys
    import threading
    from pathlib import Path

    net_src = Path(__file__).resolve().parents[2] / "robot_referee" / "network_service" / "src"
    if str(net_src) not in sys.path:
        sys.path.insert(0, str(net_src))

    from network_v1.coordinator import Coordinator
    from network_v1.transport import create_server

    tokens = {"A": "tok-a", "B": "tok-b", "C": "tok-c", "D": "tok-d"}
    coordinator = Coordinator(tokens)
    server = create_server(coordinator, port=0, host="127.0.0.1")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}"

    try:
        client_a = HttpRefereeClient(base_url, tokens["A"], source="A", sleep=lambda _s: None)
        speaker = SimulatedSpeaker(["completed"])
        agent_a = CommandAgent(
            client_a,
            {
                COMMAND_SPEECH_SAY: SpeechSayHandler(speaker),
                COMMAND_SPEECH_LISTEN: SpeechListenHandler(ScriptedInput(["大于五吗", "确认"])),
            },
            runtime_mode="mock",
        )
        agent_a.post_heartbeat("ready")

        # C 开局（robot_hides + mock，需要 Idempotency-Key）
        import json as _json
        import urllib.request as _urllib_request

        req = _urllib_request.Request(
            f"{base_url}/api/v1/games",
            data=_json.dumps({"protocol_version": "1.0", "mode": "robot_hides", "runtime_mode": "mock"}).encode("utf-8"),
            method="POST",
            headers={
                "Content-Type": "application/json; charset=utf-8",
                "Authorization": f"Bearer {tokens['C']}",
                "X-Roban-Instance": new_id(),
                "Idempotency-Key": new_id(),
            },
        )
        with _urllib_request.urlopen(req, timeout=5) as resp:
            assert resp.status in (200, 201)

        # 1) A 拉取并执行开场 speech.say
        cmd1_id = agent_a.run_once(wait_ms=0)
        assert cmd1_id is not None
        assert speaker.last_text == "请提问。最多七次提问，最后提交一个数字。"

        # 2) say 完成后，C 自动下发 speech.listen；A 拉取并回传「大于五吗」
        cmd2_id = agent_a.run_once(wait_ms=0)
        assert cmd2_id is not None

        # C 收到语音问题后，进入确认窗口 waiting_question_confirm
        pub = client_a.public_state()["data"]["state"]
        assert pub["phase"] == "waiting_question_confirm"

        # 3) A 执行确认播报 + 确认收音（「确认」），C 状态推进到 waiting_strategy
        assert agent_a.run_once(wait_ms=0) is not None
        assert agent_a.run_once(wait_ms=0) is not None
        pub = client_a.public_state()["data"]["state"]
        assert pub["phase"] == "waiting_strategy"
        assert pub["locked_question"]["comparison"] == "gt"
        assert pub["locked_question"]["number"] == 5
    finally:
        server.shutdown()
        server.server_close()


def _start_durable_c(journal_dir, tokens):
    import sys
    import threading
    from pathlib import Path

    net_src = Path(__file__).resolve().parents[2] / "robot_referee" / "network_service" / "src"
    if str(net_src) not in sys.path:
        sys.path.insert(0, str(net_src))

    from network_v1.durable import DurableCoordinator
    from network_v1.transport import create_server

    coordinator = DurableCoordinator(tokens, journal_dir)
    server = create_server(coordinator, port=0, host="127.0.0.1")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return coordinator, server, f"http://127.0.0.1:{server.server_port}"


def _c_create_mock_game(base_url, token_c, *, mode="player_hides"):
    import json as _json
    import urllib.request as _urllib_request

    req = _urllib_request.Request(
        f"{base_url}/api/v1/games",
        data=_json.dumps({"protocol_version": "1.0", "mode": mode, "runtime_mode": "mock"}).encode("utf-8"),
        method="POST",
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Authorization": f"Bearer {token_c}",
            "X-Roban-Instance": new_id(),
            "Idempotency-Key": new_id(),
        },
    )
    with _urllib_request.urlopen(req, timeout=5) as resp:
        assert resp.status in (200, 201)


def test_durable_c_result_undelivered_recovers_via_run_once(tmp_path):
    """实际部署入口 DurableCoordinator：结果未送达时由 run_once() 主动补发，播报只执行一次。"""
    from robot_speech.http_client import RefereeHttpError

    tokens = {"A": "tok-a", "B": "tok-b", "C": "tok-c", "D": "tok-d"}
    _, server, base_url = _start_durable_c(tmp_path / "priv", tokens)
    try:
        client_a = HttpRefereeClient(base_url, tokens["A"], source="A", sleep=lambda _s: None)
        speaker = SimulatedSpeaker(["completed"])
        agent_a = CommandAgent(
            client_a,
            {
                COMMAND_SPEECH_SAY: SpeechSayHandler(speaker),
                COMMAND_SPEECH_LISTEN: SpeechListenHandler(ScriptedInput(["大于五吗"])),
            },
            runtime_mode="mock",
        )
        agent_a.post_heartbeat("ready")
        _c_create_mock_game(base_url, tokens["C"])

        original_post = client_a.post_event
        drop_once = {"flag": True}

        def drop_result_once(event):
            if event["event_type"] == "task.result" and drop_once["flag"]:
                drop_once["flag"] = False
                raise RefereeHttpError(503, "SERVICE_UNAVAILABLE", "lost before reaching C")
            return original_post(event)

        client_a.post_event = drop_result_once  # type: ignore[method-assign]

        # 第一次轮询：执行播报一次，result 未送达，C 侧任务仍为 running
        agent_a.run_once(wait_ms=0)
        assert speaker.call_count == 1
        assert agent_a._pending_result is not None
        cmd_id = agent_a._pending_result[0]["command_id"]
        assert client_a.command_status(cmd_id)["status"] == "running"

        # 第二次正常轮询：主动补发 result，C 侧推进为 succeeded，播报仍只执行一次
        agent_a.run_once(wait_ms=0)
        assert speaker.call_count == 1
        assert agent_a._pending_result is None
        assert cmd_id in agent_a._done
        assert client_a.command_status(cmd_id)["status"] == "succeeded"
    finally:
        server.shutdown()
        server.server_close()


def test_durable_c_result_processed_response_lost_replays_idempotently(tmp_path):
    """实际部署入口 DurableCoordinator：C 已处理结果但响应丢失时，沿用原 request_id 重发命中幂等。"""
    from robot_speech.http_client import RefereeHttpError

    tokens = {"A": "tok-a", "B": "tok-b", "C": "tok-c", "D": "tok-d"}
    _, server, base_url = _start_durable_c(tmp_path / "priv", tokens)
    try:
        client_a = HttpRefereeClient(base_url, tokens["A"], source="A", sleep=lambda _s: None)
        speaker = SimulatedSpeaker(["completed"])
        agent_a = CommandAgent(
            client_a,
            {
                COMMAND_SPEECH_SAY: SpeechSayHandler(speaker),
                COMMAND_SPEECH_LISTEN: SpeechListenHandler(ScriptedInput(["大于五吗"])),
            },
            runtime_mode="mock",
        )
        agent_a.post_heartbeat("ready")
        _c_create_mock_game(base_url, tokens["C"])

        original_post = client_a.post_event
        lose_resp_once = {"flag": True}
        result_rids = []

        def lose_response_after_c_processed(event):
            if event["event_type"] == "task.result":
                result_rids.append(event["request_id"])
                resp = original_post(event)
                if lose_resp_once["flag"]:
                    lose_resp_once["flag"] = False
                    raise RefereeHttpError(503, "SERVICE_UNAVAILABLE", "response lost")
                return resp
            return original_post(event)

        client_a.post_event = lose_response_after_c_processed  # type: ignore[method-assign]

        agent_a.run_once(wait_ms=0)
        assert speaker.call_count == 1
        assert agent_a._pending_result is not None
        cmd_id = agent_a._pending_result[0]["command_id"]

        # 下次轮询沿用原 request_id 重发，C 幂等重放并返回 ok，且不重播 TTS
        agent_a.run_once(wait_ms=0)
        assert speaker.call_count == 1
        assert agent_a._pending_result is None
        assert cmd_id in agent_a._done
        assert len(result_rids) == 2 and result_rids[0] == result_rids[1]
        assert client_a.command_status(cmd_id)["status"] == "succeeded"
    finally:
        server.shutdown()
        server.server_close()


def test_durable_c_accepted_failure_and_server_restart_recovery(tmp_path):
    """accepted 暂态失败不误标 done；C 重启换实例后能检测到 server_instance_id 变化并清理旧挂起事件。"""
    import io
    import json as _json
    from robot_speech import EventLog
    from robot_speech.http_client import RefereeHttpError

    tokens = {"A": "tok-a", "B": "tok-b", "C": "tok-c", "D": "tok-d"}
    journal_dir = tmp_path / "priv"
    log_buf = io.StringIO()
    log = EventLog(log_buf, session="restart-test")
    _, server1, base_url1 = _start_durable_c(journal_dir, tokens)
    try:
        client_a = HttpRefereeClient(base_url1, tokens["A"], source="A", sleep=lambda _s: None)
        speaker = SimulatedSpeaker(["completed"])
        agent_a = CommandAgent(
            client_a,
            {
                COMMAND_SPEECH_SAY: SpeechSayHandler(speaker),
                COMMAND_SPEECH_LISTEN: SpeechListenHandler(ScriptedInput(["大于五吗"])),
            },
            log=log,
            runtime_mode="mock",
        )
        agent_a.post_heartbeat("ready")
        old_server_id = agent_a._server_instance_id
        assert old_server_id is not None
        _c_create_mock_game(base_url1, tokens["C"])

        original_post = client_a.post_event
        fail_accept = {"flag": True}
        fail_result = {"flag": True}

        def flaky(event):
            if event["event_type"] == "task.accepted" and fail_accept["flag"]:
                fail_accept["flag"] = False
                raise RefereeHttpError(503, "SERVICE_UNAVAILABLE", "accept drop")
            if event["event_type"] == "task.result" and fail_result["flag"]:
                fail_result["flag"] = False
                raise RefereeHttpError(503, "SERVICE_UNAVAILABLE", "result drop")
            return original_post(event)

        client_a.post_event = flaky  # type: ignore[method-assign]

        # 1) accepted 失败：未进 _done，也没执行播报
        agent_a.run_once(wait_ms=0)
        assert speaker.call_count == 0
        assert agent_a._pending_stage is not None

        # 2) 下次轮询恢复 accepted -> started -> 执行播报一次，result 故意失败
        agent_a.run_once(wait_ms=0)
        assert speaker.call_count == 1
        assert agent_a._pending_stage is None
        assert agent_a._pending_result is not None
    finally:
        server1.shutdown()
        server1.server_close()

    # 3) C 重启（新 server_instance_id），从同一持久化目录恢复（旧任务已中断不重放）
    _, server2, base_url2 = _start_durable_c(journal_dir, tokens)
    try:
        client_a._base_url = base_url2
        agent_a.run_once(wait_ms=0)
        assert speaker.call_count == 1
        assert agent_a._pending_result is None
        assert client_a.public_state()["data"]["state"] is None

        # 收到新服务实例响应后，应检测到 server_instance_id 变化并记入日志
        agent_a.post_heartbeat("ready")
        assert agent_a._server_instance_id is not None
        assert agent_a._server_instance_id != old_server_id
        events = [_json.loads(line) for line in log_buf.getvalue().splitlines() if line.strip()]
        changed = [e for e in events if e.get("event") == "server.instance_changed"]
        assert len(changed) == 1
        assert changed[0]["data"] == {"old": old_server_id, "new": agent_a._server_instance_id}
    finally:
        server2.shutdown()
        server2.server_close()


@pytest.mark.parametrize("lose_response_only", [False, True])
def test_durable_c_started_failure_recovers_via_run_once(tmp_path, lose_response_only):
    """started 未送达，或 C 已处理但响应丢失时，均由 run_once() 沿用原 request_id 恢复且播报只执行一次。"""
    from robot_speech.http_client import RefereeHttpError

    tokens = {"A": "tok-a", "B": "tok-b", "C": "tok-c", "D": "tok-d"}
    _, server, base_url = _start_durable_c(tmp_path / "priv", tokens)
    try:
        client_a = HttpRefereeClient(base_url, tokens["A"], source="A", sleep=lambda _s: None)
        speaker = SimulatedSpeaker(["completed"])
        agent_a = CommandAgent(
            client_a,
            {COMMAND_SPEECH_SAY: SpeechSayHandler(speaker)},
            runtime_mode="mock",
        )
        agent_a.post_heartbeat("ready")
        _c_create_mock_game(base_url, tokens["C"])

        original_post = client_a.post_event
        fail_started = {"flag": True}
        started_rids = []

        def flaky_started(event):
            if event["event_type"] == "task.started":
                started_rids.append(event["request_id"])
                if not lose_response_only and fail_started["flag"]:
                    fail_started["flag"] = False
                    raise RefereeHttpError(503, "SERVICE_UNAVAILABLE", "started undelivered")
                resp = original_post(event)
                if lose_response_only and fail_started["flag"]:
                    fail_started["flag"] = False
                    raise RefereeHttpError(503, "SERVICE_UNAVAILABLE", "started response lost")
                return resp
            return original_post(event)

        client_a.post_event = flaky_started  # type: ignore[method-assign]

        # 1) started 失败：未执行播报，保留在 _pending_stage
        agent_a.run_once(wait_ms=0)
        assert speaker.call_count == 0
        assert agent_a._pending_stage is not None
        cmd_id = agent_a._pending_stage[0]["command_id"]
        assert cmd_id not in agent_a._done

        # 2) 下次正常轮询：沿用原 request_id 补发 started，仅执行一次播报并推进为 succeeded
        agent_a.run_once(wait_ms=0)
        assert speaker.call_count == 1
        assert agent_a._pending_stage is None
        assert cmd_id in agent_a._done
        assert len(started_rids) == 2 and started_rids[0] == started_rids[1]
        assert client_a.command_status(cmd_id)["status"] == "succeeded"
    finally:
        server.shutdown()
        server.server_close()


def test_started_module_conflict_does_not_execute_device(referee):
    """补发 started 遭到 MODULE_CONFLICT 拒绝时，即使任务状态为 running 也绝不执行播报。"""
    from robot_speech.http_client import RefereeHttpError

    client = HttpRefereeClient(referee.base_url, TOKEN, source="A", sleep=lambda _s: None)
    speaker = SimulatedSpeaker(["completed"])
    agent = CommandAgent(client, {COMMAND_SPEECH_SAY: SpeechSayHandler(speaker)})
    referee.enqueue(COMMAND_SPEECH_SAY, SAY_PAYLOAD)
    cmd = referee.commands[0]

    original_post = client.post_event
    started_calls = {"n": 0}

    def conflict_on_started_retry(event):
        if event["event_type"] == "task.started":
            started_calls["n"] += 1
            if started_calls["n"] == 1:
                raise RefereeHttpError(503, "SERVICE_UNAVAILABLE", "transient")
            raise RefereeHttpError(409, "MODULE_CONFLICT", "instance rejected")
        return original_post(event)

    client.post_event = conflict_on_started_retry  # type: ignore[method-assign]
    client.command_status = lambda _cid: {"status": "running", "cancel_requested": False}  # type: ignore[method-assign]

    # 首次拉取：started 暂态失败，未播报
    agent.run_once(wait_ms=0)
    assert speaker.call_count == 0
    assert agent._pending_stage is not None

    # 补发 started 收到 MODULE_CONFLICT：必须停止执行，播报次数保持 0
    agent.run_once(wait_ms=0)
    assert speaker.call_count == 0
    assert agent._pending_stage is None
    assert cmd["command_id"] in agent._done


# ---------------------------------------------------------------------------
# 回执绑定、拒收诊断、新回答与改口规则（对齐 C b75f292）
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "utterance, expected_intent, expected_reason",
    [
        ("今天天气不错", "unsupported", "unsupported"),
        ("是不是", "unsupported", "ambiguous"),
        ("怎么玩", "help", None),
        ("暂停游戏", "pause", None),
        ("是的", "answer", None),
    ],
)
def test_listen_result_copies_window_bindings_for_all_intents(utterance, expected_intent, expected_reason):
    """所有成功取得文本的意图分支都必须原样复制 pending_id / pending_version / question_id，且保持十字段。"""
    pid = new_id()
    qid = new_id()
    payload = {
        "allowed_intents": ["answer", "pause", "exit", "help", "repeat_last", "correct_answer"],
        "pending_id": pid,
        "pending_version": 4,
        "question_id": qid,
        "correction_question_id": new_id(),
        "max_listen_ms": 15000,
    }
    res = build_listen_result(parse(utterance), payload, utterance)
    assert tuple(res) == LISTEN_RESULT_FIELDS
    assert "correction_question_id" not in res
    assert res["intent"] == expected_intent
    assert res["reason"] == expected_reason
    assert res["pending_id"] == pid
    assert res["pending_version"] == 4
    assert res["question_id"] == qid


def test_rejected_result_preserves_diagnostics_and_tracks_blocked_server_state(referee):
    """终态回执被拒后，保存完整原始事件与错误码；服务端仍为 running 时不得假定已释放。"""
    from robot_speech.http_client import RefereeHttpError

    client = HttpRefereeClient(referee.base_url, TOKEN, source="A", sleep=lambda _s: None)
    speaker = SimulatedSpeaker(["completed"])
    agent = CommandAgent(client, {COMMAND_SPEECH_SAY: SpeechSayHandler(speaker)})
    referee.enqueue(COMMAND_SPEECH_SAY, SAY_PAYLOAD)
    cmd = referee.commands[0]

    original_post = client.post_event

    def reject_result(event):
        if event["event_type"] == "task.result":
            raise RefereeHttpError(400, "BAD_REQUEST", "BAD_RESULT")
        return original_post(event)

    client.post_event = reject_result  # type: ignore[method-assign]
    server_state = {"status": "running", "cancel_requested": False}
    client.command_status = lambda _cid: dict(server_state)  # type: ignore[method-assign]

    agent.run_once(wait_ms=0)
    assert len(agent._rejected_results) == 1
    diag = agent._rejected_results[0]
    assert diag["code"] == "BAD_REQUEST"
    assert diag["command"]["command_id"] == cmd["command_id"]
    assert diag["event"]["event_type"] == "task.result"
    assert agent._blocked_result is not None
    assert cmd["command_id"] not in agent._done

    # 服务端仍为 running 时，flush_pending() 继续保持阻塞，不拉新任务
    assert agent.flush_pending() is False
    assert cmd["command_id"] not in agent._done

    # 当服务端操作员取消/释放任务后，flush_pending() 解除阻塞并标记 _done
    server_state["status"] = "cancelled"
    server_state["executor_state"] = "idle"
    assert agent.flush_pending() is True
    assert agent._blocked_result is None
    assert cmd["command_id"] in agent._done


@pytest.mark.parametrize(
    "text, expected_intent, expected_bool",
    [
        ("是", "AFFIRM", True),
        ("不是", "DENY", False),
        ("是，啊不对，不是", "DENY", False),
        ("不是，不对，是", "AFFIRM", True),
        ("上一题我答错了，应该不是", "CORRECT_ANSWER", False),
        ("上一题应该是", "CORRECT_ANSWER", True),
    ],
)
def test_answer_and_correction_parsing_rules(text, expected_intent, expected_bool):
    res = parse(text)
    assert res.accepted is True
    assert res.intent.value == expected_intent
    if expected_intent == "CORRECT_ANSWER":
        assert bool(res.value) is expected_bool


@pytest.mark.parametrize("ambiguous_text", ["上一题我答错了", "上一题是不是", "是，啊不对，是也不是", "是也不是"])
def test_ambiguous_correction_is_rejected_not_guessed(ambiguous_text):
    res = parse(ambiguous_text)
    assert res.accepted is False


def test_correct_answer_adds_11th_field_only_when_allowed_and_bound():
    corr_qid = new_id()
    cur_qid = new_id()
    allowed_payload = {
        "allowed_intents": ["answer", "correct_answer", "pause", "exit", "help"],
        "pending_id": None,
        "pending_version": None,
        "question_id": cur_qid,
        "correction_question_id": corr_qid,
        "max_listen_ms": 15000,
    }
    res = build_listen_result(parse("上一题我答错了，应该不是"), allowed_payload, "上一题我答错了，应该不是")
    assert res["intent"] == "correct_answer"
    assert res["answer"] is False
    assert res["question_id"] == cur_qid
    assert res["correction_question_id"] == corr_qid
    assert tuple(res) == LISTEN_RESULT_FIELDS + ("correction_question_id",)

    # 窗口禁止改口时，必须回 unsupported 且不带第 11 字段
    forbidden_payload = dict(allowed_payload, allowed_intents=["confirm", "cancel"], correction_question_id=None)
    blocked = build_listen_result(parse("上一题我答错了，应该不是"), forbidden_payload, "上一题我答错了，应该不是")
    assert blocked["intent"] == "unsupported"
    assert blocked["reason"] == "unsupported"
    assert tuple(blocked) == LISTEN_RESULT_FIELDS


def test_real_c_b75f292_answer_self_repair_correction_and_cutoff(tmp_path):
    """用 C 最新 ManagedCoordinator (b75f292) 验证：直接回答、同句改口、上一答更正、不重复扣次、D 重算、截止拒绝与暂停迟到回执。"""
    import sys
    import threading
    from pathlib import Path

    net_src = Path(__file__).resolve().parents[2] / "robot_referee" / "network_service" / "src"
    if str(net_src) not in sys.path:
        sys.path.insert(0, str(net_src))

    from network_v1.d_strategy_adapter import decide
    from network_v1.managed import ManagedCoordinator
    from network_v1.transport import create_server

    tokens = {"A": "tok-a", "B": "tok-b", "C": "tok-c", "D": "tok-d"}
    coord = ManagedCoordinator(tokens, tmp_path / "priv")
    server = create_server(coord, port=0, host="127.0.0.1")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}"

    def _drive_d_once(client_d):
        cmd = client_d.pull_command(module="D", lane="strategy", wait_ms=0)
        if cmd is None:
            return False
        client_d.post_event({
            "protocol_version": "1.0", "request_id": new_id(), "game_id": cmd["game_id"],
            "input_epoch": cmd["input_epoch"], "source": "D", "command_id": cmd["command_id"],
            "event_type": "task.accepted", "payload": {},
        })
        client_d.post_event({
            "protocol_version": "1.0", "request_id": new_id(), "game_id": cmd["game_id"],
            "input_epoch": cmd["input_epoch"], "source": "D", "command_id": cmd["command_id"],
            "event_type": "task.started", "payload": {},
        })
        res = decide(cmd["payload"], game_id=cmd["game_id"])
        client_d.post_event({
            "protocol_version": "1.0", "request_id": new_id(), "game_id": cmd["game_id"],
            "input_epoch": cmd["input_epoch"], "source": "D", "command_id": cmd["command_id"],
            "event_type": "task.result", "payload": {"status": "success", "result": res, "error": None},
        })
        return True

    try:
        from robot_speech.team_protocol import build_heartbeat

        client_a = HttpRefereeClient(base_url, tokens["A"], source="A", sleep=lambda _s: None)
        client_d = HttpRefereeClient(base_url, tokens["D"], source="D", sleep=lambda _s: None)
        client_d.post_event(
            build_heartbeat(
                instance_id=client_d.instance_id,
                source="D",
                module_status="ready",
                active_command_ids=[],
                capabilities=["strategy.decide"],
                runtime_mode="mock",
            )
        )
        utterances = [
            "今天天气不错",                  # 1) unsupported（验证绑定字段不炸 400 BAD_RESULT）
            "怎么玩",                        # 2) help 控制意图
            "是",                            # 3) 第 1 题直接回答 True（剩余 7->6）
            "是，啊不对，不是",              # 4) 第 2 题同句改口 False（剩余 6->5，只扣一次）
            "上一题我答错了，应该是",        # 5) 更正第 2 题为 True（剩余仍 5，D 收到更新历史重算）
        ]
        speaker = SimulatedSpeaker(["completed"])
        agent_a = CommandAgent(
            client_a,
            {
                COMMAND_SPEECH_SAY: SpeechSayHandler(speaker),
                COMMAND_SPEECH_LISTEN: SpeechListenHandler(ScriptedInput(utterances)),
            },
            runtime_mode="mock",
        )
        agent_a.post_heartbeat("ready")
        _c_create_mock_game(base_url, tokens["C"], mode="player_hides")

        # 开场播报 -> D 第 1 问 -> A 播报第 1 问 -> unsupported -> 重说播报 -> help -> 重说播报 -> "是"
        assert agent_a.run_once(wait_ms=0) is not None  # 开场 say
        assert _drive_d_once(client_d) is True          # D 第 1 问
        assert agent_a.run_once(wait_ms=0) is not None  # say 第 1 问
        assert agent_a.run_once(wait_ms=0) is not None  # listen -> unsupported
        assert agent_a.run_once(wait_ms=0) is not None  # say 请重说
        assert agent_a.run_once(wait_ms=0) is not None  # listen -> help
        assert agent_a.run_once(wait_ms=0) is not None  # say help 提示
        assert agent_a.run_once(wait_ms=0) is not None  # listen -> "是"

        pub = client_a.public_state()["data"]["state"]
        assert pub["remaining_questions"] == 6
        assert [h["answer"] for h in pub["history"]] == [True]

        # D 第 2 问 -> A 播报 -> 同句改口 "是，啊不对，不是"
        assert _drive_d_once(client_d) is True
        assert agent_a.run_once(wait_ms=0) is not None  # say 第 2 问
        assert agent_a.run_once(wait_ms=0) is not None  # listen -> answer=False
        pub = client_a.public_state()["data"]["state"]
        assert pub["remaining_questions"] == 5
        assert [h["answer"] for h in pub["history"]] == [True, False]

        # D 第 3 问 -> A 播报 -> 显式改口 "上一题我答错了，应该是"
        assert _drive_d_once(client_d) is True
        assert agent_a.run_once(wait_ms=0) is not None  # say 第 3 问
        assert agent_a.run_once(wait_ms=0) is not None  # listen -> correct_answer=True
        pub = client_a.public_state()["data"]["state"]
        assert pub["remaining_questions"] == 5  # 更正不扣次数
        assert [h["answer"] for h in pub["history"]] == [True, True]
        assert len(coord.answer_corrections) == 1

        # D 收到更新后的 history=[True, True] 重新出题
        assert agent_a.run_once(wait_ms=0) is not None  # say "已更正上一题，重新计算下一问。"
        d_cmd = client_d.pull_command(module="D", lane="strategy", wait_ms=0)
        assert d_cmd is not None
        assert [h["answer"] for h in d_cmd["payload"]["history"]] == [True, True]
    finally:
        server.shutdown()
        server.server_close()


def test_real_c_b75f292_paused_late_result_releases_executor(tmp_path):
    """暂停后的迟到回执被 C 正常消化释放执行器，且旧回答不推进游戏。"""
    import sys
    import threading
    from pathlib import Path

    net_src = Path(__file__).resolve().parents[2] / "robot_referee" / "network_service" / "src"
    if str(net_src) not in sys.path:
        sys.path.insert(0, str(net_src))

    from network_v1.d_strategy_adapter import decide
    from network_v1.managed import ManagedCoordinator
    from network_v1.transport import create_server

    tokens = {"A": "tok-a", "B": "tok-b", "C": "tok-c", "D": "tok-d"}
    coord = ManagedCoordinator(tokens, tmp_path / "priv")
    server = create_server(coord, port=0, host="127.0.0.1")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}"

    try:
        from robot_speech.team_protocol import build_heartbeat

        client_a = HttpRefereeClient(base_url, tokens["A"], source="A", sleep=lambda _s: None)
        client_d = HttpRefereeClient(base_url, tokens["D"], source="D", sleep=lambda _s: None)
        client_d.post_event(
            build_heartbeat(
                instance_id=client_d.instance_id,
                source="D",
                module_status="ready",
                active_command_ids=[],
                capabilities=["strategy.decide"],
                runtime_mode="mock",
            )
        )
        speaker = SimulatedSpeaker(["completed"])
        agent_a = CommandAgent(
            client_a,
            {
                COMMAND_SPEECH_SAY: SpeechSayHandler(speaker),
                COMMAND_SPEECH_LISTEN: SpeechListenHandler(ScriptedInput(["是"])),
            },
            runtime_mode="mock",
        )
        agent_a.post_heartbeat("ready")
        _c_create_mock_game(base_url, tokens["C"], mode="player_hides")
        agent_a.run_once(wait_ms=0)  # 开场 say

        d_cmd = client_d.pull_command(module="D", lane="strategy", wait_ms=0)
        assert d_cmd is not None
        for et, pl in [("task.accepted", {}), ("task.started", {}), ("task.result", {"status": "success", "result": decide(d_cmd["payload"], game_id=d_cmd["game_id"]), "error": None})]:
            client_d.post_event({
                "protocol_version": "1.0", "request_id": new_id(), "game_id": d_cmd["game_id"],
                "input_epoch": d_cmd["input_epoch"], "source": "D", "command_id": d_cmd["command_id"],
                "event_type": et, "payload": pl,
            })

        agent_a.run_once(wait_ms=0)  # say 第 1 问
        listen_cmd = client_a.pull_command(module="A", lane="main", wait_ms=0)
        assert listen_cmd is not None

        # 模拟 A 领到 listen 并正在收音期间，C 暂停了对局（input_epoch 递增）
        client_a.post_event({
            "protocol_version": "1.0", "request_id": new_id(), "game_id": listen_cmd["game_id"],
            "input_epoch": listen_cmd["input_epoch"], "source": "A", "command_id": listen_cmd["command_id"],
            "event_type": "task.accepted", "payload": {},
        })
        client_a.post_event({
            "protocol_version": "1.0", "request_id": new_id(), "game_id": listen_cmd["game_id"],
            "input_epoch": listen_cmd["input_epoch"], "source": "A", "command_id": listen_cmd["command_id"],
            "event_type": "task.started", "payload": {},
        })
        with coord.lock:
            coord.control("pause")

        # 迟到的 answer 回执发回 C：C 按 504ffe1/b75f292 释放执行器，但旧回答不推进 history
        res_payload = build_listen_result(parse("是"), listen_cmd["payload"], "是")
        client_a.post_event({
            "protocol_version": "1.0", "request_id": new_id(), "game_id": listen_cmd["game_id"],
            "input_epoch": listen_cmd["input_epoch"], "source": "A", "command_id": listen_cmd["command_id"],
            "event_type": "task.result", "payload": {"status": "success", "result": res_payload, "error": None},
        })

        pub = client_a.public_state()["data"]["state"]
        assert pub["paused"] is True
        assert pub["history"] == []
        assert coord.tasks[listen_cmd["command_id"]]["executor_state"] == "idle"
    finally:
        server.shutdown()
        server.server_close()


# ---------------------------------------------------------------------------
# 现场复现边界：expired/unknown、录音顺序与超时、反例解析与持久化诊断
# ---------------------------------------------------------------------------


def test_expired_unknown_keeps_blocked_and_reports_degraded_heartbeat(referee, tmp_path):
    """status=expired 且 executor_state=unknown 时，不得标 _done，且心跳报 degraded、不拉新任务。"""
    from robot_speech.http_client import RefereeHttpError

    rejected_log = tmp_path / "rejected.jsonl"
    client = HttpRefereeClient(referee.base_url, TOKEN, source="A", sleep=lambda _s: None)
    speaker = SimulatedSpeaker(["completed"])
    agent = CommandAgent(
        client,
        {COMMAND_SPEECH_SAY: SpeechSayHandler(speaker)},
        rejected_log_path=str(rejected_log),
    )
    referee.enqueue(COMMAND_SPEECH_SAY, SAY_PAYLOAD)
    cmd = referee.commands[0]

    original_post = client.post_event

    def reject_result(event):
        if event["event_type"] == "task.result":
            raise RefereeHttpError(409, "COMMAND_NOT_RUNNABLE", "expired")
        return original_post(event)

    client.post_event = reject_result  # type: ignore[method-assign]
    server_state = {"status": "expired", "executor_state": "unknown", "cancel_requested": False}
    client.command_status = lambda _cid: dict(server_state)  # type: ignore[method-assign]

    agent.run_once(wait_ms=0)
    assert cmd["command_id"] not in agent._done
    assert agent._blocked_result is not None
    assert agent.flush_pending() is False

    # 恢复原始 post_event 以发心跳，验证此时心跳为 degraded
    client.post_event = original_post  # type: ignore[method-assign]
    agent.post_heartbeat()
    hb = referee.events_of("module.heartbeat")[-1]["payload"]
    assert hb["module_status"] == "degraded"

    # 验证持久化诊断日志包含关键字段且不含令牌
    import json as _json

    lines = rejected_log.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    rec = _json.loads(lines[0])
    assert rec["command_id"] == cmd["command_id"]
    assert rec["game_id"] == cmd["game_id"]
    assert rec["input_epoch"] == cmd["input_epoch"]
    assert rec["code"] == "COMMAND_NOT_RUNNABLE"
    assert rec["server_status"] == "expired"
    assert rec["executor_state"] == "unknown"
    assert TOKEN not in lines[0]

    # 当服务端执行器恢复为 idle 后，解除阻塞并恢复 ready
    server_state["executor_state"] = "idle"
    assert agent.flush_pending() is True
    assert agent._blocked_result is None
    assert cmd["command_id"] in agent._done
    agent.post_heartbeat()
    assert referee.events_of("module.heartbeat")[-1]["payload"]["module_status"] == "ready"


def test_listen_drains_before_start_listening_and_filters_stale_utterances():
    """先清旧队列再开麦：开麦期间到达的“是”不会被清掉；早于本窗的迟到语音会被过滤。"""
    from robot_speech.ports import Utterance

    class RaceInput:
        drain_before_listen = True
        device_degraded = False

        def __init__(self) -> None:
            self.events = []
            self.items = [Utterance(text="旧语音", captured_at=1.0)]

        def drain(self) -> int:
            self.events.append("drain")
            self.items.clear()
            return 1

        def start_listening(self) -> bool:
            self.events.append("start")
            # 模拟开麦服务返回前，识别结果“是”已经到达
            self.items.append(Utterance(text="是", captured_at=105.0))
            return True

        def stop_listening(self) -> bool:
            self.events.append("stop")
            return True

        def poll(self, timeout: float = 0.0):  # noqa: ARG002
            return self.items.pop(0) if self.items else None

    now = {"t": 100.0}
    src = RaceInput()
    payload = dict(LISTEN_PAYLOAD, allowed_intents=["answer"], question_id=new_id())
    outcome = SpeechListenHandler(src, clock=lambda: now["t"])(make_ctx(payload))
    assert src.events == ["drain", "start", "stop"]
    assert outcome.status == "success"
    assert outcome.result["answer"] is True


def test_start_and_stop_listening_failure_handling(referee):
    """开麦失败直接回传 CAPABILITY_UNAVAILABLE；停麦失败标 degraded 且不再拉新任务。"""
    client = HttpRefereeClient(referee.base_url, TOKEN, source="A", sleep=lambda _s: None)

    class FailStartInput:
        device_degraded = False

        def start_listening(self) -> bool:
            return False

        def stop_listening(self) -> bool:
            return True

        def poll(self, timeout: float = 0.0):  # noqa: ARG002
            raise AssertionError("开麦失败后不应继续等待语音")

    outcome = SpeechListenHandler(FailStartInput())(make_ctx(LISTEN_PAYLOAD))
    assert outcome.status == "failed"
    assert outcome.error["code"] == "CAPABILITY_UNAVAILABLE"

    class FailStopInput:
        device_degraded = False

        def start_listening(self) -> bool:
            return True

        def stop_listening(self) -> bool:
            self.device_degraded = True
            return False

        def poll(self, timeout: float = 0.0):  # noqa: ARG002
            return None

    src = FailStopInput()
    agent = CommandAgent(
        client,
        {COMMAND_SPEECH_LISTEN: SpeechListenHandler(src)},
        device_degraded_check=lambda: src.device_degraded,
    )
    referee.enqueue(COMMAND_SPEECH_LISTEN, dict(LISTEN_PAYLOAD, max_listen_ms=50))
    agent.run_once(wait_ms=0)
    assert src.device_degraded is True
    assert agent.flush_pending() is False
    agent.post_heartbeat()
    assert referee.events_of("module.heartbeat")[-1]["payload"]["module_status"] == "degraded"


@pytest.mark.parametrize(
    "text",
    ["不要把上一题改成不是", "我没说上一题应该是", "有人说上一题应该是", "上一题是不是"],
)
def test_negated_or_quoted_previous_correction_is_rejected(text):
    assert parse(text).accepted is False


@pytest.mark.parametrize(
    "text, expected_intent",
    [("是啊不对不是", "DENY"), ("不是不对是", "AFFIRM")],
)
def test_punctuation_free_self_repair_parses_cleanly(text, expected_intent):
    res = parse(text)
    assert res.accepted is True
    assert res.intent.value == expected_intent


def test_combined_stop_failure_and_result_send_failure_still_flushes_result(referee):
    """组合故障：停麦失败(device_degraded=True) + 结果首轮断网，后续仍必须先补发结果，再阻止新任务。"""
    from robot_speech.http_client import RefereeHttpError

    client = HttpRefereeClient(referee.base_url, TOKEN, source="A", sleep=lambda _s: None)

    class FailStopInput:
        device_degraded = False

        def start_listening(self) -> bool:
            return True

        def stop_listening(self) -> bool:
            self.device_degraded = True
            return False

        def poll(self, timeout: float = 0.0):  # noqa: ARG002
            return None

    src = FailStopInput()
    agent = CommandAgent(
        client,
        {COMMAND_SPEECH_LISTEN: SpeechListenHandler(src)},
        device_degraded_check=lambda: src.device_degraded,
    )
    referee.enqueue(COMMAND_SPEECH_LISTEN, dict(LISTEN_PAYLOAD, max_listen_ms=50))

    original_post = client.post_event
    drop_once = {"flag": True}

    def flaky_result(event):
        if event["event_type"] == "task.result" and drop_once["flag"]:
            drop_once["flag"] = False
            raise RefereeHttpError(503, "SERVICE_UNAVAILABLE", "network drop")
        return original_post(event)

    client.post_event = flaky_result  # type: ignore[method-assign]

    # 1) 首次执行：停麦失败标降级，且 task.result 首轮发送失败
    agent.run_once(wait_ms=0)
    assert src.device_degraded is True
    assert agent._pending_result is not None
    assert referee.results() == []

    # 2) 后续轮询：尽管设备降级，仍必须先补发挂起结果；补发成功后继续阻止拉新任务
    assert agent.flush_pending() is False  # 结果已补发，但因 device_degraded 阻止拉新任务
    assert agent._pending_result is None
    assert len(referee.results()) == 1
    assert referee.results()[0]["payload"]["error"]["code"] == "NO_SPEECH"
    agent.post_heartbeat()
    assert referee.events_of("module.heartbeat")[-1]["payload"]["module_status"] == "degraded"


@pytest.mark.parametrize("late_raises", [False, True])
def test_combined_start_timeout_and_late_background_completion(late_raises):
    """组合故障：开麦服务超时后，无论后台迟到成功还是抛异常（设备可能已执行但响应丢失），都必须补停麦才解除降级。"""
    import importlib.util
    import sys
    import threading
    import types
    from pathlib import Path

    # 仅在测试内注入最小 rospy/std_msgs 桩以加载 RosInput 真实实现
    fake_rospy = types.ModuleType("rospy")
    fake_rospy.ROSException = RuntimeError
    fake_rospy.ServiceProxy = lambda *a, **kw: None
    fake_rospy.Subscriber = lambda *a, **kw: None
    fake_rospy.wait_for_service = lambda *a, **kw: None
    fake_rospy.logwarn = lambda *a, **kw: None
    fake_rospy.logerr = lambda *a, **kw: None
    fake_rospy.logwarn_throttle = lambda *a, **kw: None
    fake_rospy.is_shutdown = lambda: False
    fake_std = types.ModuleType("std_msgs")
    fake_std_msg = types.ModuleType("std_msgs.msg")
    fake_std_msg.Empty = object
    fake_std_msg.String = object
    fake_std.msg = fake_std_msg

    saved = {k: sys.modules.get(k) for k in ("rospy", "std_msgs", "std_msgs.msg")}
    sys.modules["rospy"] = fake_rospy
    sys.modules["std_msgs"] = fake_std
    sys.modules["std_msgs.msg"] = fake_std_msg
    try:
        node_path = Path(__file__).resolve().parents[1] / "scripts" / "speech_node.py"
        spec = importlib.util.spec_from_file_location("speech_node_test_mod", node_path)
        mod = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(mod)
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v

    release_start = threading.Event()
    start_calls = {"n": 0}
    stop_called = threading.Event()
    device_started = {"flag": False}

    def fake_wakeup_mute(**_kw):
        start_calls["n"] += 1
        release_start.wait(2.0)
        device_started["flag"] = True  # 设备已开始录音
        if late_raises:
            raise RuntimeError("response lost after device started")

    inp = mod.RosInput(lambda: None, auto_record=False)
    inp._auto_record = True
    inp._wakeup_mute = fake_wakeup_mute
    inp._stop_recording = lambda: stop_called.set()

    # 1) 开麦超时：返回 False、设备标记降级、后台线程仍在跑
    assert inp.start_listening(timeout=0.05) is False
    assert inp.device_degraded is True
    assert inp._inflight_start is not None and inp._inflight_start.is_alive()

    # 2) 未结束前禁止新开麦，且普通 stop_listening 不能误清降级
    assert inp.start_listening(timeout=0.05) is False
    assert start_calls["n"] == 1
    assert inp.stop_listening(timeout=0.05) is False
    assert inp.device_degraded is True

    # 3) 后台开麦迟到完成（含抛异常但设备已执行） -> 自动补停麦 -> 完成后才解除降级
    release_start.set()
    assert stop_called.wait(timeout=1.0) is True
    assert device_started["flag"] is True
    deadline = time.monotonic() + 1.0
    while inp.device_degraded and time.monotonic() < deadline:
        time.sleep(0.01)
    assert inp.device_degraded is False


def test_start_timeout_race_worker_finishes_first_does_not_leave_degraded():
    """并发时序：强制后台在超时标记后立刻完成收尾，主线程恢复后不得把 device_degraded 覆盖回 True。"""
    import importlib.util
    import sys
    import threading
    import types
    from pathlib import Path

    fake_rospy = types.ModuleType("rospy")
    fake_rospy.ROSException = RuntimeError
    fake_rospy.ServiceProxy = lambda *a, **kw: None
    fake_rospy.Subscriber = lambda *a, **kw: None
    fake_rospy.wait_for_service = lambda *a, **kw: None
    fake_rospy.logwarn = lambda *a, **kw: None
    fake_rospy.logerr = lambda *a, **kw: None
    fake_rospy.logwarn_throttle = lambda *a, **kw: None
    fake_rospy.is_shutdown = lambda: False
    fake_std = types.ModuleType("std_msgs")
    fake_std_msg = types.ModuleType("std_msgs.msg")
    fake_std_msg.Empty = object
    fake_std_msg.String = object
    fake_std.msg = fake_std_msg

    saved = {k: sys.modules.get(k) for k in ("rospy", "std_msgs", "std_msgs.msg")}
    sys.modules["rospy"] = fake_rospy
    sys.modules["std_msgs"] = fake_std
    sys.modules["std_msgs.msg"] = fake_std_msg
    try:
        node_path = Path(__file__).resolve().parents[1] / "scripts" / "speech_node.py"
        spec = importlib.util.spec_from_file_location("speech_node_race_mod", node_path)
        mod = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(mod)
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v

    release_start = threading.Event()
    stop_finished = threading.Event()

    inp = mod.RosInput(lambda: None, auto_record=False)
    inp._auto_record = True
    inp._wakeup_mute = lambda **_kw: release_start.wait(2.0)
    inp._stop_recording = lambda: stop_finished.set()

    # 包装 _state_lock：当主线程释放完写 degraded=True 的锁后，立刻放行后台线程并等后台收尾完成再让主线程继续
    real_lock = inp._state_lock

    class _RaceLock:
        def __init__(self) -> None:
            self._entered_by_main = 0

        def __enter__(self):
            real_lock.__enter__()
            return self

        def __exit__(self, exc_type, exc, tb):
            is_main = threading.current_thread() is threading.main_thread()
            if is_main:
                self._entered_by_main += 1
                trigger_race = self._entered_by_main == 3  # 第三次加锁即超时标记锁
                worker_ref = inp._inflight_start if trigger_race else None
            else:
                trigger_race = False
                worker_ref = None
            real_lock.__exit__(exc_type, exc, tb)
            if trigger_race:
                release_start.set()
                assert stop_finished.wait(timeout=1.0) is True
                assert worker_ref is not None
                worker_ref.join(timeout=1.0)

    inp._state_lock = _RaceLock()  # type: ignore[assignment]
    assert inp.start_listening(timeout=0.05) is False
    # 即使后台在主线程返回前就已收尾完成，主线程也不得覆盖 device_degraded=False
    assert inp.device_degraded is False
    assert inp._inflight_start is None


@pytest.mark.parametrize(
    "state, expected",
    [
        ({}, False),
        ({"status": "unknown"}, False),
        ({"status": "failed"}, False),
        ({"status": "cancelled"}, False),
        ({"status": "expired"}, False),
        ({"status": "expired", "executor_state": "busy"}, False),
        ({"status": "expired", "executor_state": "unknown"}, False),
        ({"status": "failed", "executor_state": "unknown"}, False),
        ({"status": "cancelled", "executor_state": "busy"}, False),
        ({"status": "expired", "executor_state": "idle"}, True),
        ({"status": "cancelled", "executor_state": "idle"}, True),
        ({"status": "failed", "executor_state": "idle"}, True),
        ({"status": "succeeded", "executor_state": "idle"}, True),
        ({"status": "not_found"}, True),
        ({"status": "not_found", "executor_state": "idle"}, True),
    ],
)
def test_strict_server_task_released_rules(state, expected):
    from robot_speech.command_agent import _is_server_task_released

    assert _is_server_task_released(state) is expected
