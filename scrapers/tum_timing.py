"""
Gap, interval, SC/VSC phases and race tyres for 2014-2017 from the TUMFTM f1-timing-database.

TUMFTM/f1-timing-database (https://github.com/TUMFTM/f1-timing-database) is a SQLite file with
lap-by-lap race data for 2014-2019, built on the Ergast API. It is an OPTIONAL local input: this
repository does not contain or distribute it. Point the environment variable F1_TUM_DATABASE at
F1_timingdata_2014_2019.sqlite to use it.

Licence: the TUM data is CC BY-NC-SA 3.0 and its authors ask for attribution (see
THIRD_PARTY_NOTICES.md). That may not be compatible with the ODbL this database is released under,
so do not put TUM-derived rows into a database you redistribute until that is settled (issue #7).

Usage:
    save_tum_timing(cur, open_tum(), grandprix_id, "2016 Australian Grand Prix", 2016)

What it writes for one Grand Prix:
  * HistoricalRaceTiming: elapsed race time, gap to the leader and interval per driver per lap.
  * VSC_SC_Phases: the Safety Car and Virtual Safety Car phases (TUM tells them apart).
  * LapByLap.TyreCompound and LapByLap.StintNumber of the race laps, only where they are empty,
    so tyres already placed from motorsport.com (scrape_tyre_history.py) are never overwritten.
    LapByLap.TyreAge too when with_tyre_age is set (see below).

Things to know about the TUM data:
  * Compounds are absolute names (A1 = hardest of the season); COMPOUNDS maps them per season.
  * Its tyre age is modelled, not observed: top-10 starters are given 2 laps of age at the start and
    every set fitted at a pit stop counts as new. Real used sets are therefore under-aged, so
    TyreAge is only written when asked for.
  * "gap" is the driver's elapsed race time at the end of lap n minus the leader's at the end of the
    same lap n, and "interval" is the same against the car directly ahead. For a lapped car that is
    not the "+1 lap" of the official classification.
  * Car numbers are unreliable (one per driver for all six seasons; Vettel raced as 1 in 2014 and as 5
    after), so drivers are matched by name.
  * In a few races LapByLap has lap times attached to the wrong driver (2015 Spain, 2015 Belgium,
    2016 Singapore, 2017 Brazil, and one or two laps of 2014 Brazil and 2017 United States). TUM's
    per-driver lap sums equal the official race times there. A driver whose lap times differ from
    TUM's is skipped for tyres instead of getting tyres that belong to someone else's laps.
"""

import functools
import os
import sqlite3
import unicodedata
from collections import defaultdict
from datetime import datetime
from pathlib import Path

FIRST_SEASON = 2014
LAST_SEASON = 2017
ENV_VAR = "F1_TUM_DATABASE"
LAP_TIME_TOLERANCE = 0.002  # seconds

COMPOUNDS = {
    2014: {"A1": "HARD", "A2": "MEDIUM", "A3": "SOFT", "A4": "SUPERSOFT"},
    2015: {"A1": "HARD", "A2": "MEDIUM", "A3": "SOFT", "A4": "SUPERSOFT"},
    2016: {"A1": "HARD", "A2": "MEDIUM", "A3": "SOFT", "A4": "SUPERSOFT", "A5": "ULTRASOFT"},
    2017: {"A1": "HARD", "A2": "MEDIUM", "A3": "SOFT", "A4": "SUPERSOFT", "A5": "ULTRASOFT"},
}
for _names in COMPOUNDS.values():
    _names.update({"I": "INTERMEDIATE", "W": "WET"})

TABLE_NAMES = ["HistoricalRaceTiming", "VSC_SC_Phases"]

TABLES_DDL = ['''CREATE TABLE IF NOT EXISTS HistoricalRaceTiming (
    GrandPrix TEXT,
    Number INTEGER,
    Driver TEXT,
    Lap INTEGER,
    RaceTimeInSeconds REAL,
    GapToLeaderInSeconds REAL,
    IntervalInSeconds REAL,
    SessionID INTEGER,
    GrandPrixID INTEGER,
    DriverID INTEGER,
    FOREIGN KEY (SessionID) REFERENCES Sessions(ID),
    FOREIGN KEY (GrandPrixID) REFERENCES GrandsPrix(ID),
    FOREIGN KEY (DriverID) REFERENCES Drivers(ID)
)''', '''CREATE TABLE IF NOT EXISTS VSC_SC_Phases (
    GrandPrix TEXT,
    PhaseNumber INTEGER,
    PhaseType TEXT,
    StartLap INTEGER,
    EndLap INTEGER,
    StartRaceTimeInSeconds REAL,
    EndRaceTimeInSeconds REAL,
    StartRaceProgress REAL,
    EndRaceProgress REAL,
    SessionID INTEGER,
    GrandPrixID INTEGER,
    FOREIGN KEY (SessionID) REFERENCES Sessions(ID),
    FOREIGN KEY (GrandPrixID) REFERENCES GrandsPrix(ID)
)''']


