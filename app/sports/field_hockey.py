"""Field hockey (women's): turnover measured by games played / started (field) and minutes (goalkeepers).

Added 2026-11-28 (sports expansion phase 2). Checked on real Sidearm pages (shipraiders.com): the stats page has
"Individual Overall Offensive Statistics" (GP, GS, G, A, PTS, SH, DS ...) and "Individual Overall Goalkeeping
Statistics" (GP, GS, MIN, GA, SV ...). Field players have no minutes on most school sites, so their playing time
is games played and started.

Rosters publish Forward / Midfield / Defense (Back) / Goalkeeper.
"""
from __future__ import annotations

from functools import partial

from app.sports.base import PositionGroupSpec as P
from app.sports.base import SignalWeights, SportModule
from app.sports.generic import positions as gpos
from app.sports.generic.analyzer import GroupMeasure, make_analyzer
from app.sports.generic.stats import games, get, minutes, num
from app.sports.generic.team_input import build_team_input

# min_volume = games played by the whole group last season (minutes for GK)
POSITIONS = (
    P("F", "Forward", "field", target_depth=6, target_experienced=3, min_volume=45),
    P("M", "Midfield", "field", target_depth=7, target_experienced=3, min_volume=50),
    P("D", "Defense", "field", target_depth=6, target_experienced=3, min_volume=45),
    P("GK", "Goalkeeper", "gk", target_depth=3, target_experienced=1, min_volume=400),
)
TOKENS = {
    "F": "F", "FW": "F", "FWD": "F", "FORWARD": "F", "A": "F", "ATTACK": "F", "STRIKER": "F", "WING": "F",
    "M": "M", "MF": "M", "MID": "M", "MIDFIELD": "M", "MIDFIELDER": "M", "LINK": "M", "L": "M",
    "D": "D", "DEF": "D", "DEFENSE": "D", "DEFENCE": "D", "DEFENDER": "D", "B": "D", "BACK": "D", "BK": "D",
    "SWEEPER": "D", "FULLBACK": "D",
    "GK": "GK", "G": "GK", "GOALIE": "GK", "GOALKEEPER": "GK", "KEEPER": "GK",
}
NOUNS = {"F": ("forward", "forwards"), "M": ("midfielder", "midfielders"), "D": ("defender", "defenders"),
         "GK": ("goalkeeper", "goalkeepers")}
WEIGHTS = SignalWeights(turnover=0.10, usage_departing=0.35, production_departing=0.10, depth_gap=0.25,
                        experience_gap=0.20, incoming_penalty=0.15, transfer_penalty=0.0)
STAT_CAPTIONS = {
    "goalkeeping": ("goalkeep", "goalie"),
    "field": ("individual overall offensive", "individual overall", "field players", "individual statistics"),
}


def classify(raw, long=None, throws=None):
    return gpos.classify(TOKENS, raw, long)


def normalize(kind: str, values: dict) -> dict:
    gp, gs = games(values)
    d = {"gp": gp, "gs": gs, "min": minutes(get(values, "MIN", "MINS", "MINUTES"))}
    if kind == "goalkeeping":
        d.update(saves=num(get(values, "SV", "SAVES")), ga=num(get(values, "GA")))
    else:
        g, a = num(get(values, "G", "GOALS")), num(get(values, "A", "AST", "ASSISTS"))
        pts = num(get(values, "PTS", "POINTS"))
        d.update(g=g, a=a, pts=pts if pts is not None else (2 * g + a if g is not None and a is not None else None),
                 ds=num(get(values, "DS", "DSV")))
    return d


def _gk(st):
    return st.get("goalkeeping") or {}


def _f(st):
    return st.get("field") or {}


GK = GroupMeasure(
    usage_label="minutes in goal", usage=lambda st: _gk(st).get("min"), starts=lambda st: _gk(st).get("gs"),
    production=lambda st: _gk(st).get("saves"), production_label="saves",
    experienced=lambda st: (_gk(st).get("min") or 0) >= 400 or (_gk(st).get("gs") or 0) >= 5,
)
FIELD = GroupMeasure(
    usage_label="games played", usage=lambda st: _f(st).get("gp"), starts=lambda st: _f(st).get("gs"),
    production=lambda st: _f(st).get("pts"), production_label="points (2 × goals + assists)",
    experienced=lambda st: (_f(st).get("gp") or 0) >= 10 or (_f(st).get("gs") or 0) >= 6,
)

MODULE = SportModule(classify=classify, normalize_stats=normalize, nouns=NOUNS,
                     build_team_input=partial(build_team_input, classify=classify, normalize=normalize))
analyze_team = make_analyzer(lambda group: GK if group == "GK" else FIELD)
