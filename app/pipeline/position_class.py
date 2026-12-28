"""Recruiting Insider Plus 2.0 (Phase 1, STAGING): position-by-class summary of one team.

Pure, no I/O, no database. Input: the pages research already fetches (current roster, the stats-season roster when
it differs, the stats). Output: one record per current-roster player with the position group, listed class year,
redshirt label, whether they are new since the stats-season roster, and last season's playing time in the sport's
own usage measure (the same GroupMeasure the opportunity analyzers use). Players who were on the stats-season
roster but are no longer listed are counted as observed departures.

Nothing here projects anything. The projection (gone before a given arrival year, rating, confidence) lives in the
Insider Plus sender (ip2/projection.py), so it can be tested and switched separately from the engine.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from app.analysis.common import name_key
from app.collectors.base import RawRoster, RawStats
from app.sports.baseball.positions import classify_position, normalize_class_year, parse_bats_throws
from app.sports.baseball.stats import normalize_batting, normalize_pitching
from app.sports.baseball.team_input import _Index

DIAMOND = {"baseball", "softball"}
CLASS_INDEX = {"FR": 1, "SO": 2, "JR": 3, "SR": 4, "GR": 5}


@dataclass
class PCPlayer:
    name: str
    site_player_id: str | None
    jersey: str | None
    position_raw: str | None
    group: str | None              # primary position group (sport's codes)
    group2: str | None             # secondary group (two-way / hybrid listing)
    class_year: str                # FR/SO/JR/SR/GR/UNKNOWN, as listed
    class_year_raw: str | None
    redshirt: bool | None          # only when the roster says so
    previous_school: str | None = None
    newcomer: bool | None = None   # True = not on the stats-season roster; None = unknown (no older roster)
    usage: float | None = None     # last season, sport's usage measure for the player's group
    experienced: bool = False      # "significant experience" by the analyzers' thresholds
    stats: dict = field(default_factory=dict, repr=False)


def _usage_fns(sport: str):
    """group -> (usage fn, experienced fn) for usage-based sports; None for the diamond sports."""
    if sport in DIAMOND:
        return None
    from app.sports import football, soccer, volleyball

    if sport == "football":
        def fn(g):
            m = football.MEASURES.get(g)
            if m is None:
                return None
            gp = football._gp  # noqa: SLF001 - same helper the analyzer uses
            usage = m.usage if g != "OL" else (lambda st: gp(st))
            return usage, m.experienced
        return fn
    if sport in ("mens_soccer", "womens_soccer"):
        return lambda g: ((soccer.GK.usage, soccer.GK.experienced) if g == "GK"
                          else (soccer.FIELD.usage, soccer.FIELD.experienced))
    if sport == "womens_volleyball":
        def vfn(g):
            try:
                m = volleyball._measure(g)  # noqa: SLF001
            except KeyError:
                return None
            return m.usage, m.experienced
        return vfn
    raise KeyError(f"position_class: sport {sport!r} not in Phase 1")


def _diamond_usage(group: str | None, st: dict) -> tuple[float | None, bool]:
    """Hitters: plate appearances. Pitchers: outs recorded. Experienced: 60+ PA or 45+ outs (15 IP)."""
    if group in ("RHP", "LHP", "P"):
        outs = (st.get("pitching") or {}).get("outs")
        return outs, (outs or 0) >= 45
    pa = (st.get("batting") or {}).get("pa")
    return pa, (pa or 0) >= 60


def _classify(sport: str, module, rp) -> tuple[str | None, str | None]:
    if sport in DIAMOND:
        _, throws = parse_bats_throws(rp.bats_throws)
        pos = classify_position(rp.position_raw, throws)
        if pos.primary is None and rp.position_long:
            pos = classify_position(rp.position_long, throws)
        second = pos.pitcher_group if pos.is_two_way and pos.primary != pos.pitcher_group else None
        return pos.primary, second
    pos = module.classify(rp.position_raw, rp.position_long, None)
    return pos.primary, pos.secondary


def _normalize(sport: str, module, kind: str, values: dict) -> dict:
    if sport in DIAMOND:
        if kind == "batting":
            return normalize_batting(values)
        if kind == "pitching":
            return normalize_pitching(values)
        return {}
    return module.normalize_stats(kind, values)


@dataclass
class TeamSummary:
    roster_season: str | None
    stats_season: str | None
    prev_roster_season: str | None
    players: list[PCPlayer]
    observed_departed: int             # on the stats-season roster, not on the current one
    observed_departed_by_group: dict
    stats_rows_total: int
    stats_rows_matched: int
    source_urls: dict

    def to_dict(self) -> dict:
        d = asdict(self)
        for p in d["players"]:
            p.pop("stats", None)
        return d


def summarize(sport: str, module, current: RawRoster, stats: RawStats | None,
              stats_season_roster: RawRoster | None = None) -> TeamSummary:
    cur = []
    for rp in current.players:
        g1, g2 = _classify(sport, module, rp)
        cy, rs = normalize_class_year(rp.class_year_raw)
        cur.append(PCPlayer(rp.name, rp.site_player_id, rp.jersey, rp.position_raw, g1, g2, cy, rp.class_year_raw,
                            rs, rp.previous_school))
    base_raw = stats_season_roster.players if stats_season_roster is not None else None
    base = []
    if base_raw is not None:
        for rp in base_raw:
            g1, g2 = _classify(sport, module, rp)
            cy, rs = normalize_class_year(rp.class_year_raw)
            base.append(PCPlayer(rp.name, rp.site_player_id, rp.jersey, rp.position_raw, g1, g2, cy,
                                 rp.class_year_raw, rs, rp.previous_school))
    stat_target = base if base_raw is not None else cur
    idx = _Index(stat_target)  # type: ignore[arg-type] - same name/site_player_id/jersey attributes

    total = matched = 0
    if stats is not None:
        for kind, rows in stats.tables.items():
            for row in rows:
                total += 1
                p, _ = idx.find(row.name, row.site_player_id, row.jersey)
                if p is None:
                    continue
                matched += 1
                p.stats[kind] = _normalize(sport, module, kind, row.values)

    departed, departed_by = 0, {}
    if base_raw is not None:
        cidx = _Index(cur)  # type: ignore[arg-type]
        seen = set()
        for bp in base:
            cp, _ = cidx.find(bp.name, bp.site_player_id, bp.jersey)
            if cp is None:
                departed += 1
                departed_by[bp.group or "?"] = departed_by.get(bp.group or "?", 0) + 1
                continue
            seen.add(id(cp))
            cp.stats = bp.stats
            # usage is measured where they played last season
            cp.usage_group = bp.group  # type: ignore[attr-defined]
        for cp in cur:
            cp.newcomer = id(cp) not in seen

    fns = _usage_fns(sport)
    for p in cur:
        g = getattr(p, "usage_group", None) or p.group
        if not p.stats:
            continue
        if fns is None:
            p.usage, p.experienced = _diamond_usage(g, p.stats)
        else:
            f = fns(g) if g else None
            if f:
                u, e = f
                p.usage, p.experienced = u(p.stats), bool(e(p.stats))
    return TeamSummary(
        roster_season=current.season_label, stats_season=stats.season_label if stats else None,
        prev_roster_season=stats_season_roster.season_label if stats_season_roster is not None else None,
        players=cur, observed_departed=departed, observed_departed_by_group=departed_by,
        stats_rows_total=total, stats_rows_matched=matched,
        source_urls={"roster": current.source.url, **({"stats": stats.source.url} if stats else {}),
                     **({"previous_roster": stats_season_roster.source.url} if stats_season_roster else {})},
    )


def key_of(name: str) -> str:
    return name_key(name)
