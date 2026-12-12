"""由 C 操作员在玩家确认后，通过 HTTP 创建一局可配置猜牌。"""
import argparse
import json
import os
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from vendor_d.configured_rules import Rules
from vendor_d.configured_strategy import policy_name


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('JSON 规则中有重复字段：' + key)
        result[key] = value
    return result


def main():
    instance_id = uuid4().hex
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--server', required=True, help='候选 C 地址')
    parser.add_argument('--rule', required=True, type=Path, help='已与玩家核对的规则 JSON')
    parser.add_argument('--runtime-mode', choices=('mock', 'robot'), default='mock')
    parser.add_argument('--idempotency-key', help='重试同次开局时使用原请求 ID')
    parser.add_argument('--yes', action='store_true', help='操作员已代表玩家确认，直接提交')
    args = parser.parse_args()
    token = os.environ.get('ROBAN_TOKEN_C')
    if not token:
        parser.error('请在当前终端设置候选 C 的 ROBAN_TOKEN_C')
    try:
        source = json.loads(args.rule.read_text(encoding='utf-8-sig'), object_pairs_hook=unique_fields)
        rules = Rules.from_document(source)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(dict(rules=rules.document(), rule_hash=rules.digest, strategy_policy=policy_name(rules)),
                     ensure_ascii=False, indent=2))
    if not args.yes:
        try:
            accepted = input('玩家确认以上规则后输入 yes 开局：').strip().lower() == 'yes'
        except (EOFError, KeyboardInterrupt):
            accepted = False
        if not accepted:
            print('开局已取消。')
            return 0
    key = args.idempotency_key or uuid4().hex
    print('开局请求 ID：' + key)
    payload = dict(protocol_version='1.0', mode=rules.mode, runtime_mode=args.runtime_mode,
                   rules=rules.document())
    request = Request(args.server.rstrip('/') + '/api/v1/games', json.dumps(payload).encode('utf-8'),
                      {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json; charset=utf-8',
                       'X-Roban-Instance': instance_id,
                       'Idempotency-Key': key})
    try:
        with urlopen(request, timeout=5) as response:
            print(json.dumps(json.load(response), ensure_ascii=False, indent=2))
    except HTTPError as error:
        print('C 拒绝开局：' + str(error.code) + ' ' + error.read().decode('utf-8'), file=sys.stderr)
        return 1
    except (URLError, OSError) as error:
        print('尚未收到 C 开局回执，可保留请求 ID 后重试：' + str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
