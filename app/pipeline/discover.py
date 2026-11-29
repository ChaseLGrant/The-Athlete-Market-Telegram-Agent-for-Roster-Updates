"""Find programs to watch from the NCAA's school list (instead of typing URLs by hand).

    python -m app.cli refresh-directory [--limit 120]       # add new schools from NCAA.com's directory (once a night)
    python -m app.cli discover --sport baseball --probe      # print a few NCAA.com directory records
    python -m app.cli discover --sport baseball [--limit 60] # check new schools' sites, add the readable ones

Source (2026-11-28): the NCAA member-directory API (web3.ncaa.org) now denies our crawler (robots.txt "Access
Denied"), so the school list comes from NCAA.com's public directory (app/pipeline/directory.py), stored in the
`schools` table by refresh-directory. Discovery for a sport reads that table: no directory request per sport.
NCAA.com doesn't say which sports a school sponsors, so a school without the sport fails the site check (404) and is
stored inactive with that reason, and isn't checked again. The per-sport conference is unknown for these teams.

For each known school (with its official athletics site), the site is checked with the
same code as `verify`. PASS -> the program is added as an active team; anything else -> it's recorded as
inactive with the reason, so it isn't checked again every night. Nothing is guessed, and every request
goes through PoliteFetcher (robots.txt, crawl delay). Programs live in the database; the CSV files still
work for hand-added programs.
"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.collectors.base import SourceUnavailable
from app.collectors.http import PoliteFetcher
from app.collectors.sidearm import SidearmAdapter
from app.logging_setup import record_event
from app.models import School, Team

# retired 2026-11-28: web3.ncaa.org answers our crawler (robots.txt included) with "Access Denied". Kept for reference;
# nothing requests it any more.
DIRECTORY = "https://web3.ncaa.org/directory/api/directory/memberList?type=12&sportCode={code}"
SPORT_CODES = {
    "baseball": "MBA", "softball": "WSB", "football": "MFB", "mens_basketball": "MBB",
    "womens_basketball": "WBB", "mens_soccer": "MSO", "womens_soccer": "WSO",
    "womens_volleyball": "WVB", "mens_volleyball": "MVB", "womens_tennis": "WTE", "mens_tennis": "MTE",
}
# Sidearm's path segment for each sport (/sports/<path>/roster)
SPORT_PATHS = {
    "baseball": "baseball", "softball": "softball", "football": "football",
    "mens_basketball": "mens-basketball", "womens_basketball": "womens-basketball",
    "mens_soccer": "mens-soccer", "womens_soccer": "womens-soccer",
    "womens_volleyball": "womens-volleyball", "mens_volleyball": "mens-volleyball",
    "womens_tennis": "womens-tennis", "mens_tennis": "mens-tennis",
    "mens_lacrosse": "mens-lacrosse", "womens_lacrosse": "womens-lacrosse",
    "mens_ice_hockey": "mens-ice-hockey", "womens_ice_hockey": "womens-ice-hockey",
    "field_hockey": "field-hockey",
}


def fetch_directory(sport: str, fetcher: PoliteFetcher | None = None, session: Session | None = None) -> list[dict]:
    """School records for discovery: the schools table (filled from NCAA.com by refresh-directory). Without a
    database session, a small live sample from NCAA.com (used by probe)."""
    from app.pipeline import directory

    if session is not None:
        return directory.records_from_db(session)
    return directory.sample_records(3, seed=f"probe:{sport}", fetcher=fetcher)


def probe(sport: str, echo=print) -> int:
    try:
        rows = fetch_directory(sport)
    except (SourceUnavailable, ValueError) as e:
        echo(f"✗ could not read the NCAA.com directory: {getattr(e, 'reason', None) or e}")
        return 1
    echo(f"{len(rows)} records")
    for r in rows[:3]:
        echo(json.dumps(r, default=str)[:1500])
    keys: dict[str, int] = {}
    for r in rows:
        for k in r:
            keys[k] = keys.get(k, 0) + 1
    echo("keys: " + ", ".join(f"{k}({n})" for k, n in sorted(keys.items())))
    return 0


# ------------------------------------------------------------------ candidates
def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:120]


def base_url(athletic_url: str | None) -> str | None:
    """'www.acusports.com' / 'https://x.com/' -> 'https://www.acusports.com'. None if unusable."""
    u = (athletic_url or "").strip()
    if not u:
        return None
    if not u.startswith(("http://", "https://")):
        u = "https://" + u
    p = urlsplit(u)
    if not p.netloc or "." not in p.netloc:
        return None
    return f"https://{p.netloc.lower()}"


def host(url: str | None) -> str:
    h = urlsplit(url or "").netloc.lower()
    return h[4:] if h.startswith("www.") else h


@dataclass
class Candidate:
    slug: str
    name: str
    base_url: str
    division: str | None
    conference: str | None
    state: str | None

    def row(self, sport: str) -> dict:
        return {"slug": self.slug, "name": self.name, "base_url": self.base_url, "adapter": "sidearm",
                "sport_path": SPORT_PATHS[sport], "division": self.division or "",
                "conference": self.conference or ""}


def candidates(records: list[dict]) -> list[Candidate]:
    out, seen = [], set()
    for r in records:
        if str(r.get("deactive", "N")).upper() == "Y":
            continue
        url = base_url(r.get("athleticWebUrl"))
        name = (r.get("nameOfficial") or "").strip()
        if not url or not name or host(url) in seen:
            continue
        seen.add(host(url))
        div = r.get("division")
        out.append(Candidate(
            slug=r.get("schoolSlug") or slugify(name), name=name, base_url=url,
            division=f"NCAA D{div}" if str(div) in ("1", "2", "3") else None,
            conference=(r.get("conferenceName") or "").strip() or None,
            state=((r.get("memberOrgAddress") or {}).get("state") or None),
        ))
    return out


# ------------------------------------------------------------------ discover
def _check(c: Candidate, sport: str, now: datetime) -> tuple[Candidate, str, str]:
    """Worker thread: verify one school's live pages. Returns (candidate, verdict, short reason)."""
    from app.pipeline.verify import verify_program

    try:
        # coach contact is looked up later by research (monthly); skip it here to keep discovery fast
        rep = verify_program(c.row(sport), sport, SidearmAdapter(PoliteFetcher()), now=now, coach=False)
    except Exception as e:  # noqa: BLE001 - one school never stops the batch
        return c, "FAIL", f"{type(e).__name__}: {e}"[:300]
    problems = [ln.strip() for ln in rep.lines if ln.strip().startswith("✗")]
    return c, rep.verdict, ("; ".join(problems) or "ok")[:300]