def ensure_tables(cur):
    """Creates the two tables when the database was built before they existed (reset.py also calls this)."""
    for ddl in TABLES_DDL:
        cur.execute(ddl)


def is_configured():
    return bool(os.environ.get(ENV_VAR))


@functools.lru_cache(maxsize=None)
def open_tum(path=None):
    """Opens the TUM database read-only; the path comes from F1_TUM_DATABASE when not given."""
    path = path or os.environ.get(ENV_VAR)
    if not path:
        raise RuntimeError(f"Set {ENV_VAR} to the path of F1_timingdata_2014_2019.sqlite (or pass --tum).")
    if not Path(path).exists():
        raise FileNotFoundError(path)
    return sqlite3.connect(f"file:{Path(path).resolve().as_posix()}?mode=ro", uri=True, check_same_thread=False)


def normalise(name):
    """Lower case without accents or a Jr/Jnr suffix: "Räikkönen" = "Raikkonen", "Sainz Jnr" = "Sainz"."""
    words = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower().split()
    return " ".join(word for word in words if word not in ("jr", "jr.", "jnr", "jnr."))


def parse_gp_date(text):
    """GrandsPrix.Date is stored as "Sunday, 16 March 2014"; TUM has "2014-03-16"."""
    return datetime.strptime(text, "%A, %d %B %Y").date().isoformat()


