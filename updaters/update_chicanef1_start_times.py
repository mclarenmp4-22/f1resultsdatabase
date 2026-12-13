"""Backfill 1950-1961 race start times from chicanef1.com into the Sessions table.

Usage:
    python updaters/update_chicanef1_start_times.py
    python updaters/update_chicanef1_start_times.py --season 1950
    python updaters/update_chicanef1_start_times.py --seasons 1950-1961
    python updaters/update_chicanef1_start_times.py --races "1950 British Grand Prix"
    python updaters/update_chicanef1_start_times.py --dry-run
"""

import argparse
import datetime
import sqlite3
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

from timezonefinder import TimezoneFinder

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "sessionresults.db"
FIRST_SEASON = 1950
LAST_SEASON = 1961
sys.path.insert(0, str(ROOT))

from scrapers.scrape_chicanef1_start_times import (
    DEFAULT_DELAY,
    DEFAULT_TIMEOUT,
    _make_session,
    fetch_season_race_urls_by_name,
    normalize_grand_prix_name,
    scrape_race_start_time,
)


def parse_seasons(spec):
    if "-" in spec:
        start, end = spec.split("-", 1)
        return list(range(int(start), int(end) + 1))
    return [int(s) for s in spec.split(",")]


def update_start_times(db_path, seasons, races=None, dry_run=False, timeout=DEFAULT_TIMEOUT, delay=DEFAULT_DELAY):
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    tf = TimezoneFinder()

    if races:
        placeholders = ",".join("?" for _ in races)
        cur.execute(
            f"""SELECT gp.ID, gp.GrandPrixName, gp.Season, gp.RoundNumber, gp.DateInDateTime,
                       c.Latitude, c.Longitude
                FROM GrandsPrix gp
                LEFT JOIN Circuits c ON c.ID = gp.CircuitID
                WHERE gp.GrandPrixName IN ({placeholders})
                ORDER BY gp.Season, gp.RoundNumber""",
            races,
        )
    else:
        placeholders = ",".join("?" for _ in seasons)
        cur.execute(
            f"""SELECT gp.ID, gp.GrandPrixName, gp.Season, gp.RoundNumber, gp.DateInDateTime,
                       c.Latitude, c.Longitude
                FROM GrandsPrix gp
                LEFT JOIN Circuits c ON c.ID = gp.CircuitID
                WHERE gp.Season IN ({placeholders})
                ORDER BY gp.Season, gp.RoundNumber""",
            seasons,
        )

    gp_rows = cur.fetchall()
    if not gp_rows:
        print("No matching Grands Prix found.")
        conn.close()
        return

    season_urls = {}
    with _make_session() as http_session:
        for gp_id, gp_name, year, round_num, race_date_str, lat, lng in gp_rows:
            if gp_name.endswith("Indianapolis 500"):
                print(f"[skip] {gp_name}: not listed in the ChicaneF1 Formula 1 calendar")
                continue

            cur.execute(
                "SELECT ID, SessionNumber, StartTimeTimestampUTC, SessionTimezone, IfPreciseStartTime "
                "FROM Sessions "
                "WHERE GrandPrixID = ? AND SessionName = 'Race' ORDER BY ID LIMIT 1",
                (gp_id,),
            )
            existing = cur.fetchone()
            if existing and existing[2] is not None and existing[4] == 1:
                print(f"[skip] {gp_name}: already has start time")
                continue

            if year not in season_urls:
                season_urls[year] = fetch_season_race_urls_by_name(
                    year, session=http_session, timeout=timeout, delay=delay
                )
            source_name = normalize_grand_prix_name(gp_name)
            race_url = season_urls[year].get(source_name)
            if not race_url:
                print(
                    f"[miss] {gp_name}: no ChicaneF1 URL matching event name "
                    f"'{source_name}' in {year}"
                )
                continue

            start_hhmm = scrape_race_start_time(
                race_url, session=http_session, timeout=timeout, delay=delay
            )
            if not start_hhmm:
                print(f"[none] {gp_name}: no start time on {race_url}")
                continue

            tz_name = existing[3] if existing and existing[3] else None
            if not tz_name and lat is not None and lng is not None:
                tz_name = tf.timezone_at(lat=lat, lng=lng)

            hour, minute = map(int, start_hhmm.split(":"))
            race_date = datetime.date.fromisoformat(race_date_str[:10])
            tz = ZoneInfo(tz_name) if tz_name else datetime.timezone.utc
            start_local = datetime.datetime(race_date.year, race_date.month, race_date.day, hour, minute, tzinfo=tz)
            start_utc = start_local.astimezone(datetime.timezone.utc)

            utc_ts = int(start_utc.timestamp())
            local_ts = int(utc_ts + start_local.utcoffset().total_seconds())
            utc_iso = start_utc.isoformat()
            local_iso = start_local.isoformat()

            print(f"[set ] {gp_name}: {local_iso} ({tz_name or 'UTC'})")
            if dry_run:
                continue

            if existing:
                session_id = existing[0]
                end_utc_ts = utc_ts + 7200
                end_local_ts = local_ts + 7200
                end_utc_iso = (start_utc + datetime.timedelta(hours=2)).isoformat(timespec="seconds")
                end_local_iso = (start_local + datetime.timedelta(hours=2)).isoformat(timespec="seconds")
                cur.execute(
                    """UPDATE Sessions
                       SET StartTimeTimestampUTC = COALESCE(StartTimeTimestampUTC, ?),
                           EndTimeTimestampUTC = COALESCE(EndTimeTimestampUTC, ?),
                           StartTimeTimestamp = COALESCE(StartTimeTimestamp, ?),
                           EndTimeTimestamp = COALESCE(EndTimeTimestamp, ?),
                           IfPreciseStartTime = COALESCE(IfPreciseStartTime, 1),
                           IfApproximateStartTime = COALESCE(IfApproximateStartTime, 0),
                           IfPreciseEndTime = COALESCE(IfPreciseEndTime, 0),
                           IfApproximateEndTime = COALESCE(IfApproximateEndTime, 1),
                           StartTimeinDatetimeUTC = COALESCE(StartTimeinDatetimeUTC, ?),
                           EndTimeinDatetimeUTC = COALESCE(EndTimeinDatetimeUTC, ?),
                           StartTimeinDatetime = COALESCE(StartTimeinDatetime, ?),
                           EndTimeinDatetime = COALESCE(EndTimeinDatetime, ?),
                           SessionTimezone = COALESCE(SessionTimezone, ?)
                       WHERE ID = ?""",
                    (utc_ts, end_utc_ts, local_ts, end_local_ts, utc_iso, end_utc_iso, local_iso, end_local_iso, tz_name, session_id),
                )
            else:
                cur.execute(
                    "SELECT COALESCE(MAX(SessionNumber), 0) + 1 FROM Sessions WHERE GrandPrixID = ?",
                    (gp_id,),
                )
                session_number = cur.fetchone()[0]
                end_utc_ts = utc_ts + 7200
                end_local_ts = local_ts + 7200
                end_utc_iso = (start_utc + datetime.timedelta(hours=2)).isoformat(timespec="seconds")
                end_local_iso = (start_local + datetime.timedelta(hours=2)).isoformat(timespec="seconds")
                cur.execute(
                    """INSERT INTO Sessions (
                           GrandPrix, SessionName, SessionNumber, WasSessionCancelled,
                           StartTimeTimestampUTC, EndTimeTimestampUTC, StartTimeTimestamp, EndTimeTimestamp,
                           IfPreciseStartTime, IfApproximateStartTime, IfPreciseEndTime, IfApproximateEndTime,
                           StartTimeinDatetimeUTC, EndTimeinDatetimeUTC,
                           StartTimeinDatetime, EndTimeinDatetime, SessionTimezone, GrandPrixID
                       ) VALUES (?, 'Race', ?, 0, ?, ?, ?, ?, 1, 0, 0, 1, ?, ?, ?, ?, ?, ?)""",
                    (gp_name, session_number, utc_ts, end_utc_ts, local_ts, end_local_ts, utc_iso, end_utc_iso, local_iso, end_local_iso, tz_name, gp_id),
                )
            conn.commit()

    conn.close()


def main():
    parser = argparse.ArgumentParser(description="Update 1950-1961 race start times from chicanef1.com")
    parser.add_argument("--db", type=Path, default=DB_PATH, help="Path to sessionresults.db")
    parser.add_argument("--season", type=int, help="Single season to update")
    parser.add_argument("--seasons", default=f"{FIRST_SEASON}-{LAST_SEASON}", help="Season range/list (default 1950-1961)")
    parser.add_argument("--races", nargs="+", help="Specific Grand Prix names to update")
    parser.add_argument("--dry-run", action="store_true", help="Print changes without writing to the database")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="HTTP timeout in seconds")
    parser.add_argument("--delay", type=float, default=DEFAULT_DELAY, help="Delay between requests in seconds")
    args = parser.parse_args()

    seasons = [args.season] if args.season else parse_seasons(args.seasons)
    update_start_times(
        args.db,
        seasons=seasons,
        races=args.races,
        dry_run=args.dry_run,
        timeout=args.timeout,
        delay=args.delay,
    )


if __name__ == "__main__":
    main()
