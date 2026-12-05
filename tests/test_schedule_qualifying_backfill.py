import sqlite3
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

seleniumbase = types.ModuleType("seleniumbase")
seleniumbase.sb_cdp = types.SimpleNamespace()
with patch.dict(sys.modules, {"seleniumbase": seleniumbase}):
    from updaters import update_schedules_and_old_qualifying_results as updater


class _FakeScraper:
    def __init__(self, fail_on_schedule_call=None):
        self.fail_on_schedule_call = fail_on_schedule_call
        self.schedule_calls = 0
        self.race_page = None

    def launch(self, season, round_number, grand_prix_name=None):
        self.race_page = f"https://www.formula1db.com/races/{season}-test-{round_number}"

    def go_to_next_race(self):
        self.race_page = "https://www.formula1db.com/races/1961-test-2"
        return self.race_page

    def scrape_schedule(self):
        self.schedule_calls += 1
        if self.fail_on_schedule_call == self.schedule_calls:
            raise RuntimeError("temporary source error")
        return [
            {
                "session": "Race",
                "start_utc": None,
                "end_local": None,
                "start_local": None,
                "cancelled": False,
                "timezone": None,
            }
        ]

    def scrape_qualifying(self, schedule):
        return {"overall": [], "sessions": {}}

    def close_session(self):
        pass


class _RaceIndexBrowser:
    def __init__(self):
        self.current_url = ""
        self.solve_calls = 0

    def goto(self, url):
        self.current_url = url

    def sleep(self, seconds):
        pass

    def solve_captcha(self):
        self.solve_calls += 1

    def evaluate(self, script):
        if "querySelectorAll('a[href]')" in script:
            return '[{"href":"https://www.formula1db.com/races/1961-monaco-grand-prix","text":"1961 Monaco Grand Prix"}]'
        if "header_next" in script:
            return None
        return False

    def get_current_url(self):
        return self.current_url

    def scroll_by_y(self, amount):
        pass


class ScheduleQualifyingBackfillTests(unittest.TestCase):
    def test_launch_uses_the_matching_race_link_after_solver_wait(self):
        scraper = updater.ScQScraper.__new__(updater.ScQScraper)
        scraper.sb = _RaceIndexBrowser()
        scraper.launched = False
        scraper.current_page = None
        scraper.race_page = None
        scraper.next_page = None

        scraper.launch(1961, 1, "1961 Monaco Grand Prix")

        self.assertEqual(scraper.race_page, "https://www.formula1db.com/races/1961-monaco-grand-prix")
        self.assertEqual(scraper.sb.solve_calls, 2)

    def test_continues_after_race_error_and_keeps_only_successful_race_changes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "sessionresults.db"
            report_path = Path(temp_dir) / "failures.txt"
            summary_path = Path(temp_dir) / "summary.json"
            conn = sqlite3.connect(db_path)
            conn.executescript(
                """
                CREATE TABLE GrandsPrix (
                    ID INTEGER PRIMARY KEY,
                    GrandPrixName TEXT,
                    Season INTEGER,
                    RoundNumber INTEGER
                );
                CREATE TABLE Sessions (
                    ID INTEGER PRIMARY KEY AUTOINCREMENT,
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
                INSERT INTO GrandsPrix VALUES
                    (1, '1961 First Grand Prix', 1961, 1),
                    (2, '1961 Second Grand Prix', 1961, 2),
                    (3, '1961 Third Grand Prix', 1961, 3);
                """
            )
            conn.close()
            scrapers = [
                _FakeScraper(fail_on_schedule_call=2),
                _FakeScraper(),
            ]

            with patch.object(updater, "ScQScraper", side_effect=scrapers), patch(
                "sys.argv",
                [
                    "update_schedules_and_old_qualifying_results.py",
                    "--seasons",
                    "1961-1961",
                    "--db",
                    str(db_path),
                    "--continue-on-error",
                    "--failure-report",
                    str(report_path),
                    "--summary-file",
                    str(summary_path),
                ],
            ):
                result = updater.main()

            self.assertEqual(result, 1)
            conn = sqlite3.connect(db_path)
            self.assertEqual(
                conn.execute("SELECT GrandPrixID FROM Sessions ORDER BY GrandPrixID").fetchall(),
                [(1,), (3,)],
            )
            conn.close()
            self.assertIn("1961 Second Grand Prix: RuntimeError: temporary source error", report_path.read_text())
            self.assertEqual(
                summary_path.read_text(),
                '{"selected": 3, "completed": 2, "errors": 1, "stopped_early": false}\n',
            )

    def test_stops_after_configured_consecutive_failures_and_writes_summary(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "sessionresults.db"
            report_path = Path(temp_dir) / "failures.txt"
            summary_path = Path(temp_dir) / "summary.json"
            conn = sqlite3.connect(db_path)
            conn.executescript(
                """
                CREATE TABLE GrandsPrix (
                    ID INTEGER PRIMARY KEY,
                    GrandPrixName TEXT,
                    Season INTEGER,
                    RoundNumber INTEGER
                );
                CREATE TABLE Sessions (
                    ID INTEGER PRIMARY KEY AUTOINCREMENT,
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
                INSERT INTO GrandsPrix VALUES
                    (1, '1961 First Grand Prix', 1961, 1),
                    (2, '1961 Second Grand Prix', 1961, 2),
                    (3, '1961 Third Grand Prix', 1961, 3);
                """
            )
            conn.close()
            scrapers = [_FakeScraper(fail_on_schedule_call=1) for _ in range(3)]

            with patch.object(updater, "ScQScraper", side_effect=scrapers), patch(
                "sys.argv",
                [
                    "update_schedules_and_old_qualifying_results.py",
                    "--seasons",
                    "1961-1961",
                    "--db",
                    str(db_path),
                    "--continue-on-error",
                    "--max-consecutive-errors",
                    "2",
                    "--failure-report",
                    str(report_path),
                    "--summary-file",
                    str(summary_path),
                ],
            ):
                result = updater.main()

            self.assertEqual(result, 1)
            self.assertEqual(
                summary_path.read_text(),
                '{"selected": 3, "completed": 0, "errors": 2, "stopped_early": true}\n',
            )
            self.assertEqual(len(report_path.read_text().splitlines()), 2)
            conn = sqlite3.connect(db_path)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM Sessions").fetchone()[0], 0)
            conn.close()

    def test_dry_run_rolls_back_all_successful_races(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "sessionresults.db"
            conn = sqlite3.connect(db_path)
            conn.executescript(
                """
                CREATE TABLE GrandsPrix (
                    ID INTEGER PRIMARY KEY,
                    GrandPrixName TEXT,
                    Season INTEGER,
                    RoundNumber INTEGER
                );
                CREATE TABLE Sessions (
                    ID INTEGER PRIMARY KEY AUTOINCREMENT,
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
                INSERT INTO GrandsPrix VALUES (1, '1961 First Grand Prix', 1961, 1);
                """
            )
            conn.close()
            fake = _FakeScraper()

            with patch.object(updater, "ScQScraper", return_value=fake), patch(
                "sys.argv",
                [
                    "update_schedules_and_old_qualifying_results.py",
                    "--season",
                    "1961",
                    "--db",
                    str(db_path),
                    "--dry-run",
                ],
            ):
                result = updater.main()

            self.assertEqual(result, 0)
            conn = sqlite3.connect(db_path)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM Sessions").fetchone()[0], 0)
            conn.close()


if __name__ == "__main__":
    unittest.main()
