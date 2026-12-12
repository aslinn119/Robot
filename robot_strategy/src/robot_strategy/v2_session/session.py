# -*- coding: utf-8 -*-
"""匿名会话、正常局画像和显式记忆表达。"""
from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

from .express import compose_expressions
from .features import profile_for_strategy
from .memory import MemoryStore, write_json
from .report_adapter import to_record

NORMAL_OUTCOMES = ("guesser_win", "hider_win")  # 正常胜负局；invalid/exited/interrupted 等为异常局


def is_normal_record(record):
    """是否正常胜负局（可作为玩家实力/画像样本）；异常局、注入局、超额说谎局返回 False。"""
    # 旧版已存的正式胜负记录没有 verified 字段。
    return (isinstance(record, dict) and record.get("outcome") in NORMAL_OUTCOMES
            and record.get("verified", True) is True)


class PlayerSession:
    """从正式报告导入记录，并按当前匿名会话维护有效历史。"""

    def __init__(self, mem_dir):
        self.mem_dir = Path(mem_dir)
        self.store = MemoryStore(str(self.mem_dir))

    def records(self, player_id):
        return self.store.records(player_id)

    def normal_records(self, player_id):
        """仅正常胜负局（用于画像/S3/动态难度，排除异常局/注入局）。"""
        return [r for r in self.records(player_id) if is_normal_record(r)]

    def normal_profile(self, player_id):
        """基于正常局计算的画像（策略选择与动态难度用，不把异常局算作胜负样本）。"""
        return profile_for_strategy(player_id, self.normal_records(player_id))

    def finish_game(self, player_id, adapted):
        """把正式终局报告转成行为记录；异常局留档但不参与画像。"""
        rec = to_record(adapted)
        if rec is None:
            return False
        return self.store.import_record(player_id, rec)

    def expressions(self, player_id, trigger):
        # 表达基于正常局画像（异常局不进胜负/用谎习惯/趋势统计）
        profile = self.normal_profile(player_id)
        return compose_expressions(player_id, profile, trigger, "你")

    # ---- 匿名会话管理 ----
    def _current_file(self):
        return self.mem_dir / "current.json"

    def current_id(self):
        """当前会话 id：读取 sidecar，默认「anonymous」（首次自动创建会话）。"""
        f = self._current_file()
        if not f.exists():
            return self.new_anonymous()
        pid = json.loads(f.read_text(encoding="utf-8")).get("player_id")
        if not isinstance(pid, str) or not pid.startswith("anon-"):
            raise ValueError("匿名会话记录格式无效")
        return pid

    def set_current(self, player_id):
        write_json(self._current_file(), {"player_id": player_id})

    def new_anonymous(self):
        """建立新的匿名会话（旧数据保留），返回新会话 id 并设为当前。"""
        pid = "anon-" + uuid4().hex
        self.set_current(pid)
        return pid

    def clear(self, player_id):
        self.store.clear_player(player_id)
