"""Load gap, interval, SC/VSC phases and race tyres for 2014-2017 from the TUMFTM f1-timing-database.

Usage:
    python updaters/update_tum_timing.py --seasons 2014-2017 --dry-run
    python updaters/update_tum_timing.py --season 2016
    python updaters/update_tum_timing.py --races "2016 Australian Grand Prix" --tum path/to/F1_timingdata_2014_2019.sqlite
    python updaters/update_tum_timing.py --seasons 2014-2017 --tyre-age

The TUM file is not part of this repository: download F1_timingdata_2014_2019.sqlite from
https://github.com/TUMFTM/f1-timing-database and give its path with --tum or F1_TUM_DATABASE.
It is licensed CC BY-NC-SA 3.0 (see scrapers/tum_timing.py and THIRD_PARTY_NOTICES.md).

Writes HistoricalRaceTiming and VSC_SC_Phases (replacing any rows of the race), and fills the empty
TyreCompound and StintNumber of the race laps in LapByLap. Tyres already stored (for example from
motorsport.com) are never overwritten; where TUM disagrees it is reported. A driver whose LapByLap
lap times differ from TUM's is reported and left untouched. TUM's tyre age is modelled, so TyreAge is
only filled with --tyre-age.

Use --dry-run first: it does everything, prints the report and rolls the changes back.
"""

import argparse
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "sessionresults.db"
sys.path.insert(0, str(ROOT))

from scrapers import tum_timing


def main():
    parser = argparse.ArgumentParser(description="Load 2014-2017 timing from the TUMFTM f1-timing-database.")
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--races", nargs="+", metavar="RACE", help="one or more exact Grand Prix names as stored in GrandsPrix")
    selection.add_argument("--season", type=int, metavar="YEAR", help="every Grand Prix in one season")
    selection.add_argument("--seasons", metavar="FIRST-LAST", help="every Grand Prix in an inclusive season range")
    parser.add_argument("--tum", metavar="PATH", help=f"F1_timingdata_2014_2019.sqlite (default: {tum_timing.ENV_VAR})")
    parser.add_argument("--tyre-age", action="store_true", help="also fill empty TyreAge from TUM's modelled tyre age")
    parser.add_argument("--details", action="store_true", help="list every compound that disagrees with the stored one")
    parser.add_argument("--dry-run", action="store_true", help="load and report, then roll back")
    args = parser.parse_args()
    if not DB_PATH.exists():
        raise FileNotFoundError(f"{DB_PATH} does not exist.")

    tum = tum_timing.open_tum(args.tum)
    conn = sqlite3.connect(str(DB_PATH))
    cur = conn.cursor()
    if args.races:
        gps = []
        for name in args.races:
            cur.execute("SELECT ID, GrandPrixName, Season FROM GrandsPrix WHERE GrandPrixName = ?", (name,))
            match = cur.fetchone()
            if not match:
                raise ValueError(f"Grand Prix {name!r} not found in GrandsPrix.")
            gps.append(match)
    else:
        if args.season is not None:
            first = last = args.season
        else:
            parts = args.seasons.split("-")
            if len(parts) != 2 or not all(part.isdigit() for part in parts):
                parser.error("--seasons must be an inclusive range such as 2014-2017")
            first, last = map(int, parts)
        cur.execute("SELECT ID, GrandPrixName, Season FROM GrandsPrix WHERE Season BETWEEN ? AND ? ORDER BY ID", (first, last))
        gps = cur.fetchall()
        if not gps:
            raise ValueError(f"No GrandsPrix found for seasons {first}-{last}.")

    totals = {"timing_rows": 0, "phases": 0, "filled": 0, "agree": 0, "disagree": 0, "not_loaded": 0, "laps_without_tum": 0}
    for grandprix_id, name, season in gps:
        report = tum_timing.save_tum_timing(cur, tum, grandprix_id, name, season, with_tyre_age=args.tyre_age)
        print(f"{name}: {report['timing_rows']} timing rows, {report['phases']} SC/VSC phases, tyres filled on {report['filled']} laps "
              f"({report['agree']} agree with stored, {len(report['disagree'])} disagree, {report['laps_without_tum']} laps not in TUM).")
        for driver, reason in report["not_loaded"]:
            print(f"  NOT LOADED: {driver} - {reason}.")
        if args.details:
            for driver, lap, stored, theirs in report["disagree"]:
                print(f"  DISAGREE: {driver} lap {lap}: stored {stored}, TUM {theirs}")
        for key in totals:
            totals[key] += len(report[key]) if isinstance(report[key], list) else report[key]

    print(f"\nTotal over {len(gps)} Grands Prix: " + ", ".join(f"{key}={value}" for key, value in totals.items()))
    if args.dry_run:
        conn.rollback()
        print("DRY RUN: database changes rolled back.")
    else:
        conn.commit()
        print(f"Committed TUM timing for {len(gps)} Grands Prix.")
    conn.close()


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    main()
