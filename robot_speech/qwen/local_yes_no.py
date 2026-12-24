"""本地千问识别；加载一次模型，循环录音，不调用云端 API。"""
import argparse
import io
import os
from pathlib import Path
import time

os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['TRANSFORMERS_OFFLINE'] = '1'
from qwen_yes_no import parse_answer, record_wav


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', default='D:/RobanASR/models/Qwen3-ASR-0.6B')
    parser.add_argument('--device', type=int, help='麦克风编号')
    parser.add_argument('--list-devices', action='store_true')
    parser.add_argument('--wav', type=Path, help='识别已有 WAV 文件')
    args = parser.parse_args()
    if args.list_devices:
        import sounddevice as sd
        print(sd.query_devices())
        return
    if not Path(args.model, 'config.json').is_file():
        parser.error('未找到本地模型，请先运行安装脚本。')
    import numpy as np
    import soundfile as sf
    import torch
    from qwen_asr import Qwen3ASRModel
    if not torch.cuda.is_available():
        parser.error('CUDA 不可用，请检查 GPU 版 PyTorch 安装。')
    print('正在加载本地模型，首次启动需稍等……', flush=True)
    model = Qwen3ASRModel.from_pretrained(
        args.model, dtype=torch.float16, device_map='cuda:0',
        attn_implementation='sdpa', max_inference_batch_size=1, max_new_tokens=64,
    )
    print('模型已就绪，识别期间无需互联网。', flush=True)
    while True:
        if args.wav:
            audio = args.wav.read_bytes()
        else:
            if input('回车开始；输入 q 回车退出：').strip().lower() == 'q':
                break
            audio = record_wav(device=args.device)
        samples, rate = sf.read(io.BytesIO(audio), dtype='float32')
        if samples.ndim > 1:
            samples = samples.mean(axis=1)
        if not len(samples):
            raise ValueError('录音为空')
        # 仅拒绝数字静音；实际背景噪声仍需人工确认答案。
        if np.max(np.abs(samples)) < 1e-5:
            print('录音接近静音，请检查麦克风；不提交答案。')
        else:
            start = time.perf_counter()
            results = model.transcribe(audio=(samples, rate), language='Chinese')
            text = results[0].text
            answer = parse_answer(text)
            print(f'原始文本：{text!r}；识别耗时：{time.perf_counter()-start:.2f} 秒')
            print('未识别到明确答案，请重试。' if answer is None else
                  ('待确认：是（true）' if answer else '待确认：不是（false）'))
            print('本程序不向游戏自动提交答案。')
        if args.wav:
            break


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('\n已退出。')
