"""独立千问语音识别验证；不连接裁判，不自动提交答案。"""
import argparse
import base64
import io
import os
import unicodedata
import wave
from pathlib import Path


def parse_answer(text):
    normalized = ''.join(
        c for c in text.strip()
        if not c.isspace() and not unicodedata.category(c).startswith('P')
    )
    if normalized in {'是', '是的', '对', '对的', '肯定', '我的回答是肯定的'}:
        return True
    if normalized in {'不是', '不是的', '不对', '否', '否定', '我的回答是否定的'}:
        return False
    return None


def record_wav(seconds=4, device=None):
    import sounddevice as sd

    # 固定时长录音，不用 VAD 过滤短词；打开设备后再提示用户说话。
    rate = 16000
    with sd.RawInputStream(samplerate=rate, channels=1, dtype='int16',
                           device=device) as stream:
        print(f'正在录音，现在请说“是”或“不是”（{seconds} 秒）。', flush=True)
        pcm, overflowed = stream.read(int(seconds * rate))
    if overflowed:
        raise RuntimeError('录音缓冲溢出，请关闭占用资源的程序后重试。')
    output = io.BytesIO()
    with wave.open(output, 'wb') as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(bytes(pcm))
    return output.getvalue()


def transcribe_wav(audio):
    from openai import OpenAI

    key = os.environ.get('DASHSCOPE_API_KEY')
    base_url = os.environ.get('QWEN_ASR_BASE_URL')
    if not key or not base_url:
        raise RuntimeError('请先设置 DASHSCOPE_API_KEY 和 QWEN_ASR_BASE_URL。')
    with wave.open(io.BytesIO(audio), 'rb') as wav:
        if wav.getnframes() == 0:
            raise ValueError('音频为空。')
        if wav.getcomptype() != 'NONE':
            raise ValueError('请使用未压缩的 PCM WAV 文件。')
    uri = 'data:audio/wav;base64,' + base64.b64encode(audio).decode('ascii')
    with OpenAI(api_key=key, base_url=base_url, timeout=20, max_retries=0) as client:
        response = client.chat.completions.create(
            model=os.environ.get('QWEN_ASR_MODEL', 'qwen3-asr-flash'),
            messages=[{'role': 'user', 'content': [
                {'type': 'input_audio', 'input_audio': {'data': uri}}
            ]}],
            stream=False,
            extra_body={'asr_options': {'language': 'zh', 'enable_itn': False}},
        )
    return response.choices[0].message.content or ''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--list-devices', action='store_true')
    parser.add_argument('--device', type=int, help='录音设备编号')
    parser.add_argument('--seconds', type=float, default=4)
    parser.add_argument('--wav', type=Path, help='识别已有 WAV，跳过电脑录音')
    parser.add_argument('--save-wav', type=Path, help='可选：保存本次录音用于回放')
    args = parser.parse_args()
    if args.list_devices:
        import sounddevice as sd
        print(sd.query_devices())
        return
    if not 1 <= args.seconds <= 15:
        parser.error('--seconds 必须在 1～15 之间')
    if not os.environ.get('DASHSCOPE_API_KEY') or not os.environ.get('QWEN_ASR_BASE_URL'):
        parser.error('请先按 README 设置 API Key 和接口地址。')
    try:
        if args.wav:
            audio = args.wav.read_bytes()
        else:
            input('等机器人播报结束，按回车准备录音；看到“正在录音”再说话。')
            audio = record_wav(args.seconds, args.device)
        if args.save_wav:
            args.save_wav.write_bytes(audio)
        print('正在发送给千问识别……', flush=True)
        text = transcribe_wav(audio)
        print('原始识别文本：', repr(text))
        answer = parse_answer(text)
        if answer is None:
            print('结果：未识别到明确答案，请重试；不计入游戏。')
        else:
            print('待确认答案：', '是（true）' if answer else '不是（false）')
            print('这里只展示结果；接入游戏后，由裁判完成确认和提交。')
    except KeyboardInterrupt:
        print('\n已取消；不计入游戏。')
    except Exception as exc:
        # 不输出 SDK 错误正文，避免在日志中带出密钥或请求音频。
        print(f'失败（{type(exc).__name__}）；不计入游戏。')
        print('检查麦克风、网络，以及 API Key、接口地域和模型权限是否对应。')
        raise SystemExit(1)


if __name__ == '__main__':
    main()
