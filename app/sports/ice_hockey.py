"""Men's and women's ice hockey: turnover measured by games played (skaters) and minutes (goaltenders).

Added 2026-11-28 (sports expansion phase 2). Checked on real Sidearm pages (hurstathletics.com): the stats page has
"Individual Overall Skaters Statistics" and "Individual Overall Goaltenders Statistics" with grouped headers
("Shots G", "Shots A", "Shots PTS", "Penalties MIN"; "Goals GA", "Saves SV"). Columns are read by their final name,
EXCEPT minutes: on the skaters table "MIN" is penalty minutes, so skaters' playing time is games played (school
sites don't publish ice time) and only the goaltenders table's MIN is read.

Rosters publish F (or C / LW / RW / W) / D / G.
"""
from __future__ import annotations

import re
from functools import partial

from app.sports.base import PositionGroupSpec as P
from app.sports.base import SignalWeights, SportModule
from app.sports.generic import positions as gpos
from app.sports.generic.analyzer import GroupMeasure, make_analyzer
from app.sports.generic.stats import minutes, num, pair
from app.sports.generic.team_input import build_team_input

# min_volume = games played by the whole group last season (minutes for G)
POSITIONS = (
    P("F", "Forward", "skater", target_depth=14, target_experienced=8, min_volume=200),
    P("D", "Defense", "skater", target_depth=8, target_experienced=4, min_volume=100),
    P("G", "Goaltender", "gk", target_depth=3, target_experienced=1, min_volume=600),
)
TOKENS = {
    "F": "F", "FWD": "F", "FORWARD": "F", "C": "F", "CENTER": "F", "CENTRE": "F", "LW": "F", "RW": "F", "W": "F",
    "WING": "F", "WINGER": "F", "LEFTWING": "F", "RIGHTWING": "F",
    "D": "D", "DEF": "D", "DEFENSE": "D", "DEFENCE": "D", "DEFENSEMAN": "D", "DEFENCEMAN": "D", "DEFENDER": "D",
    "G": "G", "GK": "G", "GOALIE": "G", "GOALTENDER": "G", "GOALKEEPER": "G", "NETMINDER": "G",
}
NOUNS = {"F": ("forward", "forwards"), "D": ("defender", "defenders"), "G": ("goaltender", "goaltenders")}
WEIGHTS = SignalWeights(turnover=0.10, usage_departing=0.35, production_departing=0.15, depth_gap=0.20,
                        experience_gap=0.20, incoming_penalty=0.15, transfer_penalty=0.0)
# most specific first: "individual overall goaltenders" also contains "individual overall"
STAT_CAPTIONS = {
    "goalie": ("goaltend", "goalie", "goalkeep"),
    "skaters": ("individual overall skaters", "skaters", "individual overall", "individual statistics"),
}


def classify(raw, long=None, throws=None):
    return gpos.classify(TOKENS, raw, long)


def _norm(values: dict) -> dict[str, str]:
    return {re.sub(r"\s+", " ", k.strip().upper()): v for k, v in values.items()}


def _col(values: dict, *names: str) -> str | None:
    """Exact column name first, then a grouped column whose last word matches ('Shots PTS' -> PTS)."""
    norm = _norm(values)
    for n in names:
        if n in norm:
            return norm[n]
    for n in names:
        for k, v in norm.items():
            if k.split(" ")[-1] == n and not k.startswith("PENALT"):
                return v
    return None


def normalize(kind: str, values: dict) -> dict:
    gp_gs = _col(values, "GP-GS")
    gp, gs = pair(gp_gs) if gp_gs else (num(_col(values, "GP")), num(_col(values, "GS")))
    if kind == "goalie":
        return {"gp": gp, "gs": gs, "min": minutes(_norm(values).get("MIN")),
                "saves": num(_col(values, "SV", "SAVES")), "ga": num(_col(values, "GA"))}
    g, a = num(_col(values, "G", "GOALS")), num(_col(values, "A", "AST", "ASSISTS"))
    pts = num(_col(values, "PTS", "POINTS"))
    return {"gp": gp, "gs": gs, "g": g, "a": a,
            "pts": pts if pts is not None else (g + a if g is not None and a is not None else None)}


def _s(st):
    return st.get("skaters") or {}


def _g(st):
    return st.get("goalie") or {}


SKATER = GroupMeasure(
    usage_label="games played", usage=lambda st: _s(st).get("gp"), starts=None,
    production=lambda st: _s(st).get("pts"), production_label="points (goals + assists)",
    experienced=lambda st: (_s(st).get("gp") or 0) >= 15,
)
GOALIE = GroupMeasure(
    usage_label="minutes in goal", usage=lambda st: _g(st).get("min"), starts=lambda st: _g(st).get("gs"),
    production=lambda st: _g(st).get("saves"), production_label="saves",
    experienced=lambda st: (_g(st).get("min") or 0) >= 600 or (_g(st).get("gs") or 0) >= 10,
)

MODULE = SportModule(classify=classify, normalize_stats=normalize, nouns=NOUNS,
                     build_team_input=partial(build_team_input, classify=classify, normalize=normalize))
analyze_team = make_analyzer(lambda group: GOALIE if group == "G" else SKATER)
