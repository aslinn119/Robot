"""供 A 在本机调用：模型加载一次，多次传入 WAV 和原始 listen 命令。"""
import io
import os
import time
from speech_contract import build_listen_result


class ASRSession:
    def __init__(self, model_path='D:/RobanASR/models/Qwen3-ASR-0.6B'):
        os.environ['HF_HUB_OFFLINE'] = '1'
        os.environ['TRANSFORMERS_OFFLINE'] = '1'
        import torch
        from qwen_asr import Qwen3ASRModel
        if not torch.cuda.is_available():
            raise RuntimeError('CUDA 不可用')
        self.model = Qwen3ASRModel.from_pretrained(
            model_path, dtype=torch.float16, device_map='cuda:0',
            attn_implementation='sdpa', max_inference_batch_size=1, max_new_tokens=64)

    def recognize(self, wav_bytes, command, deadline=None):
        """deadline 是 time.monotonic() 时钟的绝对截止时间；超时丢弃结果。

        推理不可立即中断。本函数不发送事件、不计次，调用方负责取消、去重及任务生命周期。
        """
        import numpy as np
        import soundfile as sf
        if command.get('command_type') != 'speech.listen' or command.get('target') != 'A':
            raise ValueError('只处理 A 的 speech.listen')
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError('任务已超时，不开始识别')
        samples, rate = sf.read(io.BytesIO(wav_bytes), dtype='float32')
        if samples.ndim != 1 or rate != 16000:
            raise ValueError('需要 16kHz 单声道 WAV')
        if not len(samples) or np.max(np.abs(samples)) < 1e-5:
            raise ValueError('空音频或接近静音，不生成答案')
        text = self.model.transcribe(audio=(samples, rate), language='Chinese')[0].text
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError('任务超时，丢弃本次转写')
        return build_listen_result(command, text)
