"""在已打补丁的候选根目录运行。只读同帧比较，不创建头部发布器，不保存图片。"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / 'robot_strategy/src'))
import cv2
import numpy as np
from robot_strategy.gaze_runner import HogReader, hog_center


def compare(frames, detector, xml):
    cascade = cv2.CascadeClassifier(str(xml))
    if cascade.empty():
        raise RuntimeError('原厂 Haar XML 无法加载')
    def haar(frame):
        gray = cv2.cvtColor(cv2.resize(frame, (320, 240)), cv2.COLOR_BGR2GRAY)
        boxes = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=3,
                                         minSize=(26, 20), maxSize=(213, 213))
        if len(boxes):
            x, y, w, h = map(int, max(boxes, key=lambda box: int(box[2])*int(box[3])))
            return (2*x+w, 2*y+h)
    methods = ['hog320', 'hog640', 'haar_local']
    stats = {m: [] for m in methods}
    for i, (frame, stamp) in enumerate(frames):
        row = dict(index=i, stamp_ns=stamp)
        for m in methods[i%3:] + methods[:i%3]:
            start = time.perf_counter()
            center = haar(frame) if m=='haar_local' else hog_center(detector, frame, m)
            ms = (time.perf_counter()-start)*1000
            stats[m].append((center, ms))
            row[m] = dict(center=center, ms=round(ms, 3))
        print(json.dumps(row), flush=True)
    if not stats['hog320']:
        raise RuntimeError('未收到图像')
    for m, values in stats.items():
        times = [ms for _, ms in values]
        p50, p95 = np.percentile(times, [50,95])
        print(json.dumps(dict(method=m, samples=len(values),
                              hits=sum(c is not None for c,_ in values),
                              p50_ms=round(float(p50),3), p95_ms=round(float(p95),3))))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seconds', type=float, default=12)
    args=parser.parse_args()
    if not 0 < args.seconds <= 60:
        parser.error('时长范围为 (0,60] 秒')
    import rospy
    import rospkg
    rospy.init_node('f01_same_frame',anonymous=True)
    xml=Path(rospkg.RosPack().get_path('ros_actions_node'))/'scripts/tracking/haarcascade_frontalface_alt2.xml'
    reader=HogReader('hog320')
    def frames():
        end=time.monotonic()+args.seconds
        while not rospy.is_shutdown() and time.monotonic()<end-0.1:
            start=time.monotonic()
            frame,stamp,_=reader.next_frame(start,start+1.)
            if not reader.fresh():
                raise RuntimeError('帧过期或 ROS 时钟不一致')
            yield frame,stamp
    try:
        compare(frames(),reader.detector,xml)
    finally:
        reader.close()
        rospy.signal_shutdown('F01 同帧比较结束')


if __name__=='__main__':
    main()
