"""离线检查本机 GPU、模型和录音样例；不连接机器人、不需要 API。"""
import os
from pathlib import Path
import sys
import time

os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['TRANSFORMERS_OFFLINE'] = '1'


def main():
    import torch
    import paramiko
    from qwen_asr import Qwen3ASRModel
    print('Python:', sys.executable, flush=True)
    if not torch.cuda.is_available():
        raise RuntimeError('CUDA 不可用')
    print('GPU:', torch.cuda.get_device_name(0), flush=True)
    root = Path('D:/RobanASR')
    for name in ('robot_bridge.py', 'record_ros_audio.py', 'qwen_yes_no.py', 'speech_contract.py'):
        if not (Path(__file__).resolve().parent / name).is_file():
            raise RuntimeError('缺少程序：' + name)
    model = Qwen3ASRModel.from_pretrained(
        os.environ.get('ROBAN_QWEN_MODEL', str(root / 'models' / 'Qwen3-ASR-0.6B')), dtype=torch.float16,
        device_map='cuda:0', attn_implementation='sdpa',
        max_inference_batch_size=1, max_new_tokens=64)
    sample = Path.home() / 'Downloads' / 'robot_answer.wav'
    if sample.exists():
        start = time.perf_counter()
        result = model.transcribe(audio=str(sample), language='Chinese')
        print('机器人历史录音转写：', repr(result[0].text))
        print('识别耗时：%.2f 秒' % (time.perf_counter() - start))
    else:
        print('未发现历史录音；模型加载通过，音频推理未检查。')
    print('本机检查通过。机器人网络、实时收音和裁判联调仍需现场检查。')


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print('检查失败：', exc)
        raise SystemExit(1)
