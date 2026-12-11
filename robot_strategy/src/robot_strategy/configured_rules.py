"""猜牌规则 v1，以及裁判和策略共用的纯函数。"""
import hashlib
import json
from dataclasses import dataclass


NUMBERS = tuple(range(1, 11))
COMPARISONS = ("gt", "lt", "eq")
ROLES = {
    "player_hides": ("player", "robot"),
    "robot_hides": ("robot", "player"),
}
SUBMISSION = "single_confirmed"
TERMINATION = "settlement_or_exit"
VICTORY = "match_within_lie_budget"
MAX_QUESTIONS = 32


class RuleError(ValueError):
    """规则文档结构错误，或使用了当前引擎没有实现的原语。"""


@dataclass(frozen=True)
class Rules:
    mode: str
    max_questions: int
    max_lies: int
    question_types: tuple

    def __post_init__(self):
        if not isinstance(self.mode, str) or self.mode not in ROLES:
            raise RuleError("mode 必须是 player_hides 或 robot_hides")
        if type(self.max_questions) is not int or not 0 <= self.max_questions <= MAX_QUESTIONS:
            raise RuleError(f"max_questions 必须是 0～{MAX_QUESTIONS} 的整数")
        if type(self.max_lies) is not int or not 0 <= self.max_lies <= self.max_questions:
            raise RuleError("max_lies 必须是 0～max_questions 的整数")
        kinds = self.question_types
        if (type(kinds) not in (list, tuple) or not kinds
                or any(kind not in COMPARISONS for kind in kinds)
                or len(kinds) != len(set(kinds))):
            raise RuleError("question_types 必须是 gt、lt、eq 的非空无重复子集")
        object.__setattr__(self, "question_types", tuple(kind for kind in COMPARISONS if kind in kinds))

    @property
    def hider(self):
        return ROLES[self.mode][0]

    @property
    def guesser(self):
        return ROLES[self.mode][1]

    def document(self):
        return {
            "schema_version": 1,
            "mode": self.mode,
            "roles": {"hider": self.hider, "guesser": self.guesser},
            "candidate_range": {"min": NUMBERS[0], "max": NUMBERS[-1]},
            "max_questions": self.max_questions,
            "max_lies": self.max_lies,
            "question_types": list(self.question_types),
            "submission": SUBMISSION,
            "victory": VICTORY,
            "termination": TERMINATION,
        }

    @property
    def digest(self):
        payload = json.dumps(self.document(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    @property
    def questions(self):
        return tuple((kind, n) for kind in self.question_types for n in NUMBERS)

    @classmethod
    def from_document(cls, source):
        fields = set(original_rules("player_hides").document())
        if not isinstance(source, dict) or source.keys() != fields:
            if not isinstance(source, dict):
                raise RuleError("规则文档必须是 JSON 对象")
            missing = sorted(fields - source.keys())
            extra = sorted(map(str, source.keys() - fields))
            raise RuleError(f"规则字段不匹配，缺少 {missing}，未知 {extra}")
        if type(source["schema_version"]) is not int or source["schema_version"] != 1:
            raise RuleError("仅支持 schema_version=1")
        rules = cls(source["mode"], source["max_questions"], source["max_lies"], source["question_types"])
        if source["roles"] != {"hider": rules.hider, "guesser": rules.guesser}:
            raise RuleError("roles 与 mode 不一致")
        bounds = source["candidate_range"]
        if (not isinstance(bounds, dict) or set(bounds) != {"min", "max"}
                or not all(type(value) is int for value in bounds.values())
                or bounds != rules.document()["candidate_range"]):
            raise RuleError("candidate_range 在 v1 固定为整数 1～10")
        for name, value in (("submission", SUBMISSION), ("victory", VICTORY),
                            ("termination", TERMINATION)):
            if source[name] != value:
                raise RuleError(f"v1 的 {name} 仅支持 {value}")
        return rules


def original_rules(mode):
    return Rules(mode, 7, 1, COMPARISONS)


def is_number(value):
    return type(value) is int and value in NUMBERS


def truth(card, comparison, number):
    return {"gt": card > number, "lt": card < number, "eq": card == number}[comparison]


def initial_candidates():
    return tuple((number, 0) for number in NUMBERS)


def advance(state, comparison, number, answer, max_lies):
    possible = []
    for card, disagreements in state:
        used = disagreements + int(truth(card, comparison, number) != answer)
        if used <= max_lies:
            possible.append((card, used))
    return tuple(possible)


def candidates(rules, history):
    state = initial_candidates()
    for row in history:
        state = advance(state, row["comparison"], row["number"], row["answer"], rules.max_lies)
    return state
