#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""[模拟设备 - 仅用于离线联调] 最小 B 视觉模拟客户端。

按 TEAM_INTERFACE v1.0 对接 C 的 8780 服务，只处理 `vision.capture` 与
`registration.confirm`，复用 `robot_fixture.py` 的最小 JPEG 证据格式。
真实牌面数值仅保存在本模拟客户端中，不会提前暴露给 A 或 D。
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import os
import sys
import time
import uuid
from datetime import datetime
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from PIL import Image


def _make_dummy_jpeg_b64() -> str:
    stream = io.BytesIO()
    Image.new("RGB", (16, 16), "white").save(stream, "JPEG")
    return base64.b64encode(stream.getvalue()).decode("ascii")


def main() -> int:
    parser = argparse.ArgumentParser(description="[MOCK] B 视觉模拟客户端")
    parser.add_argument("--server", default="http://127.0.0.1:8780", help="C 服务地址")
    parser.add_argument("--value", type=int, default=7, help="模拟卡牌点数（1~10）")
    args = parser.parse_args()

    if not 1 <= args.value <= 10:
        parser.error("--value 必须在 1~10 之间")

    token = os.environ.get("ROBAN_TOKEN_B", "").strip()
    if not token:
        parser.error("请先设置 ROBAN_TOKEN_B")

    instance = uuid.uuid4().hex
    base_url = args.server.rstrip("/")
    jpeg_b64 = _make_dummy_jpeg_b64()

    def request(path: str, body: dict | None = None, *, idem_key: str | None = None) -> dict:
        headers = {
            "Authorization": f"Bearer {token}",
            "X-Roban-Instance": instance,
            "Content-Type": "application/json; charset=utf-8",
        }
        if idem_key:
            headers["Idempotency-Key"] = idem_key
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        for attempt in range(3):
            try:
                req = Request(base_url + path, data=data, headers=headers)
                with urlopen(req, timeout=5) as resp:
                    return json.load(resp)["data"]
            except HTTPError as exc:
                raise RuntimeError(f"HTTP {exc.code}: {exc.read().decode('utf-8', 'replace')}") from exc
            except (URLError, TimeoutError):
                if attempt == 2:
                    raise
                time.sleep((0.3, 0.9)[attempt])
        raise RuntimeError("unreachable")

    def post_event(kind: str, payload: dict, cmd: dict | None = None) -> dict:
        return request(
            "/api/v1/events",
            {
                "protocol_version": "1.0",
                "request_id": uuid.uuid4().hex,
                "game_id": cmd["game_id"] if cmd else None,
                "input_epoch": cmd["input_epoch"] if cmd else None,
                "source": "B",
                "command_id": cmd["command_id"] if cmd else None,
                "event_type": kind,
                "payload": payload,
            },
        )

    print(f"[B-MOCK] 已启动，模拟牌面={args.value}（仅本端持有，仅用于离线联调）", flush=True)
    last_hb = 0.0
    try:
        while True:
            if time.monotonic() - last_hb >= 2.0:
                post_event(
                    "module.heartbeat",
                    {
                        "instance_id": instance,
                        "module_status": "ready",
                        "active_command_ids": [],
                        "capabilities": ["vision.capture", "registration.confirm"],
                        "runtime_mode": "mock",
                    },
                )
                last_hb = time.monotonic()

            cmd = request("/api/v1/modules/B/commands/next?lane=main&wait_ms=0")["command"]
            if cmd is None:
                time.sleep(0.2)
                continue

            post_event("task.accepted", {}, cmd)
            post_event("task.started", {}, cmd)
            ctype = cmd["command_type"]
            if ctype == "vision.capture":
                purpose = cmd["payload"]["purpose"]
                ev = request(
                    "/api/v1/evidence",
                    {
                        "protocol_version": "1.0",
                        "game_id": cmd["game_id"],
                        "command_id": cmd["command_id"],
                        "input_epoch": cmd["input_epoch"],
                        "mime_type": "image/jpeg",
                        "image_base64": jpeg_b64,
                    },
                    idem_key=uuid.uuid4().hex,
                )
                result = {
                    "purpose": purpose,
                    "value": args.value,
                    "marker_id": args.value - 1,
                    "consistent_frames": 3,
                    "frame_seq": 1,
                    "captured_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                    "evidence_id": ev["evidence_id"],
                }
            elif ctype == "registration.confirm":
                result = {
                    "candidate_id": cmd["payload"]["candidate_id"],
                    "candidate_version": cmd["payload"]["candidate_version"],
                    "confirmed": True,
                }
            else:
                post_event(
                    "task.result",
                    {
                        "status": "failed",
                        "result": None,
                        "error": {"code": "INTERNAL_ERROR", "message": f"未知命令 {ctype}"},
                    },
                    cmd,
                )
                continue

            post_event("task.result", {"status": "success", "result": result, "error": None}, cmd)
            extra = f" purpose={cmd['payload']['purpose']}" if ctype == "vision.capture" else ""
            print(f"[B-MOCK] 完成 {ctype}{extra} ({cmd['command_id']})", flush=True)
    except KeyboardInterrupt:
        print("[B-MOCK] 已停止", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
