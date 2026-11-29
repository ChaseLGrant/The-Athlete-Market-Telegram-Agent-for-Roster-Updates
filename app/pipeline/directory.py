"""The list of schools that discovery checks, read from NCAA.com's public school directory.

Why (2026-11-28): the NCAA member-directory API (web3.ncaa.org) answers every request from our crawler, robots.txt
included, with "Access Denied" (seen on every verify and nightly discover run since 2026-11). We never work around
a block, so discovery now reads www.ncaa.com instead, whose robots.txt allows /schools-index and /schools/ for every
crawler. Every request still goes through PoliteFetcher (robots.txt, Crawl-delay, our own minimum delay).

  www.ncaa.com/schools-index/0 … /23   every NCAA school: its ncaa.com slug and official name (~50 per page)
  www.ncaa.com/schools/<slug>          division, city/state, the school's conference and its official athletics site

What NCAA.com does NOT give is which sports a school sponsors, or a school's conference for one sport. So:
  * discovery checks a school's own site for the sport (the same check as `verify`); a school without the sport
    answers 404 there and is stored as inactive with that reason, so it isn't checked again;
  * the per-sport conference is left unknown (None) for teams found this way, never guessed from the school's
    main conference (the 2026-10-30 Howard soccer fix). The school's own conference is kept on the school.

`refresh_directory` stores schools in the `schools` table (with `athletics_domain`), so the nightly per-sport
discovery reads the database and makes no directory requests. It fetches only school pages it hasn't seen,
at most `limit` a night; each school page it reads is recorded in event_log ("directory_school") so a school whose
name doesn't match an existing row exactly is not fetched again every night.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from bs4 import BeautifulSoup
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.collectors.base import SourceUnavailable
from app.collectors.http import PoliteFetcher
from app.logging_setup import record_event
from app.models import EventLog, School

INDEX_URL = "https://www.ncaa.com/schools-index/{page}"
SCHOOL_URL = "https://www.ncaa.com/schools/{slug}"
MAX_INDEX_PAGES = 40  # 24 today; stop early at the first page with no new schools
SEEN_EVENT = "directory_school"
_DIVISIONS = {"division i": "1", "division ii": "2", "division iii": "3"}


@dataclass
class IndexEntry:
    ncaa_slug: str
    name: str        # official name, e.g. "Abilene Christian University"


def _txt(el) -> str:
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip() if el else ""


def parse_index(html: str) -> list[IndexEntry]:
    """Rows of the schools-index table: (ncaa.com slug, official name). The 'Trending Schools' links are ignored."""
    soup = BeautifulSoup(html, "lxml")
    out = []
    for tr in soup.select("table tbody tr"):
        tds = tr.find_all("td")
        a = tr.find("a", href=re.compile(r"^/schools/[a-z0-9-]+$"))
        if not a or len(tds) < 3:
            continue
        name = _txt(tds[2]) or _txt(a)
        if name:
            out.append(IndexEntry(a["href"].rsplit("/", 1)[-1], name))
    return out


def parse_school(html: str, ncaa_slug: str, official_name: str | None = None) -> dict | None:
    """One school page -> a record shaped like the old NCAA directory API's, so discover.candidates() reads both.
    None when the page has no official athletics site."""
    soup = BeautifulSoup(html, "lxml")
    loc = _txt(soup.select_one(".division-location"))          # "Division II - San Marcos, CA"
    div_txt, _, place = loc.partition(" - ")
    division = _DIVISIONS.get(div_txt.strip().lower())
    state = None
    m = re.search(r",\s*([A-Z]{2})\s*$", place)
    if m:
        state = m.group(1)
    conference = None
    for grp in soup.select("dl.school-details .dl-group"):
        if _txt(grp.find("dt")).lower() == "conference":
            conference = _txt(grp.find("dd")) or None
    site = None
    for a in soup.select(".school-header a[href], a[href]"):
        if a.select_one(".icon-web"):
            site = a["href"].strip()
            break
    if not site:
        return None
    name = official_name or _txt(soup.select_one("h1.school-name"))
    return {"nameOfficial": name, "athleticWebUrl": site, "division": division, "deactive": "N",
            "schoolConference": conference, "conferenceName": None,  # per-sport conference: unknown
            "memberOrgAddress": {"state": state}, "ncaaSlug": ncaa_slug}


def fetch_index(fetcher: PoliteFetcher) -> list[IndexEntry]:
    seen: dict[str, IndexEntry] = {}
    for page in range(MAX_INDEX_PAGES):
        try:
            res = fetcher.get(INDEX_URL.format(page=page))
        except SourceUnavailable as e:
            if page == 0:
                raise
            if getattr(e, "http_status", None) == 404:
                break
            raise
        new = [e for e in parse_index(res.text) if e.ncaa_slug not in seen]
        if not new:
            break
        for e in new:
            seen[e.ncaa_slug] = e
    return list(seen.values())


def fetch_school(fetcher: PoliteFetcher, entry: IndexEntry) -> dict | None:
    res = fetcher.get(SCHOOL_URL.format(slug=entry.ncaa_slug))
    return parse_school(res.text, entry.ncaa_slug, entry.name)


def sample_records(k: int, seed: str, fetcher: PoliteFetcher | None = None) -> list[dict]:
    """k random schools with an athletics site (for `verify --from-directory`; reads no database)."""
    import random

    f = fetcher or PoliteFetcher()
    entries = fetch_index(f)
    rng = random.Random(seed)
    rng.shuffle(entries)
    out = []
    for e in entries:
        if len(out) >= k:
            break
        try:
            rec = fetch_school(f, e)
        except SourceUnavailable:
            continue
        if rec:
            out.append(rec)
    return out


def _host(url: str | None) -> str:
    from app.pipeline.discover import host

    return host(url)


def refresh_directory(session: Session, *, limit: int = 120, fetcher: PoliteFetcher | None = None,
                      entries: list[IndexEntry] | None = None, echo=print) -> dict[str, int]:
    """Add schools the database doesn't know yet (name + athletics site + division + state)."""
    from app.pipeline.discover import base_url, slugify

    f = fetcher or PoliteFetcher()
    if entries is None:
        entries = fetch_index(f)
    known_slugs = set(session.scalars(select(School.slug)))
    seen = {(e.data or {}).get("ncaa_slug") for e in session.scalars(select(EventLog).where(EventLog.event == SEEN_EVENT))}
    hosts = {_host(s.athletics_domain): s for s in session.scalars(select(School)) if s.athletics_domain}
    todo = [e for e in entries if slugify(e.name) not in known_slugs and e.ncaa_slug not in seen][:max(0, limit)]
    echo(f"NCAA.com directory: {len(entries)} schools; {len(todo)} new to read tonight (limit {limit})")
    counts = {"added": 0, "matched": 0, "no_site": 0, "unreadable": 0}
    for e in todo:
        try:
            rec = fetch_school(f, e)
        except SourceUnavailable as err:
            counts["unreadable"] += 1
            echo(f"  ✗ {e.name}: {getattr(err, 'reason', err)}")
            continue  # not recorded as seen: try again another night
        url = base_url(rec.get("athleticWebUrl")) if rec else None
        if not url:
            counts["no_site"] += 1
            record_event(session, SEEN_EVENT, f"{e.name}: no athletics site", ncaa_slug=e.ncaa_slug)
            continue
        same = hosts.get(_host(url))
        if same is not None:  # already known under another name
            counts["matched"] += 1
            record_event(session, SEEN_EVENT, f"{e.name} = {same.name}", ncaa_slug=e.ncaa_slug)
            continue
        div = rec.get("division")
        school = School(slug=slugify(e.name), name=e.name, athletics_domain=url,
                        division=f"NCAA D{div}" if div else None, conference=rec.get("schoolConference"),
                        state=(rec.get("memberOrgAddress") or {}).get("state"))
        session.add(school)
        session.flush()
        hosts[_host(url)] = school
        counts["added"] += 1
        record_event(session, SEEN_EVENT, f"added {e.name} ({url})", ncaa_slug=e.ncaa_slug)
    record_event(session, "directory_refresh", f"NCAA.com: {counts}", **counts)
    session.flush()
    return counts


def records_from_db(session: Session) -> list[dict]:
    """Every known school with an athletics site, as directory-style records for discover.candidates()."""
    out = []
    for s in session.scalars(select(School).where(School.athletics_domain.is_not(None)).order_by(School.id)):
        m = re.fullmatch(r"NCAA D([123])", s.division or "")
        out.append({"nameOfficial": s.name, "athleticWebUrl": s.athletics_domain,
                    "division": m.group(1) if m else None, "deactive": "N", "conferenceName": None,
                    "memberOrgAddress": {"state": s.state}, "schoolSlug": s.slug})
    return out
