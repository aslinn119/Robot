# A 模块 · 异常语音回执窗口字段（可选修复）

现场有文本但无法识别其意图时，先核对 A 的实际运行版本。在最终提交确认窗口说「我再想想」或再说一次「最终提交六」，检查 `unsupported` 回执是否保留当前命令的 `pending_id`、`pending_version`。在玩家回答窗口，同类回执应保留 `question_id`。字段取自当前 `speech.listen` 的 payload，原始语句仍在 `utterance`。

这个问题在 12 月 5 日部署源码快照上可复现。C 在处理 `unsupported` 前核对窗口，漏字段时回 `409 STALE_INPUT`。V1 基线也能复现。已对团队仓库的 A 模块及 12 月 5 日部署源码的独立副本验证，修复后 C 接收两种窗口的两类负例，等待玩家重说，问数和当前待确认项保留。

## 可选补丁

修改位置为 `robot_speech/src/robot_speech/speech_commands.py` 的 `build_listen_result()`。它处理两类 `unsupported`，一类是解析器无法解析，另一类是解析成功但当前窗口不接受该意图。候选分支中附的是补丁文件，A 模块在候选树中的运行源码保持原版。

在 A 当前版本的独立检出中，若下面的复现仍失败，再请 A 审查并运行 `git apply --check <补丁路径>`。校验通过后可应用；如果目录或函数已变化，把同一窗口绑定逻辑移植到当前实现。保留现场已经在用的 A 版本和 ROS 配置。 [可选补丁](a-unsupported-window.patch)

## 本地复现

从含 `robot_speech/` 的检出根目录在 Bash 执行。命令仅调用语句解析和回执构造，不使用机器人。

```bash
PYTHONPATH=robot_speech/src python3 - <<'PY'
from robot_speech.speech_parser import parse
from robot_speech.speech_commands import build_listen_result

confirm = dict(allowed_intents=["confirm", "cancel"], pending_id="a" * 32,
               pending_version=1, question_id=None)
answer = dict(allowed_intents=["answer"], pending_id=None, pending_version=None,
              question_id="b" * 32)

for window in (confirm, answer):
    for text in ("我再想想", "最终提交六"):
        result = build_listen_result(parse(text), window, text)
        assert result["intent"] == "unsupported"
        assert result["utterance"] == text
        for key in ("pending_id", "pending_version", "question_id"):
            assert result[key] == window[key], (text, key)
PY
```

字段验证通过后，再做一次真实 A→C 的确认或回答窗口测试。C 应重提示，问题次数保持，新的有效回答或确认仍能推进。语音采集、TTS 完成信号以现场结果为准。
