"""A 模块复用：转写文字 -> TEAM_INTERFACE 6.2 result；不提交 HTTP 事件。"""
from qwen_yes_no import parse_answer


def build_listen_result(command, text):
    if command.get('target') != 'A' or command.get('command_type') != 'speech.listen':
        raise ValueError('只接收发给 A 的 speech.listen 命令')
    if not text.strip():
        raise ValueError('无识别文本，应按失败处理，不生成默认答案')
    payload = command['payload']
    allowed = payload['allowed_intents']
    result = dict(intent='unsupported', comparison=None, number=None, answer=None,
                  pending_id=None, pending_version=None, question_id=None,
                  utterance=text[:160], parser='rule', reason='unsupported')
    answer = parse_answer(text)
    # 确认与游戏答案不能在同一窗口竞争解释。
    if 'answer' in allowed and ('confirm' in allowed or 'cancel' in allowed):
        result['reason'] = 'ambiguous'
        return result
    intent = None
    if answer is not None:
        if 'answer' in allowed:
            if not payload.get('question_id'):
                raise ValueError('answer 窗口缺少 question_id')
            intent = 'answer'
            result['answer'] = answer
            result['question_id'] = payload['question_id']
        elif answer and 'confirm' in allowed:
            intent = 'confirm'
        elif not answer and 'cancel' in allowed:
            intent = 'cancel'
    controls = {'确认': 'confirm', '取消': 'cancel', '暂停': 'pause',
                '继续': 'resume', '退出': 'exit', '重播': 'repeat_last', '帮助': 'help'}
    candidate = controls.get(text.strip().rstrip('。！!，,？?'))
    if intent is None and candidate in allowed:
        intent = candidate
    if intent in ('confirm', 'cancel'):
        if not payload.get('pending_id') or payload.get('pending_version') is None:
            raise ValueError('确认窗口缺少 pending 绑定')
        for key in ('pending_id', 'pending_version', 'question_id'):
            result[key] = payload.get(key)
    if intent:
        result.update(intent=intent, reason=None)
    return result
