import json
import re


SAFETY_CAR_STATUSES = {"Safety Car", "Virtual Safety Car"}


def parse_statsf1_track_status(lap_cell):
    abbreviations = lap_cell.find_all("abbr")
    annotations = " ".join(
        [lap_cell.get("title", "")]
        + [abbr.get("title", "") for abbr in abbreviations]
        + [abbr.get_text(" ", strip=True) for abbr in abbreviations]
    )
    annotations = re.sub(r"\s+", " ", annotations).casefold()
    has_virtual_safety_car = bool(
        re.search(r"\bvirtual\s+(?:&\s*)?safety\s+car\b", annotations)
    )
    explicit_safety_car = annotations.replace(
        "virtual & safety car", "safety car"
    ).replace("virtual safety car", "")
    has_safety_car = bool(re.search(r"\bsafety\s+car\b", explicit_safety_car))

    if not has_virtual_safety_car and not has_safety_car:
        classes = set(lap_cell.get("class", []))
        has_safety_car = "sc" in classes
        has_virtual_safety_car = "vsc" in classes

    statuses = []
    if has_safety_car:
        statuses.append("Safety Car")
    if has_virtual_safety_car:
        statuses.append("Virtual Safety Car")
    return statuses


def merge_track_statuses(statsf1_status, tracinginsights_status):
    if statsf1_status is None:
        return tracinginsights_status

    statsf1_statuses = json.loads(statsf1_status)
    tracinginsights_statuses = (
        json.loads(tracinginsights_status)
        if tracinginsights_status
        else []
    )
    merged_statuses = [
        status for status in tracinginsights_statuses
        if status not in SAFETY_CAR_STATUSES
    ]
    merged_statuses.extend(
        status for status in statsf1_statuses if status not in merged_statuses
    )
    return json.dumps(merged_statuses)
