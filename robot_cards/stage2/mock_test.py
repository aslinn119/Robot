import os
import json
import uuid

import rospy

from camera_capture import CameraCapture
from vision_service import VisionService


# 模拟证据上传记录
evidence_records = {}


def mock_upload(
    game_id, command_id,
    input_epoch, path
):

    # 检查证据文件真实存在
    with open(path, "rb") as f:
        data = f.read()

    # 检查JPEG格式与大小限制
    assert data.startswith(b"\xff\xd8")
    assert data.endswith(b"\xff\xd9")
    assert len(data) <= 2 * 1024 * 1024

    evidence_id = uuid.uuid4().hex

    evidence_records[evidence_id] = {
        "game_id": game_id,
        "command_id": command_id,
        "input_epoch": input_epoch,
        "path": path
    }

    return evidence_id


def main():

    rospy.init_node("roban_stage2_mock")

    camera = CameraCapture()

    service = VisionService(
        camera,
        mock_upload
    )

    game_id = uuid.uuid4().hex
    input_epoch = 0

    print("Roban B 模块模拟闭环测试")
    print("注意：当前为私密测试终端")

    # 第一步：登记采集
    input("\n请展示登记卡牌，按回车开始：")

    registration = service.handle_capture(
        game_id,
        uuid.uuid4().hex,
        input_epoch,
        {"purpose": "registration"}
    )

    if not registration["ok"]:
        print("登记采集失败:", registration)
        return

    print("登记采集成功，模拟证据已保存")

    candidate = registration["result"]

    # 第二步：模拟 C 下发私密确认
    confirm = service.handle_confirm({
        "candidate_id": uuid.uuid4().hex,
        "candidate_version": 1,
        "value": candidate["value"],
        "evidence_id": candidate["evidence_id"]
    })

    print("私密确认结果:")
    print(json.dumps(
        confirm, ensure_ascii=False, indent=2
    ))

    if not confirm["ok"]:
        print("确认失败，结束本次模拟")
        return

    if not confirm["result"]["confirmed"]:
        print("玩家拒绝，等待裁判重新采集")
        return

    print("玩家确认成功")

    # 第三步：模拟 C 下发揭牌请求
    input("\n请展示揭牌卡牌，按回车开始：")

    reveal = service.handle_capture(
        game_id,
        uuid.uuid4().hex,
        input_epoch,
        {"purpose": "reveal"}
    )

    print("揭牌响应:")
    print(json.dumps(
        reveal, ensure_ascii=False, indent=2
    ))

    if reveal["ok"]:

        # 验证两次采集使用不同证据
        assert (
            candidate["evidence_id"]
            != reveal["result"]["evidence_id"]
        )

        print("登记与揭牌证据相互独立")
        print("B模块模拟闭环测试完成")

    else:
        print("揭牌采集失败")


if __name__ == "__main__":
    main()