def _school(session: Session, c: Candidate) -> School:
    """Find or create the school. Another sport's discovery may create the same school at the same moment:
    the insert runs in a savepoint and, if it loses that race, we use the row the other job created."""
    school = session.scalar(select(School).where(School.slug == c.slug))
    if school is not None:
        return school
    try:
        with session.begin_nested():
            school = School(slug=c.slug, name=c.name)
            session.add(school)
            session.flush()
        return school
    except IntegrityError:
        return session.scalar(select(School).where(School.slug == c.slug))


def discover(session: Session, sport: str, *, limit: int = 60, workers: int = 8, records: list[dict] | None = None,
             now: datetime | None = None, echo=print) -> dict[str, int]:
    """Check up to `limit` directory schools not seen before; add the ones whose pages read correctly."""
    now = now or datetime.now(timezone.utc)
    if records is None:
        records = fetch_directory(sport, session=session)
    known_hosts = {host(t.base_url) for t in session.scalars(select(Team).where(Team.sport == sport))}
    todo = [c for c in candidates(records) if host(c.base_url) not in known_hosts][:limit]
    echo(f"{len(records)} schools in the directory; checking {len(todo)} new ones "
         f"({len(known_hosts)} already known)")

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        results = list(pool.map(lambda c: _check(c, sport, now), todo))

    counts = {"PASS": 0, "CHECK": 0, "FAIL": 0}
    for c, verdict, reason in results:
        counts[verdict] = counts.get(verdict, 0) + 1
        school = _school(session, c)
        school.division = school.division or c.division
        school.conference = school.conference or c.conference
        school.state = school.state or c.state
        school.athletics_domain = school.athletics_domain or c.base_url
        session.flush()
        team = session.scalar(select(Team).where(Team.school_id == school.id, Team.sport == sport))
        if team is None:
            team = Team(school_id=school.id, sport=sport, adapter="sidearm", base_url=c.base_url,
                        sport_path=SPORT_PATHS[sport])
            session.add(team)
        if c.conference:  # this sport's conference, when the source gives one (NCAA.com doesn't: left unknown)
            team.conference = c.conference
        team.active = verdict == "PASS"
        team.notes = f"discover {now.date()}: {verdict} — {reason}"
        echo(f"{verdict:<5} {c.name} ({c.base_url}){'' if verdict == 'PASS' else ' — ' + reason[:160]}")
    record_event(session, "discover", f"{sport}: checked {len(results)}, added {counts['PASS']}", sport=sport,
                 **counts)
    session.flush()
    return counts


def sync_conferences(session: Session, sport: str, records: list[dict] | None = None, echo=print) -> int:
    """Store each known team's conference FOR THIS SPORT from the NCAA directory (reads only the directory,
    crawls no school site). Audit fix 2026-10-30: Howard men's soccer showed MEAC (the school's conference)
    instead of the NEC, where it plays."""
    if records is None:
        # No source gives a per-sport conference any more (web3.ncaa.org denies crawlers; NCAA.com only lists a
        # school's main conference). Keep what we have rather than guess.
        echo(f"[{sport}] conferences unchanged: no per-sport conference source (web3.ncaa.org denies crawlers)")
        return 0
    by_host = {host(c.base_url): c for c in candidates(records)}
    n = 0
    for t in session.scalars(select(Team).where(Team.sport == sport)):
        c = by_host.get(host(t.base_url))
        if c and c.conference and t.conference != c.conference:
            t.conference = c.conference
            n += 1
    session.flush()
    echo(f"[{sport}] conference updated for {n} team(s)")
    return n
