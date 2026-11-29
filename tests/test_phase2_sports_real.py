"""Phase 2 sports on REAL official pages (captured 2026-11-28 with the verify code, slimmed with
scripts/slim_fixture.py): lacrosse (M/W), ice hockey (M/W), field hockey, men's volleyball, tennis (M/W).
These pin the numbers the page check printed, so any parser change that alters them fails loudly.
Real-page fixes these pages forced: lacrosse "F/O" is one position (faceoff) and "Short-Stick"/"Long-Stick" are one
word; ice hockey skaters' "Penalties MIN" is penalty minutes and is never read as playing time.
"""
import pytest

from tests.test_other_sports_real import _report

PINNED = {
    ('mens_lacrosse', 'le-moyne'): ['53/53 (100%)', 'A    listed  9, departing  2; games played departing 0.0 of 23.0; signal 20.6 MEDIUM', 'M    listed 21, departing  2; games played departing 0.0 of 79.0; signal 0.9 MEDIUM'],
    ('mens_lacrosse', 'lenoir-rhyne'): ['57/57 (100%)', 'A    listed  8, departing  2; games played departing 21.0 of 72.0; signal 34.4 MEDIUM', 'M    listed 23, departing  3; games played departing 41.0 of 220.0; signal 15.6 MEDIUM'],
    ('mens_lacrosse', 'tufts'): ['58/58 (100%)', 'A    listed  9, departing  4; games played departing 59.0 of 152.0; signal 30.3 MEDIUM', 'M    listed 22, departing  6; games played departing 87.0 of 281.0; signal 30.3 MEDIUM'],
    ('womens_lacrosse', 'le-moyne'): ['32/32 (100%)', 'A    listed 10, departing  4; games played departing 55.0 of 81.0; signal 53.1 MEDIUM', 'M    listed 10, departing  2; games played departing 36.0 of 91.0; signal 45.6 MEDIUM'],
    ('womens_lacrosse', 'lenoir-rhyne'): ['28/29 (97%)', 'A    listed 16, departing  4; games played departing 43.0 of 125.0; signal 16.6 MEDIUM', 'M    listed  8, departing  1; games played departing 18.0 of 65.0; signal 28.9 MEDIUM'],
    ('womens_lacrosse', 'tufts'): ['31/31 (100%)', 'A    listed  8, departing  2; games played departing 21.0 of 118.0; signal 15.4 MEDIUM', 'M    listed 11, departing  2; games played departing 40.0 of 167.0; signal 15.8 MEDIUM'],
    ('mens_ice_hockey', 'adrian'): ['28/30 (93%)', 'F    listed 16, departing  4; games played departing 40.0 of 166.0; signal 23.9 MEDIUM', 'D    listed  9, departing  4; games played departing 78.0 of 133.0; signal 46.5 MEDIUM'],
    ('mens_ice_hockey', 'canisius'): ['33/33 (100%)', 'F    listed 18, departing  6; games played departing 101.0 of 213.0; signal 41.1 MEDIUM', 'D    listed  9, departing  3; games played departing 12.0 of 139.0; signal 11.5 MEDIUM'],
    ('womens_ice_hockey', 'adrian'): ['28/28 (100%)', 'F    listed 12, departing  3; games played departing 90.0 of 204.0; signal 41.6 MEDIUM', 'D    listed 11, departing  1; games played departing 27.0 of 205.0; signal 6.5 MEDIUM'],
    ('womens_ice_hockey', 'rit'): ['23/24 (96%)', 'F    listed 15, departing  2; games played departing 68.0 of 320.0; signal 15.0 MEDIUM', 'D    listed  8, departing  1; games played departing 26.0 of 190.0; signal 14.3 MEDIUM'],
    ('field_hockey', 'bellarmine'): ['25/25 (100%)', 'F    listed  8, departing  1; games played departing 14.0 of 83.0; signal 4.1 MEDIUM', 'M    listed 10, departing  2; games played departing 35.0 of 105.0; signal 18.9 MEDIUM'],
    ('field_hockey', 'shippensburg'): ['18/19 (95%)', 'F    listed  6, departing  1; games played departing 23.0 of 95.0; signal 18.4 MEDIUM', 'M    listed 12, departing  2; games played departing 46.0 of 101.0; signal 28.3 MEDIUM'],
    ('field_hockey', 'stevenson'): ['32/33 (97%)', 'F    listed 13, departing  5; games played departing 72.0 of 149.0; signal 29.0 MEDIUM', 'M    listed  9, departing  5; games played departing 88.0 of 128.0; signal 53.5 MEDIUM'],
    ('mens_volleyball', 'lewis'): ['42/42 (100%)', 'OH   listed 11, departing  2; sets played departing 158.0 of 299.0; signal 41.1 MEDIUM', 'OPP  listed  2, departing  1; sets played departing 0.0 of 1.0; signal 37.2 MEDIUM'],
    ('mens_volleyball', 'lindenwood'): ['30/30 (100%)', 'OH   listed  8, departing  2; sets played departing 85.0 of 224.0; signal 32.6 MEDIUM', 'MB   listed  5, departing  3; sets played departing 94.0 of 193.0; signal 49.0 MEDIUM'],
    ('mens_volleyball', 'springfield'): ['42/42 (100%)', 'OH   listed  8, departing  5; sets played departing 287.0 of 374.0; signal 65.8 MEDIUM', 'OPP  listed  4, departing  1; sets played departing 70.0 of 146.0; signal 22.6 MEDIUM'],
    ('mens_tennis', 'carthage'): ['12/12 (100%)', 'SGL  listed 19, departing  4; dual-match singles matches departing 3.0 of 4.0; signal 62.4 MEDIUM', 'DBL  listed 19, departing  4; dual-match doubles matches departing 3.0 of 4.0; signal 55.0 MEDIUM'],
    ('mens_tennis', 'mount-olive'): ['21/21 (100%)', 'SGL  listed  9, departing  0; dual-match singles matches departing 0.0 of 18.0; signal 14.0 MEDIUM', 'DBL  listed  9, departing  0; dual-match doubles matches departing 0.0 of 22.0; signal 14.0 MEDIUM'],
    ('mens_tennis', 'uc-san-diego'): ['21/21 (100%)', 'SGL  listed  8, departing  0; dual-match singles matches departing 0.0 of 43.0; signal 4.9 MEDIUM', 'DBL  listed  8, departing  0; dual-match doubles matches departing 0.0 of 25.0; signal 14.8 MEDIUM'],
    ('womens_tennis', 'carthage'): ['10/12 (83%)', 'SGL  listed 15, departing  1; dual-match singles matches departing 0.0 of 5.0; signal 20.0 MEDIUM', 'DBL  listed 15, departing  1; dual-match doubles matches departing 0.0 of 5.0; signal 20.0 MEDIUM'],
    ('womens_tennis', 'lindenwood'): ['12/12 (100%)', 'SGL  listed  8, departing  3; dual-match singles matches departing 29.0 of 59.0; signal 41.2 MEDIUM', 'DBL  listed  8, departing  3; dual-match doubles matches departing 26.0 of 49.0; signal 48.6 MEDIUM'],
    ('womens_tennis', 'mount-olive'): ['12/13 (92%)', 'SGL  listed  9, departing  2; dual-match singles matches departing 33.0 of 69.0; signal 34.7 MEDIUM', 'DBL  listed  9, departing  2; dual-match doubles matches departing 34.0 of 68.0; signal 28.3 MEDIUM'],
}


