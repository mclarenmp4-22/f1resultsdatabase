"""Refresh formula1db.com schedule times and historical qualifying for one Grand Prix.

Usage:
    python updaters/update_schedules_and_old_qualifying_results.py "1961 Monaco Grand Prix"
    python updaters/update_schedules_and_old_qualifying_results.py "1961 Monaco Grand Prix" --dry-run
    python updaters/update_schedules_and_old_qualifying_results.py --season 1961
    python updaters/update_schedules_and_old_qualifying_results.py --seasons 1961-1982
    python updaters/update_schedules_and_old_qualifying_results.py --races "1961 Monaco Grand Prix" "1961 Dutch Grand Prix"

Schedules are available for every season. The separately classified
old qualifying sessions are available from 1961 through 1982. Overall qualifying
values are only filled where the existing database has no value, matching writedb.py.
From 2006 the Q1/Q2/Q3 segments of knockout qualifying are refreshed as well, along
with the SQ1/SQ2/SQ3 segments of sprint qualifying.
"""

import argparse
import datetime
import json
import sqlite3
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "sessionresults.db"
FIRST_OLD_QUALIFYING_SEASON = 1961
LAST_OLD_QUALIFYING_SEASON = 1982
FIRST_KNOCKOUT_SEASON = 2006
sys.path.insert(0, str(ROOT))

from scrapers.scrape_schedules_and_old_qualifying_results import ScQScraper


def normalize_name(name):
    if not name:
        return ""
    if name.lower() == "gianmaria bruni":
        return "gimmi bruni"
    if name.lower() == "zhou guanyu":
        return "guanyu zhou"
    return unicodedata.normalize("NFKD", name.lower()).encode("ascii", "ignore").decode("ascii").replace("-", " ")


def scq_time(text):
    text = text.strip()
    return None if text in ("", "-", "?") else text


def scq_gap(text):
    text = text.strip()
    return None if text in ("", "-", "?") else float(text.replace("+", ""))


def time_in_seconds(text):
    if not text:
        return None
    parts = text.split(":")
    if len(parts) == 3:
        hours, minutes, seconds = parts
        return round(int(hours) * 3600 + int(minutes) * 60 + float(seconds), 3)
    if len(parts) == 2:
        minutes, seconds = parts
        return round(int(minutes) * 60 + float(seconds), 3)
    if len(parts) == 1:
        try:
            return round(float(parts[0]), 3)
        except ValueError:
            return None
    return None


def find_entrant(cur, row, grand_prix_id, grand_prix_name):
    cur.execute(
        "SELECT rowid, driver, number, substituteorthirddriver FROM GrandPrixResults WHERE grandprixid = ?",
        (grand_prix_id,),
    )
    entrants = cur.fetchall()
    name = normalize_name(row["Driver"].replace("*", ""))
    matches = [entry for entry in entrants if normalize_name(entry[1].replace("*", "")) == name]
    if len(matches) > 1:
        matches = [entry for entry in matches if str(entry[2]) == row["No."]]
    if not matches:
        matches = [entry for entry in entrants if str(entry[2]) == row["No."] and not entry[3]]
    if len(matches) != 1:
        raise ValueError(f"Could not match qualifying row {row} to exactly one entrant in {grand_prix_name}")
    return matches[0][0]


