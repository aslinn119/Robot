"""Call D's official protocol adapter, without replacing its decision policy."""
from functools import partial
from vendor_d.team_strategy import decide as team_decide, replay_profile
from vendor_d.configured_strategy import decide_for_c

class StrategyUnavailable(ValueError):
    pass

def decide(payload, game_id='00000000000000000000000000000000', finished_games=(), profile=None):
    # finished_games contain public snapshots only. The client freezes this at game start.
    openings, style = replay_profile(finished_games) if profile is None else profile
    try:
        legacy = partial(team_decide, previous_openings=openings, style=style)
        return decide_for_c(game_id, payload, legacy_decide=legacy)
    except ValueError as error:
        raise StrategyUnavailable(str(error)) from error