@pytest.mark.parametrize("sport,slug", list(PINNED))
def test_phase2_real_pages_pass_with_pinned_numbers(sport, slug):
    verdict, text = _report(sport, slug)
    assert verdict == "PASS", text
    for line in PINNED[(sport, slug)]:
        assert line in text, f"{line!r} not in:\n{text}"


def test_hockey_penalty_minutes_are_not_ice_time():
    _, text = _report("mens_ice_hockey", "canisius")
    assert "Penalties MIN" in text and "F    listed" in text and "games played departing" in text

@pytest.mark.parametrize("sport,slug", list(PINNED))
def test_phase2_real_posts_pass_guardrails(db, sport, slug):
    """Research the saved pages end to end: every post written for these sports passes the guardrails."""
    from datetime import datetime

    from sqlalchemy import select

    from app.collectors import registry as creg
    from app.collectors.fixture import FixtureAdapter
    from app.content.guardrails import check_telegram
    from app.models import Opportunity
    from app.pipeline.research import research_team
    from app.sports.registry import get_sport
    from tests.sidearm_html import add_program
    from tests.test_other_sports_real import _entry

    d, e, base, path = _entry(sport, slug)
    team = add_program(db, sport, path, slug=slug)
    team.school.name, team.base_url = e["school_name"], base
    db.commit()
    creg.set_fixture_adapter(FixtureAdapter(d))
    res = research_team(db, team, now=datetime.fromisoformat(e["captured_at"]))
    assert res.ok, res.message
    for o in db.scalars(select(Opportunity)):
        assert get_sport(sport).display_name.upper() in o.telegram_text, o.telegram_text
        assert "Roster analysis only." in o.telegram_text
        assert check_telegram(o.telegram_text, "roster_opportunity").ok, o.telegram_text
