import io
import unittest
import wave
import shlex
from unittest.mock import Mock

from robot_bridge import remote_capture, validate_audio


def wav_bytes(seconds=4, rate=16000):
    target = io.BytesIO()
    with wave.open(target, 'wb') as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(b'\0\0' * int(seconds * rate))
    return target.getvalue()


class BridgeTests(unittest.TestCase):
    def test_expected_audio_and_truncation(self):
        audio = wav_bytes()
        self.assertEqual(validate_audio(audio, 4), audio)
        with self.assertRaises(ValueError):
            validate_audio(audio[:-32], 4)

    def test_wrong_rate_and_short_audio(self):
        for audio in (wav_bytes(rate=48000), wav_bytes(seconds=0.5)):
            with self.assertRaises(ValueError):
                validate_audio(audio, 4)

    def test_remote_failure_never_downloads_stale_audio(self):
        client, sftp = Mock(), Mock()
        output = Mock()
        output.__iter__ = Mock(return_value=iter([]))
        output.channel.recv_exit_status.return_value = 1
        client.exec_command.return_value = (None, output, io.BytesIO(b'ROS failed'))
        with self.assertRaises(RuntimeError):
            remote_capture(client, sftp, '/home/lemon/test', 4, 'http://127.0.0.1:11311')
        sftp.open.assert_not_called()
        self.assertEqual(sftp.remove.call_count, 2)

    def test_success_download_and_unique_round_names(self):
        client, sftp = Mock(), Mock()
        output = Mock()
        output.__iter__ = Mock(side_effect=lambda: iter(['RECORDING: test\n']))
        output.channel.recv_exit_status.return_value = 0
        client.exec_command.return_value = (None, output, io.BytesIO())
        sftp.open.side_effect = lambda *args: io.BytesIO(wav_bytes())
        for _ in range(2):
            self.assertEqual(remote_capture(client, sftp, '/home/lemon/test', 4,
                                           'http://127.0.0.1:11311'), wav_bytes())
        names = [call.args[0] for call in sftp.open.call_args_list]
        self.assertNotEqual(names[0], names[1])

    def test_ros_address_matches_robot(self):
        client, sftp = Mock(), Mock()
        output = Mock()
        output.__iter__ = Mock(return_value=iter([]))
        output.channel.recv_exit_status.return_value = 1
        client.exec_command.return_value = (None, output, io.BytesIO())
        with self.assertRaises(RuntimeError):
            remote_capture(client, sftp, '/home/lemon/test', 4,
                           'http://localhost:11311', ros_ip='192.0.2.10')
        command = shlex.split(client.exec_command.call_args.args[0])[2]
        self.assertIn('ROS_IP=192.0.2.10', command)
        self.assertIn('ROS_HOSTNAME=192.0.2.10', command)
        self.assertNotIn('ROS_IP=127.0.0.1', command)


if __name__ == '__main__':
    unittest.main()
