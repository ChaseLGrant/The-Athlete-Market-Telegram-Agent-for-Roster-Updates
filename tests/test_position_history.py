"""Insider Plus 2.0 (staging): two-season roster retention, insert-only weekly history, position-class summary."""
from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import func, select

from app.collectors.base import RawRoster, RawRosterPlayer, RawStatRow, RawStats, SourceRecord


def _src(url, season):
    return SourceRecord(url=url, kind="roster", tier="A", fetched_at=datetime(2026, 12, 27, tzinfo=timezone.utc),
                        http_status=200, content_hash="x", title=None, publisher="T", season_label=season)


def _roster(season, names):
    return RawRoster(season_label=season, source=_src(f"https://x.edu/sports/womens-volleyball/roster/{season}", season),
                     players=[RawRosterPlayer(name=n, jersey=str(i), position_raw=pos, class_year_raw=cy)
                              for i, (n, pos, cy) in enumerate(names)])


def _team(db):
    from app.models import School, Team
    sch = School(slug="test-u", name="Test U", division="NCAA D3", conference="X", state="CA")
    db.add(sch)
    db.flush()
    t = Team(school_id=sch.id, sport="womens_volleyball", adapter="sidearm", base_url="https://x.edu",
             sport_path="womens-volleyball", active=True)
    db.add(t)
    db.flush()
    return t


def _entries_by_season(db, team):
    from app.models import RosterEntry, RosterSnapshot, Season
    return dict(db.execute(select(Season.label, func.count(RosterEntry.id))
                           .join(RosterSnapshot, RosterSnapshot.season_id == Season.id)
                           .join(RosterEntry, RosterEntry.snapshot_id == RosterSnapshot.id)
                           .where(RosterSnapshot.team_id == team.id).group_by(Season.label)).all())


def test_store_roster_keeps_current_and_previous_season(db):
    from app.pipeline.research import _store_source, store_roster
    t = _team(db)
    cur = _roster("2026", [("A One", "OH", "Sr."), ("B Two", "S", "Fr."), ("C New", "OH", "Fr.")])
    prev = _roster("2025", [("A One", "OH", "Jr."), ("B Gone", "MB", "Sr.")])
    old = _roster("2024", [("Z Old", "OH", "Sr.")])
    for r in (old, cur, prev):  # research order: current page first, then the stats-season roster
        store_roster(db, t, r, _store_source(db, t, r.source))
    db.flush()
    by = _entries_by_season(db, t)
    assert by.get("2026") == 3 and by.get("2025") == 2  # before the fix, 2026 was deleted when 2025 was saved
    # a newer copy of the same season replaces the older copy; seasons 2+ back are pruned
    store_roster(db, t, cur, _store_source(db, t, cur.source))
    db.flush()
    by = _entries_by_season(db, t)
    assert by.get("2026") == 3 and by.get("2025") == 2 and "2024" not in by


def test_snapshot_history_is_insert_only_and_summary_has_newcomers(db):
    from app.models import RosterPositionHistory
    from app.pipeline.history import snapshot_history, team_summary
    from app.pipeline.research import _store_source, store_roster
    t = _team(db)
    prev = _roster("2025", [("A One", "OH", "Jr."), ("B Gone", "MB", "Sr.")])
    cur = _roster("2026", [("A One", "OH", "Sr."), ("C New", "OH", "Fr.")])
    for r in (cur, prev):
        store_roster(db, t, r, _store_source(db, t, r.source))
    db.flush()
    d = team_summary(db, t)
    assert d["roster_season"] == "2026" and d["prev_roster_season"] == "2025"
    new = {p["name"]: p["newcomer"] for p in d["players"]}
    assert new == {"A One": False, "C New": True}
    assert d["observed_departed"] == 1
    c1 = snapshot_history(db, date(2026, 12, 28))
    rows1 = [(r.id, r.summary) for r in db.scalars(select(RosterPositionHistory))]
    c2 = snapshot_history(db, date(2026, 12, 31))  # same week
    rows2 = [(r.id, r.summary) for r in db.scalars(select(RosterPositionHistory))]
    assert c1["inserted"] == 1 and c2["inserted"] == 0 and rows1 == rows2
    c3 = snapshot_history(db, date(2027, 1, 4))  # next week adds a row, keeps the old one
    assert c3["inserted"] == 1
    assert db.scalar(select(func.count(RosterPositionHistory.id))) == 2


def test_position_class_summarize_usage_and_newcomers():
    from app.pipeline.position_class import summarize
    from app.sports.registry import get_sport
    mod = get_sport("womens_volleyball").module
    cur = _roster("2026", [("A One", "OH", "Sr."), ("C New", "OH", "Fr.")])
    prev = _roster("2025", [("A One", "OH", "Jr."), ("B Gone", "MB", "Sr.")])
    stats = RawStats(season_label="2025", source=_src("https://x.edu/stats/2025", "2025"),
                     tables={"overall": [RawStatRow(name="A One", jersey="0", site_player_id=None,
                                                    values={"SP": "80", "MS": "20", "K": "200"})]})
    s = summarize("womens_volleyball", mod, cur, stats, prev)
    a = next(p for p in s.players if p.name == "A One")
    c = next(p for p in s.players if p.name == "C New")
    assert a.newcomer is False and c.newcomer is True
    assert s.observed_departed == 1
    assert a.class_year == "SR" and a.group == "OH"
