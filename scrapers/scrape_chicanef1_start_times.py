"""Scrape historical race start times (1950-1961) from chicanef1.com.

Usage:
    python scrapers/scrape_chicanef1_start_times.py 1950 1
"""

import html
import re
import sys
import time
from urllib.parse import parse_qs, urljoin, urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

BASE_URL = "https://www.chicanef1.com/"
DEFAULT_TIMEOUT = 120
DEFAULT_DELAY = 2.0
USER_AGENT = "f1resultsdatabase/1.0 (https://github.com/advaith/f1resultsdatabase)"

_RACETIT_HREF_RE = re.compile(r'href=["\']?(racetit\.pl\?[^"\'>\s]+)', re.IGNORECASE)
_START_TIME_RE = re.compile(
    r"<tr>\s*<th>\s*Start\s+time\s*</th>\s*<td>(.*?)</td>\s*</tr>",
    re.IGNORECASE | re.DOTALL,
)


def normalize_grand_prix_name(name):
    name = re.sub(r"^\d{4}\s+", "", name.strip())
    name = re.sub(r"\s+(?:grand\s+prix|gp)$", "", name, flags=re.IGNORECASE)
    return re.sub(r"[^a-z0-9]+", "", name.lower())


def _make_session():
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    retry = Retry(
        total=2,
        connect=2,
        read=2,
        status=2,
        backoff_factor=1,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"GET"}),
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


def _fetch_season_race_links(year, session=None, timeout=DEFAULT_TIMEOUT, delay=DEFAULT_DELAY):
    own_session = session is None
    if own_session:
        session = _make_session()
    try:
        url = f"{BASE_URL}calendar.pl?year={year}"
        resp = session.get(url, timeout=timeout)
        resp.raise_for_status()
        if delay:
            time.sleep(delay)

        race_links = []
        for rel_href in _RACETIT_HREF_RE.findall(resp.text):
            full_url = urljoin(BASE_URL, html.unescape(rel_href))
            qs = parse_qs(urlparse(full_url).query)
            if "r" not in qs:
                continue
            try:
                round_num = int(qs["r"][0])
            except ValueError:
                continue
            source_name = qs.get("gp", [""])[0]
            race_links.append((round_num, source_name, full_url))
        return race_links
    finally:
        if own_session:
            session.close()


def fetch_season_race_urls(year, session=None, timeout=DEFAULT_TIMEOUT, delay=DEFAULT_DELAY):
    """Return {round_number: url} for races in `year` from calendar.pl."""
    return {
        round_num: url
        for round_num, _, url in _fetch_season_race_links(year, session, timeout, delay)
    }


def fetch_season_race_urls_by_name(year, session=None, timeout=DEFAULT_TIMEOUT, delay=DEFAULT_DELAY):
    """Return {normalized_grand_prix_name: url} for races in `year`."""
    race_urls = {}
    for _, source_name, url in _fetch_season_race_links(year, session, timeout, delay):
        key = normalize_grand_prix_name(source_name)
        if key:
            race_urls.setdefault(key, url)
    return race_urls


def parse_start_time(page_html):
    """Extract 'HH:MM' start time string from a racetit.pl page, or None if absent."""
    match = _START_TIME_RE.search(page_html)
    if not match:
        return None
    raw = re.sub(r"<[^>]+>", "", html.unescape(match.group(1)))
    raw = raw.replace("\xa0", " ").strip()
    time_match = re.search(r"\b(\d{1,2}:\d{2})\b", raw)
    return time_match.group(1) if time_match else None


def scrape_race_start_time(race_url, session=None, timeout=DEFAULT_TIMEOUT, delay=DEFAULT_DELAY):
    """Fetch a single racetit.pl page and return its 'HH:MM' start time or None."""
    own_session = session is None
    if own_session:
        session = _make_session()
    try:
        resp = session.get(race_url, timeout=timeout)
        resp.raise_for_status()
        if delay:
            time.sleep(delay)
        return parse_start_time(resp.text)
    finally:
        if own_session:
            session.close()


def scrape_season_start_times(year, timeout=DEFAULT_TIMEOUT, delay=DEFAULT_DELAY):
    """Return {round_number: 'HH:MM' | None} for all rounds in `year`."""
    with _make_session() as session:
        race_urls = fetch_season_race_urls(year, session=session, timeout=timeout, delay=delay)
        results = {}
        for round_num in sorted(race_urls):
            results[round_num] = scrape_race_start_time(
                race_urls[round_num], session=session, timeout=timeout, delay=delay
            )
        return results


if __name__ == "__main__":
    year = int(sys.argv[1]) if len(sys.argv) > 1 else 1950
    round_num = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    with _make_session() as s:
        urls = fetch_season_race_urls(year, session=s, delay=1.0)
        print(f"Found {len(urls)} rounds for {year}")
        if round_num in urls:
            st = scrape_race_start_time(urls[round_num], session=s, delay=0)
            print(f"{year} round {round_num} ({urls[round_num]}): start_time={st!r}")
        else:
            print(f"Round {round_num} not found in {sorted(urls)}")
