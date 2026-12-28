"""Insider Plus 2.0 (Phase 1, staging 2026-12-27): position-by-class export and weekly history snapshots.

  export-position-class   every Phase 1 team's current roster by position group and class year, newcomers since
                          the previous season's roster, last season's playing time, sources and last-verified date.
                          Writes exports/position_class.json.gz. Reads only. Separate from opportunities.json.
  snapshot-history        one compact summary row per team and roster season for the week (Monday, UTC) into
                          roster_position_history. INSERT ONLY (ON CONFLICT DO NOTHING): rows are never updated or
                          deleted, so history accumulates. Needs the store_roster fix (two seasons kept).
"""
from __future__ import annotations

import gzip
import json
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (Player, PlayerStat, RosterEntry, RosterPositionHistory, RosterSnapshot, School, Season,
                        Source, Team)
from app.pipeline.position_class import DIAMOND, _diamond_usage, _usage_fns

PHASE1_SPORTS = ("football", "mens_soccer", "womens_soccer", "womens_volleyball", "baseball", "softball")
PHASE1_DIVISIONS = ("NCAA D1", "NCAA D2", "NCAA D3")


def _iso(d: datetime) -> str:
    d = d.astimezone(timezone.utc) if d.tzinfo else d.replace(tzinfo=timezone.utc)
    return f"{d.year:04d}-{d.month:02d}-{d.day:02d}T{d.hour:02d}:{d.minute:02d}:{d.second:02d}+00:00"


def week_start(d: date | None = None) -> date:
    d = d or datetime.now(timezone.utc).date()
    return d - timedelta(days=d.weekday())


def _rosters(s: Session, team_id: int) -> list[tuple[RosterSnapshot, Season, Source | None]]:
    """Newest snapshot WITH entries per season, newest season first."""
    rows = s.execute(
        select(RosterSnapshot, Season, Source)
        .join(Season, Season.id == RosterSnapshot.season_id)
        .outerjoin(Source, Source.id == RosterSnapshot.source_id)
        .where(RosterSnapshot.team_id == team_id,
               RosterSnapshot.id.in_(select(RosterEntry.snapshot_id).distinct()))
        .order_by(Season.start_year.desc(), RosterSnapshot.collected_at.desc())
    ).all()
    seen, out = set(), []
    for snap, season, src in rows:
        if season.start_year and season.id not in seen:
            seen.add(season.id)
            out.append((snap, season, src))
    return out


def team_summary(s: Session, team: Team) -> dict | None:
    rs = _rosters(s, team.id)
    if not rs:
        return None
    cur_snap, cur_season, cur_src = rs[0]
    prev = rs[1] if len(rs) > 1 and rs[1][1].start_year == cur_season.start_year - 1 else None
    entries = s.execute(select(RosterEntry, Player).join(Player, Player.id == RosterEntry.player_id)
                        .where(RosterEntry.snapshot_id == cur_snap.id)).all()
    prev_keys = None
    prev_group = {}
    if prev:
        pe = s.execute(select(RosterEntry, Player).join(Player, Player.id == RosterEntry.player_id)
                       .where(RosterEntry.snapshot_id == prev[0].id)).all()
        prev_keys = {p.id for _, p in pe}
        prev_group = {p.id: e.position_group for e, p in pe}
        departed_by: dict = defaultdict(int)
        cur_ids = {p.id for _, p in entries}
        for e, p in pe:
            if p.id not in cur_ids:
                departed_by[e.position_group or "?"] += 1
    # last season's stats: newest season with rows
    st_rows = s.execute(select(PlayerStat, Season).join(Season, Season.id == PlayerStat.season_id)
                        .where(PlayerStat.team_id == team.id)).all()
    stats_season = max((se.start_year for _, se in st_rows), default=None)
    stats_label = next((se.label for _, se in st_rows if se.start_year == stats_season), None)
    by_player: dict = defaultdict(dict)
    for ps, se in st_rows:
        if se.start_year == stats_season and ps.player_id:
            by_player[ps.player_id][ps.stat_type] = ps.stats or {}
    fns = None if team.sport in DIAMOND else _usage_fns(team.sport)
    players = []
    for e, p in entries:
        st = by_player.get(p.id) or {}
        g = prev_group.get(p.id) or e.position_group
        usage, exp = None, False
        if st:
            if fns is None:
                usage, exp = _diamond_usage(g, st)
            else:
                f = fns(g) if g else None
                if f:
                    usage, exp = f[0](st), bool(f[1](st))
        players.append({"name": p.full_name, "site_player_id": p.site_player_id, "jersey": e.jersey,
                        "position_raw": e.position_raw, "group": e.position_group, "group2": e.secondary_group,
                        "class_year": e.class_year or "UNKNOWN", "class_year_raw": e.class_year_raw,
                        "redshirt": e.redshirt, "previous_school": e.previous_school,
                        "newcomer": (p.id not in prev_keys) if prev_keys is not None else None,
                        "usage": usage, "experienced": exp})
    school: School = team.school
    return {
        "team_id": team.id, "sport": team.sport, "slug": school.slug, "name": school.name,
        "division": school.division, "conference": team.conference or school.conference, "state": school.state,
        "roster_season": cur_season.label, "prev_roster_season": prev[1].label if prev else None,
        "stats_season": stats_label, "roster_fetched_at": _iso(cur_snap.collected_at),
        "player_count": cur_snap.player_count,
        "observed_departed": sum(departed_by.values()) if prev else 0,
        "observed_departed_by_group": dict(departed_by) if prev else {},
        "source_urls": {"roster": cur_src.url if cur_src else None,
                        **({"previous_roster": prev[2].url} if prev and prev[2] else {})},
        "players": players,
    }


