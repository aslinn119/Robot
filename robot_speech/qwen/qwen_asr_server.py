"""电脑本地 ASR 服务；仅监听回环地址，由 SSH 反向隧道访问。"""
import io
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['TRANSFORMERS_OFFLINE'] = '1'


def make_handler(model):
    gate = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, code, body):
            data = json.dumps(body, ensure_ascii=False).encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            try:
                self.wfile.write(data)
            except OSError:
                pass  # 机器人取消/超时后可能已关闭连接。

        def do_GET(self):
            self.reply(200 if self.path == '/health' else 404,
                       {'ready': True} if self.path == '/health' else {'error': 'NOT_FOUND'})

        def do_POST(self):
            if self.path != '/transcribe':
                self.reply(404, {'error': 'NOT_FOUND'})
                return
            if not gate.acquire(False):
                self.reply(503, {'error': 'BUSY'})
                return
            try:
                self.connection.settimeout(10)
                length = int(self.headers.get('Content-Length', '0'))
                request_id = self.headers.get('X-ASR-Request', '')
                if not 44 < length <= 512000 or len(request_id) != 32:
                    raise ValueError('invalid request')
                body = self.rfile.read(length)
                if len(body) != length:
                    raise ValueError('incomplete body')
                import numpy as np
                import soundfile as sf
                samples, rate = sf.read(io.BytesIO(body), dtype='float32')
                if rate != 16000 or samples.ndim != 1 or not 0.5 <= len(samples) / rate <= 15:
                    raise ValueError('invalid audio')
                text = '' if np.max(np.abs(samples)) < 1e-5 else model.transcribe(
                    audio=(samples, rate), language='Chinese')[0].text
                self.reply(200, {'request_id': request_id, 'text': text})
            except (ValueError, OSError):
                self.reply(400, {'error': 'INVALID_AUDIO'})
            except Exception:
                self.reply(500, {'error': 'ASR_FAILED'})
            finally:
                gate.release()
    return Handler


def main():
    import torch
    from qwen_asr import Qwen3ASRModel
    if not torch.cuda.is_available():
        raise RuntimeError('CUDA 不可用')
    print('正在加载电脑本地千问模型……', flush=True)
    model = Qwen3ASRModel.from_pretrained(
        os.environ.get('ROBAN_QWEN_MODEL', 'D:/RobanASR/models/Qwen3-ASR-0.6B'), dtype=torch.float16,
        device_map='cuda:0', attn_implementation='sdpa',
        max_inference_batch_size=1, max_new_tokens=64)
    # 预热，避免第一轮监听被首次推理耗时占用。
    import numpy as np
    model.transcribe(audio=(np.zeros(16000, dtype='float32'), 16000), language='Chinese')
    server = ThreadingHTTPServer(('127.0.0.1', 18781), make_handler(model))
    server.daemon_threads = True
    print('千问服务已就绪：127.0.0.1:18781。保持本窗口开启。', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
