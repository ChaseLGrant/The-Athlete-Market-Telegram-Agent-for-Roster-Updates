"""Men's and women's lacrosse: turnover measured by games played / started (field) and minutes (goalkeepers).

Added 2026-11-28 (sports expansion phase 2). Checked on real Sidearm pages (lemoynedolphins.com): the stats page has
"Individual Overall Scoring Statistics" (GP-GS, G, A, PTS, GB, CT, FO ...) and "Individual Overall Goalkeeping
Statistics" (GP-GS, MIN, GA, SV ...). Field players have no minutes on school sites, so their playing time is games
played and games started; goalkeepers use minutes.

Rosters publish Attack / Midfield / Defense / Goalkeeper, plus (men's) Long-Stick Midfielder, Short-Stick Defensive
Midfielder and Faceoff Specialist, and (women's) Draw Control specialists. Groups:

  A    attack
  M    midfield (short-stick defensive midfielders and women's draw specialists fold in here)
  D    defense (long-stick midfielders carry a long pole and fold in here)
  FO   faceoff specialist (men's only): usage = faceoffs taken, production = faceoffs won
  G    goalkeeper: usage = minutes in goal
"""
from __future__ import annotations

import re
from functools import partial
from types import SimpleNamespace

from app.sports.base import PositionGroupSpec as P
from app.sports.base import SignalWeights, SportModule
from app.sports.generic import positions as gpos
from app.sports.generic.analyzer import GroupMeasure, make_analyzer
from app.sports.generic.stats import games, get, minutes, num
from app.sports.generic.team_input import build_team_input

# min_volume = games played by the whole group last season (minutes for G, faceoffs taken for FO)
_FIELD = (
    P("A", "Attack", "field", target_depth=5, target_experienced=3, min_volume=45),
    P("M", "Midfield", "field", target_depth=8, target_experienced=4, min_volume=60),
    P("D", "Defense", "field", target_depth=6, target_experienced=3, min_volume=45),
)
_FO = P("FO", "Faceoff Specialist", "specialist", target_depth=2, target_experienced=1, min_volume=100)
_G = P("G", "Goalkeeper", "gk", target_depth=3, target_experienced=1, min_volume=300)
POSITIONS = _FIELD + (_FO, _G)            # men's
WOMENS_POSITIONS = _FIELD + (_G,)         # women's (no faceoff specialist)

TOKENS = {
    "A": "A", "AT": "A", "ATT": "A", "ATTACK": "A", "ATTACKER": "A",
    "M": "M", "MF": "M", "MID": "M", "MIDFIELD": "M", "MIDFIELDER": "M", "SSDM": "M", "DM": "M",
    "SHORTSTICKDEFENSIVEMIDFIELDER": "M", "SHORTSTICKDEFENSIVEMIDFIELD": "M", "DEFENSIVEMIDFIELDER": "M",
    "DEFENSIVEMIDFIELD": "M", "DEFENSEMIDFIELD": "M", "DEFENSEMIDFIELDER": "M", "SHORTSTICKDEFENSEMIDFIELD": "M",
    "SHORTSTICKDEFENSEMIDFIELDER": "M", "SSM": "M", "SHORTSTICKMIDFIELDER": "M", "DC": "M", "DRAW": "M", "DRAWCONTROL": "M", "DRAWSPECIALIST": "M",
    "D": "D", "DEF": "D", "DEFENSE": "D", "DEFENCE": "D", "DEFENDER": "D", "LSM": "D", "LONGSTICKMIDFIELDER": "D",
    "LONGSTICKMIDFIELD": "D", "LONGSTICKMID": "D", "POLE": "D",
    "FO": "FO", "FOGO": "FO", "FOS": "FO", "FACEOFF": "FO", "FACEOFFSPECIALIST": "FO", "FACEOFFS": "FO",
    "G": "G", "GK": "G", "GOALIE": "G", "GOALKEEPER": "G", "KEEPER": "G", "GOALTENDER": "G",
}
NOUNS = {"A": ("attackman", "attackmen"), "M": ("midfielder", "midfielders"), "D": ("defender", "defenders"),
         "FO": ("faceoff specialist", "faceoff specialists"), "G": ("goalkeeper", "goalkeepers")}
WOMENS_NOUNS = {**NOUNS, "A": ("attacker", "attackers")}
WEIGHTS = SignalWeights(turnover=0.10, usage_departing=0.35, production_departing=0.15, depth_gap=0.20,
                        experience_gap=0.20, incoming_penalty=0.15, transfer_penalty=0.0)
