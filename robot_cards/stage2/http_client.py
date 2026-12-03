import os
import json
import uuid
import time
import base64
import hashlib

from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError


class ProtocolError(Exception):

    def __init__(self, code):
        self.code = code
        super().__init__(code)


class HttpClient:

    def __init__(self, base_url, token):

        self.base_url = base_url.rstrip("/")
        self.token = token

        # 每个客户端进程使用独立实例编号
        self.instance_id = uuid.uuid4().hex

    def request(
        self, method, path,
        payload=None, headers=None
    ):

        request_headers = {
            "Content-Type":
                "application/json; charset=utf-8",
            "Authorization":
                "Bearer " + self.token,
            "X-Roban-Instance":
                self.instance_id
        }

        if headers:
            request_headers.update(headers)

        body = None

        if payload is not None:
            body = json.dumps(
                payload,
                ensure_ascii=False,
                allow_nan=False
            ).encode("utf-8")

        # 网络异常时沿用原请求内容重试
        for attempt in range(2):

            req = Request(
                self.base_url + "/api/v1" + path,
                data=body,
                headers=request_headers,
                method=method
            )

            try:

                with urlopen(req, timeout=3) as resp:
                    result = json.loads(
                        resp.read().decode("utf-8")
                    )

            except HTTPError as exc:

                try:
                    result = json.loads(
                        exc.read().decode("utf-8")
                    )
                    code = result.get(
                        "code", "INTERNAL_ERROR"
                    )
                except Exception:
                    code = "INTERNAL_ERROR"

                raise ProtocolError(code)

            except (URLError, TimeoutError, OSError):

                if attempt == 0:
                    time.sleep(0.2)
                    continue

                raise ProtocolError(
                    "SERVICE_UNAVAILABLE"
                )

            if not result.get("ok"):
                raise ProtocolError(
                    result.get(
                        "code", "INTERNAL_ERROR"
                    )
                )

            return result.get("data")

    def health(self):

        return self.request("GET", "/health")

    def next_command(self):

        data = self.request(
            "GET",
            "/modules/B/commands/next"
            "?lane=main&wait_ms=1000"
        )

        return data["command"]

    def command_status(self, command_id):

        return self.request(
            "GET",
            "/commands/" + command_id
        )

    def event(
        self, event_type,
        payload, command=None
    ):

        # 严格按照八个公共字段构造消息
        event = {
            "protocol_version": "1.0",
            "request_id": uuid.uuid4().hex,
            "game_id": None,
            "input_epoch": None,
            "source": "B",
            "command_id": None,
            "event_type": event_type,
            "payload": payload
        }

        if command is not None:

            event["game_id"] = command["game_id"]
            event["input_epoch"] = command["input_epoch"]
            event["command_id"] = command["command_id"]

        return self.request(
            "POST", "/events", event
        )

    def heartbeat(
        self, active_ids=None,
        runtime_mode="robot"
    ):

        active_ids = active_ids or []

        return self.event(
            "module.heartbeat",
            {
                "instance_id": self.instance_id,
                "module_status":
                    "busy" if active_ids else "ready",
                "active_command_ids": active_ids,
                "capabilities": [
                    "vision.capture",
                    "registration.confirm"
                ],
                "runtime_mode": runtime_mode
            }
        )

    def upload_evidence(
        self, game_id, command_id,
        input_epoch, path
    ):

        with open(path, "rb") as f:
            image = f.read()

        # 检查证据格式及大小
        if not image.startswith(b"\xff\xd8"):
            raise ProtocolError("EVIDENCE_FAILED")

        if not image.endswith(b"\xff\xd9"):
            raise ProtocolError("EVIDENCE_FAILED")

        if len(image) > 2 * 1024 * 1024:
            raise ProtocolError("EVIDENCE_FAILED")

        # JPEG 二进制数据转换为 Base64
        encoded = base64.b64encode(
            image
        ).decode("ascii")

        payload = {
            "protocol_version": "1.0",
            "game_id": game_id,
            "command_id": command_id,
            "input_epoch": input_epoch,
            "mime_type": "image/jpeg",
            "image_base64": encoded
        }

        # 网络重试使用同一个幂等键
        key = uuid.uuid4().hex

        data = self.request(
            "POST",
            "/evidence",
            payload,
            headers={
                "Idempotency-Key": key
            }
        )

        # 核对服务端接收到的图片内容
        local_sha256 = hashlib.sha256(
            image
        ).hexdigest()

        if data["sha256"] != local_sha256:
            raise ProtocolError("EVIDENCE_FAILED")

        return data["evidence_id"]
