"""2026-12-21 Insider Plus roster quality: read the current-season roster when the default /roster page is older,
and export the full team roster size per season."""
from datetime import date

from app.collectors.base import RawRoster, RawRosterPlayer, SourceRecord, SourceUnavailable, TeamRef
from app.pipeline.research import newer_season_roster
from app.sports.seasons import current_roster_year

REF = TeamRef("baseball", "southern-virginia-university", "Southern Virginia University",
              "https://knightathletics.com", "baseball")


def _roster(label, n):
    src = SourceRecord(url=f"https://x/roster/{label}", kind="roster", tier="A", fetched_at=None, http_status=200, content_hash=None)
    return RawRoster(season_label=label, players=[RawRosterPlayer(name=f"P{i}") for i in range(n)], source=src)


class FakeAdapter:
    def __init__(self, pages):
        self.pages, self.asked = pages, []

    def fetch_roster(self, team, season=None):
        self.asked.append(season)
        if season not in self.pages:
            raise SourceUnavailable(team.base_url, "404", 404)
        return self.pages[season]


def test_current_roster_year():
    assert current_roster_year("spring", date(2026, 12, 21)) == 2027
    assert current_roster_year("spring", date(2027, 3, 1)) == 2027
    assert current_roster_year("fall", date(2026, 12, 21)) == 2026
    assert current_roster_year("fall", date(2027, 5, 1)) == 2026
    assert current_roster_year("winter", date(2026, 12, 21)) == 2026
    assert current_roster_year("winter", date(2027, 2, 1)) == 2026


def test_uses_posted_current_season_roster():
    default = _roster("2026", 38)
    a = FakeAdapter({"2027": _roster("2027", 30)})
    got = newer_season_roster(a, REF, "spring", date(2026, 12, 21), default)
    assert got.season_label == "2027" and len(got.players) == 30 and a.asked == ["2027"]


def test_keeps_default_when_not_posted_or_stub_or_wrong_season():
    default = _roster("2026", 56)
    assert newer_season_roster(FakeAdapter({}), REF, "spring", date(2026, 12, 21), default) is default
    stub = FakeAdapter({"2027": _roster("2027", 9)})
    assert newer_season_roster(stub, REF, "spring", date(2026, 12, 21), default) is default
    same = FakeAdapter({"2027": _roster("2026", 56)})  # site ignores the season in the URL
    assert newer_season_roster(same, REF, "spring", date(2026, 12, 21), default) is default


def test_no_extra_request_when_default_is_current():
    a = FakeAdapter({})
    default = _roster("2027", 40)
    assert newer_season_roster(a, REF, "spring", date(2026, 12, 21), default) is default and a.asked == []


def test_team_roster_export_shape():
    from datetime import datetime, timezone

    from app.cli import _team_roster
    at = datetime(2026, 12, 20, tzinfo=timezone.utc)
    tr = _team_roster({"2026": (38, at), "2027": (30, at)}, "2026")
    assert tr["player_count"] == 38 and tr["season"] == "2026" and tr["seasons"] == {"2026": 38, "2027": 30}
    assert _team_roster({}, "2026") is None
    assert _team_roster({"2027": (30, at)}, "2026")["player_count"] is None
