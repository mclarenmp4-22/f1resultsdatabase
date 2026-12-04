import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from updaters import update_chicanef1_start_times as updater


class _FakeSession:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False


class _FakeTimezoneFinder:
    def timezone_at(self, lat, lng):
        return "Europe/Zurich"


class ChicaneF1StartTimeTests(unittest.TestCase):
    def test_normalizes_source_and_database_grand_prix_names(self):
        self.assertEqual(
            updater.normalize_grand_prix_name("1950 Swiss Grand Prix"),
            updater.normalize_grand_prix_name("Swiss GP"),
        )

    def test_backfill_matches_event_name_and_replaces_imprecise_time(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "sessionresults.db"
            conn = sqlite3.connect(db_path)
            conn.executescript(
                """
                CREATE TABLE Circuits (
                    ID INTEGER PRIMARY KEY,
                    Latitude REAL,
                    Longitude REAL
                );
                CREATE TABLE GrandsPrix (
                    ID INTEGER PRIMARY KEY,
                    Season INTEGER,
                    GrandPrixName TEXT,
                    RoundNumber INTEGER,
                    Date TEXT,
                    DateInDateTime TEXT,
                    CircuitID INTEGER
                );
                CREATE TABLE Sessions (
                    ID INTEGER PRIMARY KEY,
                    GrandPrix TEXT,
                    SessionName TEXT,
                    SessionNumber INTEGER,
                    WasSessionCancelled BOOLEAN,
                    StartTimeTimestampUTC INTEGER,
                    EndTimeTimestampUTC INTEGER,
                    StartTimeTimestamp INTEGER,
                    EndTimeTimestamp INTEGER,
                    IfPreciseStartTime BOOLEAN,
                    StartTimeinDatetimeUTC TEXT,
                    EndTimeinDatetimeUTC TEXT,
                    StartTimeinDatetime TEXT,
                    EndTimeinDatetime TEXT,
                    SessionTimezone TEXT,
                    GrandPrixID INTEGER
                );
                INSERT INTO Circuits VALUES (1, 51.5, -0.1);
                INSERT INTO GrandsPrix VALUES (
                    1, 1950, '1950 Swiss Grand Prix', 4,
                    'Sunday, 4 June 1950', '1950-06-04', 1
                );
                INSERT INTO GrandsPrix VALUES (
                    2, 1950, '1950 Indianapolis 500', 3,
                    'Tuesday, 30 May 1950', '1950-05-30', 1
                );
                INSERT INTO Sessions (
                    ID, GrandPrix, SessionName, SessionNumber, WasSessionCancelled,
                    StartTimeTimestampUTC, StartTimeTimestamp, IfPreciseStartTime,
                    StartTimeinDatetimeUTC, StartTimeinDatetime, SessionTimezone, GrandPrixID
                ) VALUES (
                    1, '1950 Swiss Grand Prix', 'Race', 1, 0,
                    -618278400, -618278400, 0,
                    '1950-06-04T00:00:00+00:00', '1950-06-04T00:00:00+00:00',
                    'Europe/Zurich', 1
                );
                """
            )
            conn.commit()
            conn.close()

            with (
                patch.object(updater, "TimezoneFinder", _FakeTimezoneFinder),
                patch.object(updater, "_make_session", return_value=_FakeSession()),
                patch.object(
                    updater,
                    "fetch_season_race_urls_by_name",
                    return_value={"swiss": "race-url"},
                ),
                patch.object(updater, "scrape_race_start_time", return_value="14:00"),
            ):
                updater.update_start_times(db_path, seasons=[1950], delay=0)

            conn = sqlite3.connect(db_path)
            row = conn.execute(
                """SELECT StartTimeinDatetimeUTC, StartTimeinDatetime, SessionTimezone
                   FROM Sessions WHERE GrandPrixID = 1 AND SessionName = 'Race'"""
            ).fetchone()
            conn.close()

            self.assertEqual(
                row,
                (
                    "1950-06-04T13:00:00+00:00",
                    "1950-06-04T14:00:00+01:00",
                    "Europe/Zurich",
                ),
            )

            conn = sqlite3.connect(db_path)
            precision = conn.execute(
                "SELECT IfPreciseStartTime FROM Sessions WHERE GrandPrixID = 1 AND SessionName = 'Race'"
            ).fetchone()[0]
            conn.close()
            self.assertEqual(precision, 1)

            with (
                patch.object(updater, "TimezoneFinder", _FakeTimezoneFinder),
                patch.object(updater, "_make_session", return_value=_FakeSession()),
                patch.object(
                    updater,
                    "fetch_season_race_urls_by_name",
                    side_effect=AssertionError("precise start time should not be scraped again"),
                ),
                patch.object(
                    updater,
                    "scrape_race_start_time",
                    side_effect=AssertionError("precise start time should not be overwritten"),
                ),
            ):
                updater.update_start_times(db_path, seasons=[1950], delay=0)


if __name__ == "__main__":
    unittest.main()