def save_schedule(cur, gp, schedule):
    for scheduled in schedule:
        name = scheduled["session"]
        start_utc = datetime.datetime.fromisoformat(scheduled["start_utc"].replace("Z", "+00:00")) if scheduled["start_utc"] else None
        end_local = datetime.datetime.fromisoformat(scheduled["end_local"]) if scheduled["end_local"] else None
        end_utc = end_local.astimezone(datetime.timezone.utc) if end_local else None
        start_local = datetime.datetime.fromisoformat(scheduled["start_local"]) if scheduled["start_local"] else None
        cur.execute(
            "SELECT ID, SessionNumber FROM Sessions WHERE GrandPrixID = ? AND SessionName = ? ORDER BY ID LIMIT 1",
            (gp["id"], name),
        )
        existing = cur.fetchone()
        if existing:
            session_id, number = existing
        else:
            cur.execute("SELECT COALESCE(MAX(SessionNumber), 0) + 1 FROM Sessions WHERE GrandPrixID = ?", (gp["id"],))
            number = cur.fetchone()[0]
            session_id = None

        values = (
            gp["name"], name, number, int(scheduled["cancelled"]),
            int(start_utc.timestamp()) if start_utc else None,
            int(end_utc.timestamp()) if end_utc else None,
            int(start_utc.timestamp() + start_local.utcoffset().total_seconds()) if start_local else None,
            int(end_utc.timestamp() + end_local.utcoffset().total_seconds()) if end_local else None,
            1 if start_utc else 0, 0, 1 if end_utc else 0, 0,
            start_utc.isoformat(timespec="seconds") if start_utc else None,
            end_utc.isoformat(timespec="seconds") if end_utc else None,
            start_local.isoformat(timespec="seconds") if start_local else None,
            end_local.isoformat(timespec="seconds") if end_local else None, scheduled["timezone"], gp["id"],
        )
        if session_id is None:
            cur.execute(
                """INSERT INTO Sessions (GrandPrix, SessionName, SessionNumber, WasSessionCancelled,
                   StartTimeTimestampUTC, EndTimeTimestampUTC, StartTimeTimestamp, EndTimeTimestamp,
                   IfPreciseStartTime, IfApproximateStartTime, IfPreciseEndTime, IfApproximateEndTime,
                   StartTimeinDatetimeUTC, EndTimeinDatetimeUTC,
                   StartTimeinDatetime, EndTimeinDatetime, SessionTimezone, GrandPrixID)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", values,
            )
        else:
            cur.execute(
                """UPDATE Sessions SET GrandPrix=?, SessionName=?, SessionNumber=?, WasSessionCancelled=?,
                   StartTimeTimestampUTC=COALESCE(?, StartTimeTimestampUTC),
                   EndTimeTimestampUTC=COALESCE(?, EndTimeTimestampUTC),
                   StartTimeTimestamp=COALESCE(?, StartTimeTimestamp),
                   EndTimeTimestamp=COALESCE(?, EndTimeTimestamp),
                   IfPreciseStartTime=COALESCE(?, IfPreciseStartTime),
                   IfApproximateStartTime=COALESCE(?, IfApproximateStartTime),
                   IfPreciseEndTime=COALESCE(?, IfPreciseEndTime),
                   IfApproximateEndTime=COALESCE(?, IfApproximateEndTime),
                   StartTimeinDatetimeUTC=COALESCE(?, StartTimeinDatetimeUTC),
                   EndTimeinDatetimeUTC=COALESCE(?, EndTimeinDatetimeUTC),
                   StartTimeinDatetime=COALESCE(?, StartTimeinDatetime),
                   EndTimeinDatetime=COALESCE(?, EndTimeinDatetime),
                   SessionTimezone=COALESCE(?, SessionTimezone), GrandPrixID=? WHERE ID=?""",
                values + (session_id,),
            )


def apply_qualifying(cur, gp, qualifying, prefix="qualifying"):
    """prefix="sprint_qualifying" writes the SQ1/SQ2/SQ3 segments instead of Q1/Q2/Q3."""
    updated = 0
    for row in qualifying["overall"]:
        if "Driver_id" not in row:
            continue
        rowid = find_entrant(cur, row, gp["id"], gp["name"])
        lap_time = scq_time(row["Time"])
        values = {
            "qualifyingposition": int(row["Pos."]) if row["Pos."].isdigit() else None,
            "qualifyingtime": lap_time,
            "qualifyinggap": scq_time(row["Gap"]),
            "qualifyingtimeinseconds": time_in_seconds(lap_time),
            "qualifyinggapseconds": scq_gap(row["Gap"]),
            "qualifyinginterval": scq_gap(row["Interval"]),
        }
        cur.execute("SELECT qualifyingposition, qualifyingtime, qualifyinggap, qualifyingtimeinseconds, qualifyinggapseconds, qualifyinginterval FROM GrandPrixResults WHERE rowid=?", (rowid,))
        old = cur.fetchone()
        merged = tuple(previous if value is None else value for value, previous in zip(values.values(), old))
        if merged != old:
            cur.execute("""UPDATE GrandPrixResults SET qualifyingposition=?, qualifyingtime=?, qualifyinggap=?,
                qualifyingtimeinseconds=?, qualifyinggapseconds=?, qualifyinginterval=? WHERE rowid=?""", merged + (rowid,))
            updated += 1

    for number, rows in qualifying["sessions"].items():
        session_prefix = f"{prefix}{number}"
        columns = [f"{session_prefix}position", f"{session_prefix}time", f"{session_prefix}timeinseconds", f"{session_prefix}gap", f"{session_prefix}interval", f"{session_prefix}laps"]
        for row in rows:
            if "Driver_id" not in row:
                continue
            rowid = find_entrant(cur, row, gp["id"], gp["name"])
            lap_time = scq_time(row["Time"])
            values = {
                f"{session_prefix}position": int(row["Pos."]) if row["Pos."].isdigit() else None,
                f"{session_prefix}time": lap_time,
                f"{session_prefix}timeinseconds": time_in_seconds(lap_time),
                f"{session_prefix}gap": scq_gap(row["Gap"]),
                f"{session_prefix}interval": scq_gap(row["Interval"]),
                f"{session_prefix}laps": int(row["Laps"]) if row.get("Laps", "").isdigit() else None,
            }
            cur.execute(f"SELECT {', '.join(columns)} FROM GrandPrixResults WHERE rowid=?", (rowid,))
            old = cur.fetchone()
            stored = dict(zip(columns, old))
            # The session leader has no gap on formula1db.com; keep the one already stored.
            if values[f"{session_prefix}gap"] is None:
                values[f"{session_prefix}gap"] = stored[f"{session_prefix}gap"]
            values = tuple(values[column] for column in columns)
            if values != old:
                cur.execute(f"UPDATE GrandPrixResults SET {', '.join(c + '=?' for c in columns)} WHERE rowid=?", values + (rowid,))
                updated += 1
    return updated


def select_grands_prix(cur, race_names, seasons):
    if race_names:
        selected = []
        for name in race_names:
            cur.execute("SELECT ID, GrandPrixName, Season, RoundNumber FROM GrandsPrix WHERE GrandPrixName = ?", (name,))
            match = cur.fetchone()
            if not match:
                raise ValueError(f"Grand Prix {name!r} not found in GrandsPrix.")
            selected.append(match)
        return selected

    if seasons:
        first, last = seasons
        cur.execute(
            "SELECT ID, GrandPrixName, Season, RoundNumber FROM GrandsPrix WHERE Season BETWEEN ? AND ? ORDER BY Season, RoundNumber, ID",
            (first, last),
        )
        selected = cur.fetchall()
        if not selected:
            raise ValueError(f"No GrandsPrix found for seasons {first}-{last}.")
        return selected

    cur.execute(
        "SELECT ID, GrandPrixName, Season, RoundNumber FROM GrandsPrix WHERE Season = ? ORDER BY RoundNumber, ID",
        (LAST_OLD_QUALIFYING_SEASON,),
    )
    raise ValueError("Choose race names, --season YEAR, or --seasons FIRST-LAST.")


def main():
    parser = argparse.ArgumentParser(description="Refresh formula1db.com schedule times and old qualifying for one or more Grands Prix.")
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--races", nargs="+", metavar="RACE", help="one or more exact Grand Prix names as stored in GrandsPrix")
    selection.add_argument("--season", type=int, metavar="YEAR", help="refresh every Grand Prix in one season")
    selection.add_argument("--seasons", metavar="FIRST-LAST", help="refresh every Grand Prix in an inclusive season range")
    parser.add_argument("--dry-run", action="store_true", help="scrape and show changes, then roll back")
    parser.add_argument("--db", type=Path, default=DB_PATH, help="path to the database file")
    parser.add_argument(
        "--continue-on-error",
        action="store_true",
        help="roll back a failed Grand Prix, keep prior commits, and continue with the next one",
    )
    parser.add_argument(
        "--failure-report",
        type=Path,
        help="write one line per failed Grand Prix to this file",
    )
    parser.add_argument("--summary-file", type=Path, help="write JSON counts for the completed backfill")
    parser.add_argument(
        "--max-consecutive-errors",
        type=int,
        help="stop after this many consecutive Grand Prix failures",
    )
    args = parser.parse_args()
    if args.max_consecutive_errors is not None and args.max_consecutive_errors < 1:
        parser.error("--max-consecutive-errors must be at least 1")
    if not args.db.exists():
        raise FileNotFoundError(f"{args.db} does not exist.")

    conn = sqlite3.connect(str(args.db))
    cur = conn.cursor()
    seasons = None
    if args.season is not None:
        seasons = (args.season, args.season)
    elif args.seasons:
        parts = args.seasons.split("-")
        if len(parts) != 2 or not all(part.isdigit() for part in parts):
            parser.error("--seasons must be an inclusive range such as 1961-1982")
        seasons = tuple(map(int, parts))
        if seasons[0] > seasons[1]:
            parser.error("--seasons range start must be no later than its end")

    gps = [
        {"id": row[0], "name": row[1], "season": row[2], "round": row[3]}
        for row in select_grands_prix(cur, args.races, seasons)
    ]
    for gp in gps:
        if gp["round"] is None:
            raise ValueError(f"{gp['name']} has no RoundNumber in the database.")

    print(f"Preparing to refresh {len(gps)} Grand Prix weekends.")
    scraper = None
    previous_gp = None
    failures = []
    completed = 0
    consecutive_errors = 0
    stopped_early = False
    try:
        if args.dry_run:
            cur.execute("BEGIN")
        for gp in gps:
            try:
                if args.dry_run:
                    cur.execute("SAVEPOINT grand_prix")
                else:
                    cur.execute("BEGIN")
                consecutive = (
                    scraper is not None
                    and previous_gp["season"] == gp["season"]
                    and previous_gp["round"] + 1 == gp["round"]
                )
                if consecutive:
                    race_url = scraper.go_to_next_race()
                    if race_url is None:
                        raise RuntimeError(
                            f"formula1db.com has no race after {previous_gp['season']} "
                            f"round {previous_gp['round']}."
                        )
                else:
                    if scraper is not None:
                        scraper.close_session()
                        scraper = None
                    scraper = ScQScraper()
                    scraper.launch(gp["season"], gp["round"], gp["name"])

                if f"/races/{gp['season']}-" not in scraper.race_page:
                    raise RuntimeError(
                        f"Expected a {gp['season']} race page for round {gp['round']}, "
                        f"got {scraper.race_page}"
                    )
                schedule = scraper.scrape_schedule()
                print(f"Refreshing {len(schedule)} scheduled sessions for {gp['name']}.")
                save_schedule(cur, gp, schedule)
                if FIRST_OLD_QUALIFYING_SEASON <= gp["season"] <= LAST_OLD_QUALIFYING_SEASON:
                    qualifying = scraper.scrape_qualifying(schedule=schedule)
                    changed = apply_qualifying(cur, gp, qualifying)
                    print(f"Refreshed historical qualifying values in {changed} entrant rows.")
                elif gp["season"] >= FIRST_KNOCKOUT_SEASON:
                    qualifying = scraper.scrape_qualifying(schedule=schedule, overall=False)
                    changed = apply_qualifying(cur, gp, qualifying)
                    print(f"Refreshed Q1/Q2/Q3 values in {changed} entrant rows.")
                    sprint_qualifying = scraper.scrape_sprint_qualifying(schedule=schedule)
                    changed = apply_qualifying(cur, gp, sprint_qualifying, prefix="sprint_qualifying")
                    print(f"Refreshed SQ1/SQ2/SQ3 values in {changed} entrant rows.")
                else:
                    print(
                        f"{gp['season']} is outside the {FIRST_OLD_QUALIFYING_SEASON}-"
                        f"{LAST_OLD_QUALIFYING_SEASON} old qualifying range; qualifying was skipped."
                    )
                if args.dry_run:
                    cur.execute("RELEASE grand_prix")
                else:
                    conn.commit()
                completed += 1
                consecutive_errors = 0
                previous_gp = gp
            except Exception as exc:
                if args.dry_run:
                    cur.execute("ROLLBACK TO grand_prix")
                    cur.execute("RELEASE grand_prix")
                else:
                    conn.rollback()
                message = f"{gp['name']}: {type(exc).__name__}: {exc}"
                failures.append(message)
                print(f"FAILED {message}", file=sys.stderr)
                if scraper is not None:
                    try:
                        scraper.close_session()
                    except Exception as close_exc:
                        cleanup_message = (
                            f"Browser cleanup after {gp['name']} also failed: "
                            f"{type(close_exc).__name__}: {close_exc}"
                        )
                        failures.append(cleanup_message)
                        print(cleanup_message, file=sys.stderr)
                scraper = None
                previous_gp = None
                consecutive_errors += 1
                if (
                    args.continue_on_error
                    and args.max_consecutive_errors is not None
                    and consecutive_errors >= args.max_consecutive_errors
                ):
                    stopped_early = True
                    print(
                        f"Stopping after {consecutive_errors} consecutive Grand Prix failures.",
                        file=sys.stderr,
                    )
                    break
                if not args.continue_on_error:
                    raise
        if args.dry_run:
            conn.rollback()
    finally:
        try:
            if scraper is not None:
                scraper.close_session()
        finally:
            conn.close()

    if args.dry_run:
        print("DRY RUN: database changes rolled back.")
    else:
        print(f"Committed schedule and qualifying updates for {completed} Grand Prix weekends.")

    if args.failure_report:
        args.failure_report.parent.mkdir(parents=True, exist_ok=True)
        args.failure_report.write_text("\n".join(failures) + ("\n" if failures else ""), encoding="utf-8")
    if args.summary_file:
        args.summary_file.parent.mkdir(parents=True, exist_ok=True)
        args.summary_file.write_text(
            json.dumps(
                {
                    "selected": len(gps),
                    "completed": completed,
                    "errors": len(failures),
                    "stopped_early": stopped_early,
                }
            )
            + "\n",
            encoding="utf-8",
        )
    if failures:
        print(f"Backfill finished with {len(failures)} errors; see the failure report and logs.")
        return 1
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    raise SystemExit(main())
