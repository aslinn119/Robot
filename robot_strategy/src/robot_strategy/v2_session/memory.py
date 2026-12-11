"""跨局玩家记忆存储：player_id 隔离、持久化、重启恢复、重复导入去重、按玩家清除。

只保存行为分析所需事实（对局结果/用谎轮次/提交时机/问答特征），**不保存局中秘密
（revealed_number 在 record 解析时已被丢弃）**。身份关联由 D 侧维护 player_id/session_id ↔ game_id
的映射（本组件只认 player_id + record）；C 公开记录无玩家标识，需由调用方在开局时绑定身份。
"""
import json
import os
import tempfile


def write_json(path, data):
    """先写临时文件，再替换目标；失败时保留原数据。"""
    directory = os.path.dirname(path)
    os.makedirs(directory, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.v2-', suffix='.tmp', dir=directory)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


class MemoryStore:
    def __init__(self, path):
        self.path = path  # 目录
        self._players = {}  # player_id -> {'nickname', 'records': [record dict], 'game_ids': set}
        self._load()

    def _file(self):
        return os.path.join(self.path, 'memory.json')

    def _load(self):
        f = self._file()
        if os.path.exists(f):
            with open(f, encoding='utf-8') as fh:
                data = json.load(fh)
            for pid, p in (data.get('players') or {}).items():
                p['game_ids'] = set(p.get('game_ids') or [])
            self._players = data.get('players') or {}

    def _save(self, players):
        payload = {'players': {pid: dict(nickname=p['nickname'], records=p['records'],
                                         game_ids=sorted(p['game_ids']))
                               for pid, p in players.items()}}
        write_json(self._file(), payload)
        self._players = players

    def import_record(self, player_id, record, nickname=None):
        """导入一条 record（dict）。同一 game_id 重复导入被去重，返回是否新导入。"""
        if not isinstance(record, dict) or not record.get('game_id'):
            return False
        gid = record['game_id']
        for owner, player in self._players.items():
            if gid in player['game_ids']:
                if owner != player_id:
                    raise ValueError('本局已属于另一个匿名会话')
                return False
        current = self._players.get(player_id, dict(nickname=player_id, records=[], game_ids=set()))
        player = dict(nickname=nickname or current['nickname'], records=current['records'] + [record],
                      game_ids=current['game_ids'] | {gid})
        self._save({**self._players, player_id: player})
        return True

    def clear_player(self, player_id):
        if player_id in self._players:
            remaining = dict(self._players)
            del remaining[player_id]
            self._save(remaining)
            return True
        return False

    def records(self, player_id):
        return list(self._players.get(player_id, {}).get('records', []))
