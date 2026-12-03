import json
import uuid
import rospy

from camera_capture import CameraCapture


def main():

    rospy.init_node("roban_stage2_capture_test")

    camera = CameraCapture()

    print("===================================")
    print("Roban 第二阶段相机采集测试")
    print("按回车：发起一次采集请求")
    print("输入 q：退出程序")
    print("===================================")

    while not rospy.is_shutdown():

        command = input("\n等待操作：")

        if command.strip().lower() == "q":
            break

        # 模拟裁判发送的局号与请求编号
        game_id = uuid.uuid4().hex

        request_id = uuid.uuid4().hex

        print("采集请求已发出，等待稳定识别...")

        result = camera.capture(
            game_id=game_id,
            request_id=request_id,
            timeout=5.0
        )

        print("\n========== 采集结果 ==========")

        print(json.dumps(
            result,
            ensure_ascii=False,
            indent=4
        ))

        print("==============================")

    print("测试结束")


if __name__ == "__main__":
    main()
