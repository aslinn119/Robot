"""Robot A ROS PCM input. No changes required on the Qwen server."""
import http.client
import io
import json
import os
import traceback
from pathlib import Path
import queue
import struct
import threading
import time
import uuid
import wave

RECORD_SECONDS = 7
PCM_RATE = 16000 * 2


_DIAGNOSTIC_LOCK = threading.Lock()


def asr_port():
    port = int(os.environ.get('ROBAN_ASR_PORT', '18781'))
    if not 1 <= port <= 65535:
        raise ValueError('ROBAN_ASR_PORT 必须在1到65535之间')
    return port


def valid_pcm_length(length, seconds=RECORD_SECONDS):
    expected = seconds * PCM_RATE
    return length > 0 and length % 2 == 0 and expected * 0.85 <= length <= expected * 1.15


class SpeechEndpoint:
    """20ms PCM 帧，至少60ms有效声音，随后600ms安静则结束。"""
    def __init__(self, threshold=300):
        self.threshold = threshold
        self.buffer = bytearray()
        self.voiced_run = 0
        self.quiet_run = 0
        self.speech_started = False

    def feed(self, pcm):
        self.buffer.extend(pcm)
        while len(self.buffer) >= 640:
            frame = bytes(self.buffer[:640])
            del self.buffer[:640]
            energy = sum(v * v for (v,) in struct.iter_unpack('<h', frame))
            voiced = energy >= self.threshold * self.threshold * 320
            if voiced:
                self.voiced_run += 1
                self.quiet_run = 0
                if self.voiced_run >= 3:
                    self.speech_started = True
            else:
                self.voiced_run = 0
                if self.speech_started:
                    self.quiet_run += 1
                    if self.quiet_run >= 30:
                        return True
        return False


