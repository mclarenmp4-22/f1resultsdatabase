"""Dry-run comparison of TUMFTM/f1-timing-database (2014-2017) against sessionresults.db.

Nothing is written: both databases are opened read-only. Run it before any loader exists to see
how well the two sources line up and what a loader would change.

Usage:
    python updaters/compare_tum_timing.py --tum F1_timingdata_2014_2019.sqlite
    python updaters/compare_tum_timing.py --tum F1_timingdata_2014_2019.sqlite --seasons 2015-2015 --details

For every race it reports:
  * the race and driver mapping (TUM matched to GrandsPrix by season and date, drivers by name),
  * lap coverage (TUM laps vs LapByLap race laps) and lap time agreement,
  * pit stops (TUM pit-in laps vs PitStopSummary laps) and pit duration agreement,
  * tyres: laps a loader would fill (TyreCompound empty today), laps that agree with the compound
    already stored, and laps that disagree (for example from motorsport.com, see
    scrapers/scrape_tyre_history.py).

TUM licence: CC BY-NC-SA 3.0, which may not be compatible with the ODbL this database is released
under. Resolve that before any TUM data is written to sessionresults.db (see issue #7).
"""

import argparse
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "sessionresults.db"
sys.path.insert(0, str(ROOT))

from scrapers.tum_timing import COMPOUNDS, LAP_TIME_TOLERANCE, normalise, open_tum, parse_gp_date

PIT_TIME_TOLERANCE = 0.01    # seconds


def connect_readonly(path):
    if not Path(path).exists():
        raise FileNotFoundError(path)
    return sqlite3.connect(f"file:{Path(path).resolve().as_posix()}?mode=ro", uri=True)



PIT_TIME_TOLERANCE = 0.01    # seconds


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tum", required=True, help="path to F1_timingdata_2014_2019.sqlite")
    parser.add_argument("--db", default=str(DEFAULT_DB), help="path to sessionresults.db")
    parser.add_argument("--seasons", default="2014-2017", metavar="FIRST-LAST")
    parser.add_argument("--details", action="store_true", help="list individual disagreements")
    args = parser.parse_args()

    first, last = map(int, args.seasons.split("-"))
    if not (2014 <= first <= last <= 2019):
        parser.error("TUM covers 2014-2019")

    tum = open_tum(args.tum)
    db = connect_readonly(args.db)

    # TUM stores one car number per driver, but numbers changed between seasons (Vettel ran 1 in 2014 and
    # 5 after), so drivers are matched by name, not by number.
    drivers = {i: (initials, normalise(name)) for i, initials, name in tum.execute("SELECT id, initials, name FROM drivers")}
    gps = {}
    for gp_id, season, name, date in db.execute("SELECT ID, Season, GrandPrixName, Date FROM GrandsPrix WHERE Season BETWEEN ? AND ?", (first, last)):
        gps[(season, parse_gp_date(date))] = (gp_id, name)

    totals = Counter()
    # Every Grand Prix in the database for these seasons (a small database with a few races works too).
    for (season, date), (gp_id, gp_name) in sorted(gps.items()):
        race = tum.execute("SELECT id FROM races WHERE season = ? AND date = ?", (season, date)).fetchone()
        if race is None:
            raise LookupError(f"TUM has no race on {date} for {gp_name}.")
        race_id = race[0]
        names = COMPOUNDS[season]

        name_to_driver_id = {normalise(name): driver_id for name, driver_id in db.execute(
            "SELECT driver, driverid FROM GrandPrixResults WHERE grandprixid = ?", (gp_id,))}

        db_laps = {}  # (driver_id, lap) -> (time, compound, age)
        for driver_id, lap, seconds, compound, age in db.execute(
                "SELECT DriverID, Lap, TimeInSeconds, TyreCompound, TyreAge FROM LapByLap WHERE GrandPrixID = ? AND Session = 'Race'", (gp_id,)):
            db_laps[(driver_id, lap)] = (seconds, compound, age)
        db_stops = defaultdict(dict)  # driver_id -> {lap: duration}
        for driver_id, lap, seconds in db.execute(
                "SELECT DriverID, Lap, TimeInSeconds FROM PitStopSummary WHERE GrandPrixID = ? AND SessionName = 'Race'", (gp_id,)):
            db_stops[driver_id][lap] = seconds

        stats = Counter()
        problems = []
        tum_keys = set()
        tum_stops = defaultdict(dict)
        for driver_tum_id, lap, laptime, compound, pit_in, pit_duration in tum.execute(
                "SELECT driver_id, lapno, laptime, compound, pitintime, pitstopduration FROM laps WHERE race_id = ?", (race_id,)):
            initials, tum_name = drivers[driver_tum_id]
            driver_id = name_to_driver_id.get(tum_name)
            if driver_id is None:
                stats["tum rows for a driver not in GrandPrixResults"] += 1
                problems.append(f"{initials} ({tum_name}): no GrandPrixResults row with this name")
                continue
            if pit_in is not None:
                tum_stops[driver_id][lap] = pit_duration
            if lap == 0:
                continue  # grid row
            tum_keys.add((driver_id, lap))
            stats["tum laps"] += 1
            if (driver_id, lap) not in db_laps:
                stats["tum laps missing from LapByLap"] += 1
                problems.append(f"{initials} lap {lap}: in TUM, not in LapByLap")
                continue
            db_time, db_compound, db_age = db_laps[(driver_id, lap)]
            if laptime is not None and db_time is not None and abs(laptime - db_time) > LAP_TIME_TOLERANCE:
                stats["lap time differs"] += 1
                problems.append(f"{initials} lap {lap}: lap time TUM {laptime} vs DB {db_time}")
            tum_compound = names[compound]
            if db_compound is None:
                stats["tyre laps a loader would fill"] += 1
            elif db_compound == tum_compound:
                stats["tyre laps agree"] += 1
            else:
                stats["tyre laps DISAGREE"] += 1
                problems.append(f"{initials} lap {lap}: compound TUM {tum_compound} vs DB {db_compound}")
        stats["LapByLap laps not in TUM"] = len(set(db_laps) - tum_keys)

        for driver_id in set(tum_stops) | set(db_stops):
            tum_laps, db_lap_set = set(tum_stops.get(driver_id, ())), set(db_stops.get(driver_id, ()))
            stats["pit stops agreeing on lap"] += len(tum_laps & db_lap_set)
            for lap in tum_laps - db_lap_set:
                stats["pit stops only in TUM"] += 1
                problems.append(f"driver {driver_id} lap {lap}: pit stop only in TUM")
            for lap in db_lap_set - tum_laps:
                stats["pit stops only in DB"] += 1
                problems.append(f"driver {driver_id} lap {lap}: pit stop only in PitStopSummary")
            for lap in tum_laps & db_lap_set:
                a, b = tum_stops[driver_id][lap], db_stops[driver_id][lap]
                if a is not None and b is not None and abs(a - b) > PIT_TIME_TOLERANCE:
                    stats["pit durations differ"] += 1
                    problems.append(f"driver {driver_id} lap {lap}: pit duration TUM {a} vs DB {b}")

        line = ", ".join(f"{key}={value}" for key, value in sorted(stats.items()))
        print(f"{gp_name}: {line}")
        if args.details:
            for problem in problems:
                print(f"    {problem}")
        totals.update(stats)

    print("\nTOTAL")
    for key, value in sorted(totals.items()):
        print(f"  {key}: {value}")


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    main()
