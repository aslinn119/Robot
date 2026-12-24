import os
import json
import uuid
import time
import base64
import hashlib
import http.client
from urllib.parse import urlsplit

from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError


class ProtocolError(Exception):

    def __init__(self, code):
        self.code = code
        super().__init__(code)


class HttpClient:

    def __init__(self, base_url, token, connect_timeout=2.0, read_timeout=5.0):

        self.base_url = base_url.rstrip("/")
        self.token = token
        self.connect_timeout = connect_timeout
        self.read_timeout = read_timeout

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

        # 重试保持原始字节、事件编号与幂等键；拒绝类错误不自动重试。
        url = urlsplit(self.base_url + "/api/v1" + path)
        if url.scheme not in ("http", "https") or not url.hostname:
            raise ProtocolError("BAD_REQUEST")
        for attempt in range(3):
            connection_type = (http.client.HTTPSConnection
                               if url.scheme == "https" else http.client.HTTPConnection)
            connection = connection_type(url.hostname, url.port, timeout=self.connect_timeout)
            delay = (0.3, 0.9, 0.9)[attempt]
            retry = False
            try:
                connection.connect()
                connection.sock.settimeout(self.read_timeout)
                target = url.path + ("?" + url.query if url.query else "")
                connection.request(method, target, body=body, headers=request_headers)
                response = connection.getresponse()
                raw = response.read()
                if response.status in (429, 502, 503):
                    retry = True
                    if response.status == 429:
                        try:
                            delay = max(0.0, float(response.getheader("Retry-After", "1")))
                        except ValueError:
                            delay = 1.0
                else:
                    result = json.loads(raw.decode("utf-8"))
                    if not isinstance(result, dict) or "ok" not in result:
                        raise ValueError("Invalid response")
                    if response.status >= 400 or result["ok"] is not True:
                        raise ProtocolError(result.get("code", "INTERNAL_ERROR"))
                    return result.get("data")
            except (OSError, http.client.HTTPException, ValueError, UnicodeError):
                retry = True
            finally:
                connection.close()
            if retry and attempt < 2:
                time.sleep(delay)
        raise ProtocolError("SERVICE_UNAVAILABLE")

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
        payload, command=None, request_id=None
    ):

        # 严格按照八个公共字段构造消息
        event = {
            "protocol_version": "1.0",
            "request_id": request_id or uuid.uuid4().hex,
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
