"""电脑端：通过 SSH 录制机器人音频、SFTP 取回、GPU 本地识别。"""
import argparse
import getpass
import io
import os
from pathlib import Path
import shlex
import uuid
import wave

os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['TRANSFORMERS_OFFLINE'] = '1'
from qwen_yes_no import parse_answer


def validate_audio(audio, seconds):
    with wave.open(io.BytesIO(audio), 'rb') as wav:
        if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (16000, 1, 2):
            raise ValueError('机器人音频格式不符，期望 16kHz、单声道、16 位。')
        frames = wav.getnframes()
        data = wav.readframes(frames)
        if len(data) != frames * 2 or not 0.85 <= frames / (seconds * 16000) <= 1.15:
            raise ValueError('音频不完整或字节速率异常，本轮不识别。')
    return audio


def remote_capture(client, sftp, directory, seconds, master, ros_ip=None):
    name = 'answer_' + uuid.uuid4().hex
    output = directory + '/' + name + '.wav'
    raw = directory + '/' + name + '.raw'
    setup = '/home/lemon/robot_ros_application/catkin_ws/devel/setup.bash'
    script = (
        'source /opt/ros/noetic/setup.bash || exit 1; '
        f'if [ -f {shlex.quote(setup)} ]; then source {shlex.quote(setup)} || exit 1; fi; '
        f'export ROS_MASTER_URI={shlex.quote(master)}; ' +
        (f'export ROS_IP={shlex.quote(ros_ip)}; export ROS_HOSTNAME={shlex.quote(ros_ip)}; '
         if ros_ip else '') +
        f'python3 -u {shlex.quote(directory + "/record_ros_audio.py")} '
        f'--seconds {seconds} --output {shlex.quote(output)}'
    )
    stdout = None
    try:
        _, stdout, stderr = client.exec_command('bash -lc ' + shlex.quote(script), timeout=20)
        stdout.channel.settimeout(20)
        for line in stdout:
            line = line.strip()
            if line.startswith('RECORDING:'):
                print('机器人正在录音，现在请对机器人说“是”或“不是”！', flush=True)
            elif line.startswith(('FAILED:', 'DIAG:', 'Waiting for')):
                print(line, flush=True)
        if stdout.channel.recv_exit_status() != 0:
            detail = stderr.read().decode('utf-8', errors='replace')[-1500:]
            raise RuntimeError('机器人录音失败：' + detail)
        print('录音完成，正在自动取回……', flush=True)
        with sftp.open(output, 'rb') as f:
            audio = f.read(1024 * 1024)
        return validate_audio(audio, seconds)
    finally:
        if stdout is not None:
            stdout.channel.close()
        for path in (output, raw):
            try:
                sftp.remove(path)
            except OSError:
                pass


def connect(host, user):
    import paramiko
    client = paramiko.SSHClient()
    client.load_system_host_keys()
    known_hosts = Path.home() / '.ssh' / 'known_hosts'
    if known_hosts.exists():
        client.load_host_keys(str(known_hosts))
    # 沿用之前 ssh/scp 已确认的主机密钥；不自动接受陌生密钥。
    client.set_missing_host_key_policy(paramiko.RejectPolicy())
    try:
        client.connect(host, username=user, timeout=8, banner_timeout=10,
                       auth_timeout=15, allow_agent=True, look_for_keys=True)
    except paramiko.AuthenticationException:
        client.close()
        password = getpass.getpass('请输入机器人 SSH 密码（输入不显示，仅本次使用）：')
        client.connect(host, username=user, password=password, timeout=8,
                       banner_timeout=10, auth_timeout=15,
                       allow_agent=False, look_for_keys=False)
        del password
    transport = client.get_transport()
    transport.set_keepalive(20)
    return client


def run(args):
    print(f'正在连接机器人 {args.user}@{args.host}……', flush=True)
    client = connect(args.host, args.user)
    sftp = client.open_sftp()
    directory = sftp.normalize('.') + '/.roban_asr_' + uuid.uuid4().hex
    sftp.mkdir(directory)
    remote_script = directory + '/record_ros_audio.py'
    try:
        sftp.put(str(Path(__file__).with_name('record_ros_audio.py')), remote_script)
        if args.check_audio:
            print('仅检查机器人收音，暂不加载千问模型。', flush=True)
            remote_capture(client, sftp, directory, args.seconds, args.ros_master,
                           ros_ip=args.ros_ip or args.host)
            print('机器人录音和自动传输检查通过。')
            return
        print('已连接，录音脚本已自动上传。正在加载本地模型……', flush=True)
        import numpy as np
        import soundfile as sf
        import torch
        from qwen_asr import Qwen3ASRModel
        if not torch.cuda.is_available():
            raise RuntimeError('GPU 不可用，请检查本地 PyTorch。')
        model = Qwen3ASRModel.from_pretrained(
            args.model, dtype=torch.float16, device_map='cuda:0',
            attn_implementation='sdpa', max_inference_batch_size=1, max_new_tokens=64,
        )
        print('就绪：使用机器人麦克风，本地识别。', flush=True)
        while True:
            if input('回车开始一轮；输入 q 回车退出：').strip().lower() == 'q':
                break
            try:
                print('正在开启机器人录音，请等“正在录音”提示后再说话。', flush=True)
                audio = remote_capture(client, sftp, directory, args.seconds, args.ros_master,
                                       ros_ip=args.ros_ip or args.host)
                samples, rate = sf.read(io.BytesIO(audio), dtype='float32')
                if np.max(np.abs(samples)) < 1e-5:
                    print('录音接近静音，请重试；不提交答案。')
                    continue
                result = model.transcribe(audio=(samples, rate), language='Chinese')
                text = result[0].text
                answer = parse_answer(text)
                print('原始识别文本：', repr(text))
                print('未识别到明确答案，请重试。' if answer is None else
                      ('待确认：是（true）' if answer else '待确认：不是（false）'))
                print('音频已自动取回；本程序尚未向裁判提交答案。')
            except (OSError, ValueError, RuntimeError, EOFError) as exc:
                print(f'本轮失败：{exc}；不提交答案。')
                if not client.get_transport() or not client.get_transport().is_active():
                    raise RuntimeError('SSH 连接已断开，请重新启动。')
    finally:
        try:
            sftp.remove(remote_script)
            sftp.rmdir(directory)
        except OSError:
            pass
        sftp.close()
        client.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', required=True)
    parser.add_argument('--user', default='lemon')
    parser.add_argument('--model', default='D:/RobanASR/models/Qwen3-ASR-0.6B')
    parser.add_argument('--seconds', type=float, default=4)
    parser.add_argument('--ros-master', default='http://localhost:11311')
    parser.add_argument('--ros-ip', help='机器人 ROS 通信地址，默认使用机器人 SSH 地址')
    parser.add_argument('--check-audio', action='store_true', help='只检查收音和传输，不加载模型')
    args = parser.parse_args()
    if not 1 <= args.seconds <= 15:
        parser.error('--seconds 必须在 1～15 之间')
    try:
        run(args)
    except KeyboardInterrupt:
        print('\n已退出；本轮不提交答案。')
    except Exception as exc:
        print(f'启动或连接失败：{exc}')
        print('请确认电脑能 SSH 到机器人，并保持机器人原有 ROS 语音程序运行。')
        print('若提示主机密钥未登记，先在 PowerShell 用 ssh 登录并核对主机指纹。')
        raise SystemExit(1)


if __name__ == '__main__':
    main()