def compact(summary: dict) -> dict:
    groups: dict = defaultdict(lambda: defaultdict(lambda: [0, 0, 0.0]))
    for p in summary["players"]:
        c = groups[p.get("group") or "?"][p.get("class_year") or "UNKNOWN"]
        c[0] += 1
        c[1] += 1 if p.get("newcomer") else 0
        c[2] += float(p.get("usage") or 0)
    return {"players": len(summary["players"]),
            "positioned": sum(1 for p in summary["players"] if p.get("group")),
            "stats_season": summary.get("stats_season"),
            "groups": {g: {k: [v[0], v[1], round(v[2], 1)] for k, v in cs.items()} for g, cs in groups.items()}}


def phase1_teams(s: Session, sports=PHASE1_SPORTS) -> list[Team]:
    return list(s.scalars(select(Team).join(School, School.id == Team.school_id)
                          .where(Team.active.is_(True), Team.sport.in_(sports),
                                 School.division.in_(PHASE1_DIVISIONS))))


def export_position_class(s: Session, out: str, sports=PHASE1_SPORTS) -> int:
    teams = []
    for t in phase1_teams(s, sports):
        d = team_summary(s, t)
        if d:
            teams.append(d)
    doc = {"generated_at": _iso(datetime.now(timezone.utc)), "count": len(teams), "teams": teams}
    raw = json.dumps(doc, separators=(",", ":")).encode()
    with open(out, "wb") as fh:
        fh.write(gzip.compress(raw) if out.endswith(".gz") else raw)
    return len(teams)


def snapshot_history(s: Session, week: date | None = None, sports=PHASE1_SPORTS) -> dict:
    """Insert-only. Returns {"inserted": n, "already": n, "skipped": n}."""
    wk = week_start(week)
    counts = {"inserted": 0, "already": 0, "skipped": 0}
    have = {(r.team_id, r.roster_season) for r in s.scalars(
        select(RosterPositionHistory).where(RosterPositionHistory.week_start == wk))}
    for t in phase1_teams(s, sports):
        d = team_summary(s, t)
        if not d:
            counts["skipped"] += 1
            continue
        if (t.id, d["roster_season"]) in have:
            counts["already"] += 1
            continue
        s.add(RosterPositionHistory(
            week_start=wk, team_id=t.id, sport=t.sport, school_slug=d["slug"], roster_season=d["roster_season"],
            source_url=(d["source_urls"] or {}).get("roster"),
            roster_checked_at=datetime.fromisoformat(d["roster_fetched_at"]), player_count=len(d["players"]),
            summary=compact(d)))
        counts["inserted"] += 1
    s.flush()
    return counts