def save_tum_timing(cur, tum, grandprix_id, grand_prix_name, season, with_tyre_age=False):
    """
    Loads one Grand Prix from the TUM database (see the module docstring). Raises when the race or
    a driver cannot be matched. Returns a report:
        timing_rows, phases:  rows written to HistoricalRaceTiming and VSC_SC_Phases
        filled:               race laps whose TyreCompound was empty and now has one
        agree / disagree:     laps whose stored compound equals / differs from TUM's (not overwritten;
                              "disagree" lists (driver, lap, stored, TUM))
        not_loaded:           (driver, reason) for drivers whose tyres were left untouched
        laps_without_tum:     LapByLap race laps TUM has no row for (tyres left empty)
    """
    if not FIRST_SEASON <= season <= LAST_SEASON:
        raise ValueError(f"TUM data is used for {FIRST_SEASON}-{LAST_SEASON}; {grand_prix_name} is {season}.")
    names = COMPOUNDS[season]

    cur.execute("SELECT Date FROM GrandsPrix WHERE ID = ?", (grandprix_id,))
    date = parse_gp_date(cur.fetchone()[0])
    race = tum.execute("SELECT id FROM races WHERE season = ? AND date = ?", (season, date)).fetchone()
    if race is None:
        raise LookupError(f"TUM has no race on {date} for {grand_prix_name}.")
    race_id = race[0]

    cur.execute("SELECT ID FROM Sessions WHERE GrandPrixID = ? AND SessionName = 'Race'", (grandprix_id,))
    session = cur.fetchone()
    if session is None:
        raise LookupError(f"{grand_prix_name} has no Race session in Sessions.")
    session_id = session[0]

    cur.execute("SELECT driverid, number, driver FROM GrandPrixResults WHERE grandprixid = ?", (grandprix_id,))
    entrants = {normalise(driver): (driver_id, number, driver) for driver_id, number, driver in cur.fetchall()}
    tum_names = {i: (normalise(name), name) for i, name in tum.execute("SELECT id, name FROM drivers")}

    laps = defaultdict(dict)       # driver_id -> lap -> (laptime, compound, tireage)
    pit_laps = defaultdict(list)   # driver_id -> laps with a pit stop
    timing = []
    for tum_driver_id, lap, laptime, racetime, gap, interval, compound, tire_age, pit_in in tum.execute(
            "SELECT driver_id, lapno, laptime, racetime, gap, interval, compound, tireage, pitintime "
            "FROM laps WHERE race_id = ? AND lapno >= 1 ORDER BY driver_id, lapno", (race_id,)):
        key, tum_name = tum_names[tum_driver_id]
        if key not in entrants:
            raise LookupError(f"TUM driver {tum_name!r} has no GrandPrixResults row in {grand_prix_name}.")
        driver_id, number, driver = entrants[key]
        laps[driver_id][lap] = (laptime, names[compound], tire_age)
        if pit_in is not None:
            pit_laps[driver_id].append(lap)
        timing.append((grand_prix_name, number, driver, lap, racetime, gap, interval, session_id, grandprix_id, driver_id))

    ensure_tables(cur)
    cur.execute("DELETE FROM HistoricalRaceTiming WHERE GrandPrixID = ?", (grandprix_id,))
    cur.executemany(
        "INSERT INTO HistoricalRaceTiming (GrandPrix, Number, Driver, Lap, RaceTimeInSeconds, GapToLeaderInSeconds, "
        "IntervalInSeconds, SessionID, GrandPrixID, DriverID) VALUES (?,?,?,?,?,?,?,?,?,?)", timing)

    cur.execute("DELETE FROM VSC_SC_Phases WHERE GrandPrixID = ?", (grandprix_id,))
    phases = [(grand_prix_name, number, kind, start_lap, end_lap, start_time, end_time, start_progress, end_progress, session_id, grandprix_id)
              for number, (kind, start_lap, end_lap, start_time, end_time, start_progress, end_progress) in enumerate(tum.execute(
                  "SELECT type, startlap, endlap, startracetime, endracetime, startraceprog, endraceprog "
                  "FROM fcyphases WHERE race_id = ? ORDER BY startracetime", (race_id,)), start=1)]
    cur.executemany(
        "INSERT INTO VSC_SC_Phases (GrandPrix, PhaseNumber, PhaseType, StartLap, EndLap, StartRaceTimeInSeconds, "
        "EndRaceTimeInSeconds, StartRaceProgress, EndRaceProgress, SessionID, GrandPrixID) VALUES (?,?,?,?,?,?,?,?,?,?,?)", phases)

    report = {"timing_rows": len(timing), "phases": len(phases), "filled": 0, "agree": 0, "disagree": [],
              "not_loaded": [], "laps_without_tum": 0}
    cur.execute("SELECT rowid, DriverID, Driver, Lap, TimeInSeconds, TyreCompound FROM LapByLap "
                "WHERE GrandPrixID = ? AND Session = 'Race'", (grandprix_id,))
    db_laps = defaultdict(list)
    for rowid, driver_id, driver, lap, seconds, compound in cur.fetchall():
        db_laps[driver_id].append((rowid, driver, lap, seconds, compound))

    for driver_id, rows in db_laps.items():
        driver = rows[0][1]
        tum_laps = laps.get(driver_id)
        if not tum_laps:
            report["not_loaded"].append((driver, "no laps in TUM"))
            continue
        differing = sum(1 for _, _, lap, seconds, _ in rows
                        if lap in tum_laps and seconds is not None and tum_laps[lap][0] is not None
                        and abs(seconds - tum_laps[lap][0]) > LAP_TIME_TOLERANCE)
        if differing:
            report["not_loaded"].append((driver, f"{differing} lap times differ from TUM (LapByLap may hold another driver's laps)"))
            continue
        for rowid, _, lap, _, stored in rows:
            if lap not in tum_laps:
                report["laps_without_tum"] += 1
                continue
            _, compound, tire_age = tum_laps[lap]
            if stored is None:
                report["filled"] += 1
            elif stored == compound:
                report["agree"] += 1
            else:
                report["disagree"].append((driver, lap, stored, compound))
            stint = 1 + sum(stop < lap for stop in pit_laps[driver_id])  # same count as PitStopSummary: every pit lane visit
            cur.execute("UPDATE LapByLap SET TyreCompound = COALESCE(TyreCompound, ?), StintNumber = COALESCE(StintNumber, ?) WHERE rowid = ?",
                        (compound, stint, rowid))
            if with_tyre_age and stored in (None, compound):  # TUM's age belongs to TUM's compound, not to a different stored one
                cur.execute("UPDATE LapByLap SET TyreAge = COALESCE(TyreAge, ?) WHERE rowid = ?", (tire_age, rowid))
    return report
