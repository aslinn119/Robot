#!/usr/bin/env python3
"""在机器人 ROS Noetic 环境运行；只订阅，不修改已有节点。

WAV 格式是待核验假设：16kHz / mono / signed 16-bit little endian。
同时保留原始 .raw，以便核验格式后重新封装。
"""
import argparse
import os
from pathlib import Path
import threading
import time
import wave


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', default='robot_answer.wav')
    parser.add_argument('--seconds', type=float, default=4)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 15:
        parser.error('seconds must be between 1 and 15')
    output = Path(args.output).expanduser()
    raw = output.with_suffix('.raw')
    if output.exists() or raw.exists():
        parser.error('Output exists. Choose another --output filename.')

    import rospy
    from std_msgs.msg import UInt8MultiArray
    rospy.init_node('qwen_audio_capture_test', anonymous=True, disable_signals=True)
    print('DIAG: ROS_MASTER_URI=' + os.environ.get('ROS_MASTER_URI', ''), flush=True)
    print('DIAG: ROS_IP=' + os.environ.get('ROS_IP', '') +
          ' ROS_HOSTNAME=' + os.environ.get('ROS_HOSTNAME', ''), flush=True)
    print('DIAG: node_uri=' + str(rospy.get_node_uri()), flush=True)
    chunks = []
    lock = threading.Lock()
    first = threading.Event()
    started = [None]
    errors = []

    def callback(msg):
        now = time.monotonic()
        with lock:
            if msg.layout.data_offset:
                errors.append('Non-zero data_offset; format needs inspection.')
                first.set()
                return
            if not msg.data:
                return
            if started[0] is None:
                started[0] = now
            if now - started[0] < args.seconds:
                chunks.append(bytes(msg.data))
            first.set()

    subscriber = rospy.Subscriber('/audio/stream', UInt8MultiArray, callback,
                                  queue_size=100, tcp_nodelay=True)
    try:
        print('Waiting for /audio/stream (8 seconds maximum)...', flush=True)
        if not first.wait(8):
            print('DIAG: publisher_connections=' + str(subscriber.get_num_connections()), flush=True)
            raise RuntimeError('No audio messages received.')
        with lock:
            if errors:
                raise RuntimeError(errors[0])
            deadline = started[0] + args.seconds
        print('RECORDING: say your answer now.', flush=True)
        while time.monotonic() < deadline and not rospy.is_shutdown():
            time.sleep(0.02)
        if rospy.is_shutdown():
            raise RuntimeError('ROS shut down during recording.')
        subscriber.unregister()
        with lock:
            if errors:
                raise RuntimeError(errors[0])
            data = b''.join(chunks)
        if not data:
            raise RuntimeError('Empty audio.')
        with raw.open('xb') as f:
            f.write(data)
        if len(data) % 2:
            raise RuntimeError('Odd byte count; raw saved, WAV format needs inspection.')
        with output.open('xb') as f:
            with wave.open(f, 'wb') as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(16000)
                wav.writeframes(data)
        ratio = len(data) / (args.seconds * 32000)
        print('WAV:', output.resolve())
        print('RAW:', raw.resolve())
        print('Bytes:', len(data))
        print('Bytes/second: %.0f (expected about 32000 for the trial format)' %
              (len(data) / args.seconds))
        print('WAV duration under trial format: %.2f seconds' % (len(data) / 32000))
        if not 0.85 <= ratio <= 1.15:
            print('WARNING: byte rate differs. Do not assume the WAV format is correct.')
        print('Trial format: 16000 Hz / mono / 16-bit. Verify by playback.')
    finally:
        subscriber.unregister()
        rospy.signal_shutdown('capture finished')


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('\nCancelled.')
    except Exception as exc:
        print('FAILED:', exc)
        raise SystemExit(1)
