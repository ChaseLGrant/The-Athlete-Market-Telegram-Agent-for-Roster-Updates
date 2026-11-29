"""School list from NCAA.com (replaces the web3.ncaa.org member API, which denies crawlers since 2026-11).

Fixtures are the real pages, saved 2026-11-28: www.ncaa.com/schools-index/0 and www.ncaa.com/schools/cal-st-san-marcos.
"""
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select

from app.collectors.base import SourceUnavailable
from app.collectors.http import FetchResult
from app.models import EventLog, School, Team
from app.pipeline import directory as d
from app.pipeline import discover as disc
from app.pipeline.research import sync_programs

FIX = Path(__file__).parent / "fixtures" / "ncaa_com"
INDEX = (FIX / "schools-index_0.html").read_text()
CSUSM = (FIX / "school_cal-st-san-marcos.html").read_text()


class FakeFetcher:
    """Serves the saved pages; index pages after 0 are empty; counts requests."""

    def __init__(self, pages: dict[str, str]):
        self.pages, self.calls = pages, []

    def get(self, url, *, force_refresh=False):
        self.calls.append(url)
        if url not in self.pages:
            raise SourceUnavailable(url, "not found (HTTP 404)", 404)
        return FetchResult(url, 200, self.pages[url], datetime.now(timezone.utc), False, "x")


def test_index_page_lists_official_names_not_trending_links():
    rows = d.parse_index(INDEX)
    assert len(rows) == 50
    assert rows[0] == d.IndexEntry("abilene-christian", "Abilene Christian University")
    assert all(r.ncaa_slug != "tennessee" for r in rows)  # "Trending Schools" sidebar is ignored


def test_school_page_gives_site_division_state_and_school_conference_only():
    rec = d.parse_school(CSUSM, "cal-st-san-marcos", "California State University San Marcos")
    assert rec["athleticWebUrl"] == "https://csusmcougars.com"
    assert rec["division"] == "2" and rec["memberOrgAddress"]["state"] == "CA"
    assert rec["schoolConference"] == "California Collegiate Athletic Association"
    assert rec["conferenceName"] is None  # a sport's own conference is unknown, never guessed
    c = disc.candidates([rec])[0]
    assert (c.base_url, c.division, c.conference) == ("https://csusmcougars.com", "NCAA D2", None)


def test_refresh_adds_new_schools_once_and_matches_known_sites(db):
    entries = [d.IndexEntry("cal-st-san-marcos", "California State University San Marcos"),
               d.IndexEntry("no-page", "Missing Page College")]
    f = FakeFetcher({d.SCHOOL_URL.format(slug="cal-st-san-marcos"): CSUSM})
    counts = d.refresh_directory(db, entries=entries, fetcher=f, echo=lambda *_: None)
    assert counts["added"] == 1 and counts["unreadable"] == 1
    s = db.scalar(select(School).where(School.slug == "california-state-university-san-marcos"))
    assert s.athletics_domain == "https://csusmcougars.com" and s.division == "NCAA D2"
    # second night: CSUSM is known (no request); the unreadable page is tried again
    f.calls.clear()
    d.refresh_directory(db, entries=entries, fetcher=f, echo=lambda *_: None)
    assert f.calls == [d.SCHOOL_URL.format(slug="no-page")]


def test_refresh_does_not_duplicate_a_school_known_under_another_name(db):
    db.add(School(slug="csusm", name="Cal State San Marcos", athletics_domain="https://csusmcougars.com"))
    db.flush()
    entries = [d.IndexEntry("cal-st-san-marcos", "California State University San Marcos")]
    f = FakeFetcher({d.SCHOOL_URL.format(slug="cal-st-san-marcos"): CSUSM})
    assert d.refresh_directory(db, entries=entries, fetcher=f, echo=lambda *_: None)["matched"] == 1
    assert db.scalar(select(School).where(School.slug == "california-state-university-san-marcos")) is None
    assert db.scalar(select(EventLog).where(EventLog.event == d.SEEN_EVENT)).data["ncaa_slug"] == "cal-st-san-marcos"
    f.calls.clear()  # recorded as seen: not read again
    d.refresh_directory(db, entries=entries, fetcher=f, echo=lambda *_: None)
    assert f.calls == []


def test_discover_reads_schools_from_the_database(db, now, monkeypatch):
    db.add(School(slug="csusm", name="Cal State San Marcos", division="NCAA D2",
                  athletics_domain="https://csusmcougars.com"))
    db.flush()
    monkeypatch.setattr(disc, "_check", lambda c, sport, now: (c, "PASS", "ok"))
    assert disc.discover(db, "field_hockey", now=now, echo=lambda *_: None)["PASS"] == 1
    t = db.scalar(select(Team).where(Team.sport == "field_hockey"))
    assert t.school.slug == "csusm" and t.sport_path == "field-hockey" and t.conference is None
    assert len(db.scalars(select(School)).all()) == 1  # no duplicate school


def test_sync_conferences_without_a_source_changes_nothing(db):
    assert disc.sync_conferences(db, "baseball", echo=lambda *_: None) == 0


def test_seed_csv_reuses_a_program_discovery_already_found(db, tmp_path):
    school = School(slug="lewis-university", name="Lewis University", athletics_domain="https://lewisflyers.com")
    db.add(school)
    db.flush()
    db.add(Team(school_id=school.id, sport="mens_volleyball", adapter="sidearm", base_url="https://lewisflyers.com",
                sport_path="mens-volleyball", active=True, notes="discover 2026-11-01: PASS — ok"))
    db.flush()
    csv = tmp_path / "mens_volleyball.csv"
    csv.write_text("slug,name,short_name,division,conference,state,adapter,base_url,sport_path,active\n"
                   "lewis,Lewis University,,NCAA D2,MIVA,IL,sidearm,https://lewisflyers.com,mens-volleyball,false\n")
    sync_programs(db, "mens_volleyball", path=csv)
    teams = db.scalars(select(Team).where(Team.sport == "mens_volleyball")).all()
    assert len(teams) == 1 and teams[0].active is True  # no duplicate, and a seed row never switches it off
    assert db.scalar(select(School).where(School.slug == "lewis")) is None
