import unittest

from bs4 import BeautifulSoup

from scrapers.pitwall_lap_times import (
    assign_pitwall_comparison_times,
    map_pitwall_driver_names,
)


def normalize_name(name):
    return name.lower().replace("-", " ").replace("é", "e")


def parse_time(time_text):
    minutes, seconds = time_text.split(":")
    return int(minutes) * 60 + float(seconds)


class PitwallDriverMappingTests(unittest.TestCase):
    def test_driver_ids_are_resolved_by_name_not_selector_order(self):
        options = BeautifulSoup("""
            <span data-id="892">Will Stevens</span>
            <span data-id="811">Roberto Merhi</span>
            <span data-id="672">Carlos Sainz Jr.</span>
        """, "html.parser").find_all("span")
        resolved = {
            "MER": {"driver": "Will Stevens"},
            "STE": {"driver": "Roberto Merhi"},
            "SAI": {"driver": "Carlos Sainz"},
        }

        self.assertEqual(
            map_pitwall_driver_names(options, resolved, normalize_name),
            {
                "892": "Will Stevens",
                "811": "Roberto Merhi",
                "672": "Carlos Sainz",
            },
        )

    def test_unmatched_pitwall_driver_fails_loudly(self):
        options = BeautifulSoup(
            '<span data-id="1">Unknown Driver</span>', "html.parser"
        ).find_all("span")

        with self.assertRaisesRegex(ValueError, "Could not match Pitwall driver"):
            map_pitwall_driver_names(options, {"A": {"driver": "Known Driver"}}, normalize_name)


class PitwallTimeAssignmentTests(unittest.TestCase):
    def test_times_follow_selected_driver_ids_not_position_labels(self):
        output = [
            {"driver": "Will Stevens", "lap": 1, "position": 19},
            {"driver": "Roberto Merhi", "lap": 1, "position": 20},
        ]
        lap_rows = BeautifulSoup("""
            <div class="lap">
              <div class="main-driver">
                <div class="position"><span class="label">20th</span></div>
                <div class="time">1:48.007</div>
              </div>
              <div class="lap-number-delta"><div class="lap-number">Lap 1</div></div>
              <div class="compare-driver">
                <div class="time">1:47.600</div>
                <div class="position"><span class="label">19th</span></div>
              </div>
            </div>
        """, "html.parser").find_all("div", class_="lap")

        assign_pitwall_comparison_times(
            output, lap_rows, "Will Stevens", "Roberto Merhi", parse_time
        )

        self.assertEqual(output[0]["time"], "1:48.007")
        self.assertEqual(output[0]["time_in_seconds"], 108.007)
        self.assertEqual(output[1]["time"], "1:47.600")
        self.assertEqual(output[1]["time_in_seconds"], 107.6)

    def test_duplicate_driver_lap_rows_fail_loudly(self):
        output = [
            {"driver": "Will Stevens", "lap": 1},
            {"driver": "Will Stevens", "lap": 1},
        ]

        with self.assertRaisesRegex(ValueError, "Multiple lap rows found"):
            assign_pitwall_comparison_times(
                output, [], "Will Stevens", "Roberto Merhi", parse_time
            )


if __name__ == "__main__":
    unittest.main()