# most specific first: the goalkeeping table's caption also contains "individual overall"
STAT_CAPTIONS = {
    "goalkeeping": ("goalkeep", "goalie", "goaltend"),
    "field": ("individual overall scoring", "individual overall", "scoring statistics", "individual statistics"),
}


_FO_SLASH = re.compile(r"\bF\s*/\s*O\b", re.I)
_STICK = re.compile(r"\b(short|long)\s*-\s*stick", re.I)


def classify(raw, long=None, throws=None):
    # "F/O" is one position; "Short-Stick" / "Long-Stick" are one word (the tokenizer splits on hyphens)
    fix = (lambda t: _STICK.sub(r"\1stick", _FO_SLASH.sub("FO", t)) if t else t)
    return gpos.classify(TOKENS, fix(raw), fix(long))


def _wt(v: str | None) -> tuple[float | None, float | None]:
    """Faceoffs '112-205' -> (won 112, taken 205). Anything else -> (None, None)."""
    m = re.fullmatch(r"\s*(\d+)\s*-\s*(\d+)\s*", v or "")
    if not m:
        return None, None
    w, t = float(m.group(1)), float(m.group(2))
    return (w, t) if w <= t else (None, None)


def normalize(kind: str, values: dict) -> dict:
    gp, gs = games(values)
    d = {"gp": gp, "gs": gs}
    if kind == "goalkeeping":
        d.update(min=minutes(get(values, "MIN", "MINS", "MINUTES")), saves=num(get(values, "SV", "SAVES")),
                 ga=num(get(values, "GA")))
        return d
    g, a = num(get(values, "G", "GOALS")), num(get(values, "A", "AST", "ASSISTS"))
    pts = num(get(values, "PTS", "POINTS"))
    fo_w, fo_t = _wt(get(values, "FO", "FO W-T", "FACEOFFS", "FO-FOA"))
    d.update(g=g, a=a, pts=pts if pts is not None else (g + a if g is not None and a is not None else None),
             gb=num(get(values, "GB")), ct=num(get(values, "CT", "CTO")), dc=num(get(values, "DC", "DRAW")),
             fo_won=fo_w, fo_taken=fo_t)
    return d


def _f(st):
    return st.get("field") or {}


def _gk(st):
    return st.get("goalkeeping") or {}


def _sum2(a, b):
    return a + b if a is not None and b is not None else None


def _field_exp(st):
    return (_f(st).get("gp") or 0) >= 10 or (_f(st).get("gs") or 0) >= 5


def _field(production, label) -> GroupMeasure:
    return GroupMeasure(usage_label="games played", usage=lambda st: _f(st).get("gp"),
                        starts=lambda st: _f(st).get("gs"), production=production, production_label=label,
                        experienced=_field_exp)


MEASURES = {
    "A": _field(lambda st: _f(st).get("pts"), "points (goals + assists)"),
    "M": _field(lambda st: _f(st).get("pts"), "points (goals + assists)"),
    "D": _field(lambda st: _sum2(_f(st).get("gb"), _f(st).get("ct")), "ground balls + caused turnovers"),
    "FO": GroupMeasure(usage_label="faceoffs taken", usage=lambda st: _f(st).get("fo_taken"),
                       starts=None, production=lambda st: _f(st).get("fo_won"), production_label="faceoffs won",
                       experienced=lambda st: (_f(st).get("fo_taken") or 0) >= 60),
    "G": GroupMeasure(usage_label="minutes in goal", usage=lambda st: _gk(st).get("min"),
                      starts=lambda st: _gk(st).get("gs"), production=lambda st: _gk(st).get("saves"),
                      production_label="saves",
                      experienced=lambda st: (_gk(st).get("min") or 0) >= 300 or (_gk(st).get("gs") or 0) >= 5),
}

MODULE = SportModule(classify=classify, normalize_stats=normalize, nouns=NOUNS,
                     build_team_input=partial(build_team_input, classify=classify, normalize=normalize))
analyze_team = make_analyzer(lambda group: MEASURES[group])

# women's lacrosse: same pages and stats, no faceoff group (the draw is taken by midfielders)
WOMENS = SimpleNamespace(
    POSITIONS=WOMENS_POSITIONS, STAT_CAPTIONS=STAT_CAPTIONS, WEIGHTS=WEIGHTS, analyze_team=analyze_team,
    MODULE=SportModule(classify=classify, normalize_stats=normalize, nouns=WOMENS_NOUNS,
                       build_team_input=partial(build_team_input, classify=classify, normalize=normalize)),
)
