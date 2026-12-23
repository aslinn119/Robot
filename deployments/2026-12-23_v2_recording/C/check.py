import json, os, urllib.request
version = os.environ["CHECK_VERSION"]
if version not in ("V1", "V2"):
    raise SystemExit("CHECK_VERSION 应为 V1 或 V2")
url = os.environ["CHECK_C"].rstrip("/") + "/api/v1/operator/modules"
req = urllib.request.Request(url, headers={"Authorization": "Bearer " + os.environ["ROBAN_TOKEN_C"]})
client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
with client.open(req, timeout=4) as reply:
    body = json.load(reply)
data = body["data"]
print("目标", version, url, "裁判实例", body["server_instance_id"])
want = dict(robot_enabled=True, motion_enabled=True, motion_status="enabled",
            thinking_action="think_gaze", card_search_enabled=True)
caps = {"A":{"speech.say","speech.listen"},
        "B":{"vision.capture","registration.confirm"},
        "D":{"strategy.decide","motion.execute","motion.look_at_person","motion.search_card"}}
if version == "V2":
    want.update(configurable_rules_enabled=True, v2_session_enabled=True)
    caps["D"].update(["strategy.configured_rules.v1", "strategy.v2_session.v1"])
issues = []
if version == "V1" and "v2_session_enabled" in data:
    issues.append("目标为 V1，接口却返回 V2 字段，请核对地址和版本")
for k, expected in want.items():
    print(k, data.get(k), "期望", expected)
    if data.get(k) != expected:
        issues.append(k)
for role, required in caps.items():
    m = data["modules"].get(role, {})
    missing = sorted(required - set(m.get("capabilities", [])))
    print(role, m.get("module_status"), m.get("runtime_mode"), "缺少能力", missing)
    if missing or m.get("module_status") != "ready" or m.get("runtime_mode") != "robot" or m.get("active_command_ids"):
        issues.append(role)
if data.get('blocking_tasks'):
    issues.append('仍有阻塞任务')
if issues:
    raise SystemExit("开局前请核对 " + ", ".join(issues))
print("开局前配置与能力声明一致")
