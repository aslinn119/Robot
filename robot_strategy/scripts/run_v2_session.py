#!/usr/bin/env python3
"""操作员辅助 V2 会话：使用真实 C/D 服务和正式设备任务。"""
import argparse
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from robot_strategy.configured_rules import COMPARISONS, Rules
from robot_strategy.team_agent import RefereeClient, RefereeError
from robot_strategy.v2_session.operator import SessionOperator
from robot_strategy.v2_session.rules_dialog import RuleDialog


def choose_rules(operator, args):
    role = input('藏牌方 [1 机器人 / 2 玩家 / 回车返回] > ').strip()
    if role not in ('1', '2'):
        return None
    mode = 'robot_hides' if role == '1' else 'player_hides'
    if args.voice_rules:
        return RuleDialog(operator.client).negotiate('robot_hides' if role == '1' else 'player_hides')
    questions = int(input('提问次数（0～32，默认 7）> ').strip() or '7')
    lies = int(input('谎言额度（默认 1，零问时默认 0）> ').strip() or str(min(1, questions)))
    return Rules(mode, questions, lies, COMPARISONS)


def confirm(rules):
    role = '机器人藏牌' if rules.mode == 'robot_hides' else '玩家藏牌'
    print('拟开局 %s，%d 问 %d 谎。' % (role, rules.max_questions, rules.max_lies))
    return input('请先征得玩家同意，再输入 yes 确认开局 > ').strip().lower() == 'yes'


def start_confirmed(operator, rules):
    """只在 C 明确拒绝且执行器仍在收尾时重新提交开局。"""
    deadline = time.monotonic() + 6
    while True:
        try:
            return operator.start(rules)
        except RefereeError as error:
            if error.code not in ('MODULE_NOT_READY', 'EXECUTOR_NOT_IDLE') or time.monotonic() >= deadline:
                raise
            time.sleep(0.25)


def play(operator, rules, args):
    if operator.round:
        game_id = operator.resume_start()
    elif rules is not None and (args.voice_rules or confirm(rules)):
        game_id = start_confirmed(operator, rules)
    else:
        return
    while True:
        print('C 已创建对局 %s。局内交互由原有模块执行。' % game_id)
        phase = None
        while True:
            state = operator.state()
            if state['phase'] == 'finished':
                break
            if state['phase'] == 'paused' and phase != 'paused':
                print('C 已暂停，请通过 C 工作台处理或结束当前局。')
            phase = state['phase']
            time.sleep(0.4)
        review = operator.collect(details=args.details)
        print(review.summary + '。', review.result.get('reason_code', ''))
        for line in review.observations + review.memory_observations:
            print(line)
        if review.details:
            print(review.details)
        if review.recommendation and review.recommendation['changed']:
            print(review.recommendation['text'])
        playback = None
        if not args.display_only:
            try:
                playback = operator.speak(review, voice_next=args.voice_next)
            except RefereeError as error:
                playback = error.code
            if playback != 'succeeded':
                print('已保留终端复盘，播报状态 %s。' % playback)
        if args.voice_next and playback == 'succeeded' and review.recommendation:
            print('请玩家在播报后回答「确认」或「取消」。')
            try:
                voice = operator.voice_decision(review)
            except RefereeError:
                voice = None
            if voice is True:
                game_id = start_confirmed(operator, operator.next_rules(review, accept=True))
                continue
            if voice is False:
                print('玩家选择暂不继续。')
                return
            else:
                print('没有收到有效的语音确认。请由操作员询问玩家。')
        choice = input('[1 接受推荐 / 2 沿用原规则 / 3 重配规则或角色 / 回车返回] > ').strip()
        if choice in ('1', '2'):
            rules = operator.next_rules(review, accept=choice == '1')
        elif choice == '3':
            rules = choose_rules(operator, args)
        else:
            return
        if rules is None or (not (choice == '3' and args.voice_rules) and not confirm(rules)):
            return
        game_id = start_confirmed(operator, rules)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--server', default='http://127.0.0.1:8780')
    parser.add_argument('--runtime-mode', choices=('mock', 'robot'), default='mock')
    parser.add_argument('--state-dir', type=Path, default=Path('runtime/v2-session'),
                        help='操作端的匿名记忆和策略日志目录')
    parser.add_argument('--display-only', action='store_true', help='在终端展示复盘，无需 A 播报')
    parser.add_argument('--voice-rules', action='store_true', help='机器人播报并收音协商两项规则，确认后才开局')
    parser.add_argument('--voice-next', action='store_true', help='播报建议后可由 A 语音确认下一局')
    parser.add_argument('--details', action='store_true', help='在终端展开完整推理复盘')
    args = parser.parse_args()
    if args.voice_next and args.display_only:
        parser.error('--voice-next 需要启用复盘播报')
    token = os.environ.get('ROBAN_TOKEN_C')
    if not token or any(not 33 <= ord(char) <= 126 for char in token):
        parser.error('请加载 C 操作员令牌 ROBAN_TOKEN_C')
    try:
        operator = SessionOperator(RefereeClient(args.server, token), args.state_dir, args.runtime_mode)
        while True:
            try:
                if operator.round:
                    choice = input('[1 继续上次对局 / 回车退出] > ').strip()
                    if choice != '1':
                        return 0
                    play(operator, None, args)
                    continue
                choice = input('[1 开局 / 2 换匿名玩家 / 3 清空当前记忆 / 回车退出] > ').strip()
                if choice == '1':
                    play(operator, choose_rules(operator, args), args)
                elif choice == '2':
                    operator.change_player()
                elif choice == '3':
                    if input('清空当前匿名玩家的本地记忆？输入 yes > ').strip().lower() == 'yes':
                        operator.change_player(clear=True)
                elif not choice:
                    return 0
            except (RefereeError, OSError, ValueError) as error:
                print('候选操作暂未完成：%s。请核对 C 工作台和模块状态。' % error)
    except (KeyboardInterrupt, EOFError):
        print('操作端已退出。进行中的对局可通过 C 工作台处理。')
        return 0
    except (RefereeError, ValueError, OSError, KeyError) as error:
        print('无法启动增强会话：%s。可以使用 C 工作台或基础配置脚本。' % error, file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