class QwenRosInput:
    drain_before_listen = True

    def _diagnose(self, event, state, **details):
        record = dict(event=event, wall_time=time.strftime('%Y-%m-%dT%H:%M:%S'),
                      window_id=state.get('key'), **details)
        # 只记录技术元数据及traceback，不记录PCM、请求体、转写文字或请求头。
        line = json.dumps(record, ensure_ascii=False)
        path = Path.home() / '.ros/robot_speech/qwen-input-diagnostics.jsonl'
        try:
            with _DIAGNOSTIC_LOCK:
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open('a', encoding='utf-8') as stream:
                    stream.write(line + '\n')
        except OSError:
            print('[千问诊断] 本地诊断文件写入失败；请保存终端输出。', flush=True)
        print('[千问诊断] ' + line, flush=True)

    @property
    def device_degraded(self):
        return bool(self._degraded and self._thread and self._thread.is_alive())

    @device_degraded.setter
    def device_degraded(self, value):
        self._degraded = bool(value)

    def __init__(self, log=None):
        import rospy
        from std_msgs.msg import UInt8MultiArray
        from robot_speech import Utterance, WindowAttribution
        from robot_speech.ports import InputError
        self._port = asr_port()
        self._input_error = InputError
        self._utterance = Utterance
        self._capture = WindowAttribution.CAPTURE
        self._lock = threading.Lock()
        self._queue = queue.Queue()
        self._thread = None
        self._active = None
        self._last_pcm = None
        self.device_degraded = False
        self._sub = rospy.Subscriber('/audio/stream', UInt8MultiArray,
                                     self._audio, queue_size=100, tcp_nodelay=True)
        conn = http.client.HTTPConnection('127.0.0.1', self._port, timeout=3)
        try:
            conn.request('GET', '/health')
            response = conn.getresponse()
            if response.status != 200 or json.loads(response.read()).get('ready') is not True:
                raise RuntimeError('千问服务未就绪')
        finally:
            conn.close()

    def _diag(self, state, event, **fields):
        # 只记录统计信息，不记录录音、识别文本、HTTP 正文或令牌。
        try:
            print(time.strftime('%H:%M:%S'), '[QwenROS]', state['key'][:10],
                  event, ' '.join('%s=%s' % pair for pair in fields.items()), flush=True)
        except (OSError, ValueError, UnicodeError):
            pass

    def _audio(self, msg):
        now = time.monotonic()
        with self._lock:
            offset = msg.layout.data_offset
            if not offset and len(msg.data):
                self._last_pcm = now
            state = self._active
            if (state is None or state['closed'] or state['stop'].is_set()
                    or not state['start'] <= now < state['end']):
                return
            if offset:
                state['error'] = 'PCM_LAYOUT_OFFSET'
                state['closed'] = True
                state['done'].set()
                return
            data = bytes(msg.data)
            if not data:
                return
            if state['first'] is None:
                state['first'] = now
            else:
                state['gap'] = max(state['gap'], now - state['last'])
            state['last'] = now
            state['chunks'].append(data)
            if state['vad'].feed(data):
                state['closed'] = True
                state['done'].set()

    def drain(self):
        count = 0
        while True:
            try:
                self._queue.get_nowait()
                count += 1
            except queue.Empty:
                return count

    def start_listening(self, timeout=2.0):
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                self.device_degraded = True
                print('[QwenROS] PREVIOUS_WORKER_BUSY', flush=True)
                return False
            self.drain()
            threshold = int(os.environ.get('ROBAN_VAD_RMS', '300'))
            if not 1 <= threshold <= 32767:
                raise ValueError('ROBAN_VAD_RMS 必须在1到32767之间')
            now = time.monotonic()
            state = dict(key=uuid.uuid4().hex, start=now, end=now + RECORD_SECONDS,
                         stop=threading.Event(), done=threading.Event(), closed=False,
                         first=None, last=None, gap=0.0,
                         vad=SpeechEndpoint(threshold), chunks=[], error=None)
            age = -1 if self._last_pcm is None else round(1000 * (now - self._last_pcm))
            self._active = state
            self.device_degraded = False
            self._thread = threading.Thread(target=self._recognize, args=(state,), daemon=True)
            self._thread.start()
        self._diag(state, 'LISTEN', connections=self._sub.get_num_connections(), prior_pcm_ms=age)
        print('[千问] 请说话：最长等待7秒，说完停顿约0.6秒后开始识别。', flush=True)
        return True

    def _recognize(self, state):
        phase = 'PCM'
        fault = None
        try:
            state['done'].wait(max(0.0, state['end'] - time.monotonic()))
            with self._lock:
                state['closed'] = True
                if state['stop'].is_set():
                    return
                data = b''.join(state['chunks'])
                # VAD 提前结束时，按实际关窗帧计时，不计入后台线程唤醒延迟。
                # 超时时使用完整窗口，不能用末帧时刻掩盖尾部断流。
                end = state['last'] if state['done'].is_set() and not state['error'] else state['end']
            elapsed = end - state['start']
            expected = elapsed * PCM_RATE
            first = state['first']
            fault = state['error']
            if not fault:
                if not data:
                    fault = 'PCM_EMPTY'
                elif len(data) % 2:
                    fault = 'PCM_ODD_BYTES'
                elif not valid_pcm_length(len(data), elapsed):
                    fault = 'PCM_RATE_INVALID'
            self._diag(state, fault or 'PCM_OK', connections=self._sub.get_num_connections(),
                       first_ms=-1 if first is None else round((first-state['start'])*1000),
                       max_gap_ms=round(state['gap']*1000),
                       tail_ms=-1 if first is None else round((end-state['last'])*1000),
                       packets=len(state['chunks']), bytes=len(data), expected=round(expected),
                       voiced=state['vad'].speech_started, early=state['done'].is_set())
            if fault:
                raise RuntimeError(fault)
            if state['stop'].is_set():
                return
            if not state['vad'].speech_started:
                self._diag(state, 'NO_SPEECH')
                self._publish(state, '')
                return
            phase = 'WAV'
            print('[千问] 收音结束，正在识别……', flush=True)
            output = io.BytesIO()
            with wave.open(output, 'wb') as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(16000)
                wav.writeframes(data)
            if state['stop'].is_set():
                return
            phase = 'HTTP'
            started = time.monotonic()
            conn = http.client.HTTPConnection('127.0.0.1', self._port, timeout=8)
            try:
                conn.request('POST', '/transcribe', body=output.getvalue(), headers={
                    'Content-Type': 'audio/wav', 'X-ASR-Request': state['key']})
                response = conn.getresponse()
                if response.status != 200:
                    fault = 'ASR_HTTP_%s' % response.status
                    raise RuntimeError(fault)
                raw = response.read(65537)
                phase = 'REPLY'
                if len(raw) > 65536:
                    fault = 'ASR_REPLY_TOO_LARGE'
                    raise RuntimeError(fault)
                result = json.loads(raw)
                if not isinstance(result, dict) or result.get('request_id') != state['key']:
                    fault = 'ASR_REPLY_ID_INVALID'
                    raise RuntimeError(fault)
                if not isinstance(result.get('text'), str):
                    fault = 'ASR_REPLY_TEXT_INVALID'
                    raise RuntimeError(fault)
            finally:
                conn.close()
            self._diag(state, 'ASR_OK', http_ms=round((time.monotonic()-started)*1000),
                       empty=not bool(result['text']))
            self._publish(state, result['text'])
        except Exception as exc:
            code = fault or (phase + '_' + type(exc).__name__)
            stage = {'PCM': 'capture', 'HTTP': 'http_request'}.get(phase, phase.lower())
            detail = code + (' bytes=%d' % len(data) if phase == 'PCM' and fault else '')
            self._diagnose('FAILED', state, stage=stage, detail=detail,
                           traceback=''.join(traceback.format_tb(exc.__traceback__)))
            self._publish(state, self._input_error('千问收音/识别失败：' + detail))

    def _publish(self, state, result):
        with self._lock:
            if self._active is state and not state['stop'].is_set():
                self._queue.put((state, result))

    def poll(self, timeout=0.3):
        try:
            state, result = self._queue.get(timeout=timeout)
        except queue.Empty:
            return None
        with self._lock:
            if self._active is not state or state['stop'].is_set():
                return None
        if isinstance(result, Exception):
            raise result
        return self._utterance(text=result, window_key=state['key'],
                               window_source=self._capture, captured_at=state['start'])

    def stop_listening(self, timeout=2.0):
        with self._lock:
            state = self._active
            thread = self._thread
            if state:
                state['stop'].set()
                state['done'].set()
            self._active = None
        if thread is not None:
            thread.join(min(timeout, 0.1))
        with self._lock:
            busy = bool(thread and thread.is_alive())
            if thread is self._thread:
                self.device_degraded = busy
        if busy and state:
            self._diag(state, 'STOP_PENDING')
        return not busy
