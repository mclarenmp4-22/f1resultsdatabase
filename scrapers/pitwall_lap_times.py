import re


_NAME_SUFFIXES = {"ii", "iii", "iv", "jr", "sr"}


def _driver_name_key(name, normalize_name):
    tokens = [token.strip(".") for token in normalize_name(name).split()]
    while tokens and tokens[-1] in _NAME_SUFFIXES:
        tokens.pop()
    return " ".join(tokens)


def map_pitwall_driver_names(driver_options, resolved_driver_map, normalize_name):
    names_by_key = {}
    for driver_info in resolved_driver_map.values():
        driver_name = driver_info["driver"]
        key = _driver_name_key(driver_name, normalize_name)
        existing_name = names_by_key.get(key)
        if existing_name is not None and existing_name != driver_name:
            raise ValueError(f"Ambiguous normalized driver name from StatsF1: {driver_name}")
        names_by_key[key] = driver_name

    if not driver_options:
        raise ValueError("Pitwall returned no driver options for the race.")

    pitwall_driver_names = {}
    for option in driver_options:
        driver_id = option.get("data-id")
        pitwall_name = option.get_text(" ", strip=True)
        if not driver_id or not pitwall_name:
            raise ValueError("Pitwall driver option is missing its ID or display name.")

        driver_name = names_by_key.get(_driver_name_key(pitwall_name, normalize_name))
        if driver_name is None:
            raise ValueError(f"Could not match Pitwall driver '{pitwall_name}' to a race entrant.")

        existing_name = pitwall_driver_names.get(driver_id)
        if existing_name is not None and existing_name != driver_name:
            raise ValueError(f"Pitwall driver ID {driver_id} maps to multiple race entrants.")
        pitwall_driver_names[driver_id] = driver_name

    return pitwall_driver_names


def assign_pitwall_comparison_times(output, lap_rows, main_driver, compare_driver, parse_time):
    entries_by_driver_and_lap = {}
    for entry in output:
        key = (entry["driver"], entry["lap"])
        if key in entries_by_driver_and_lap:
            raise ValueError(f"Multiple lap rows found for {key[0]} on lap {key[1]}.")
        entries_by_driver_and_lap[key] = entry

    for lap_row in lap_rows:
        lap_number_label = lap_row.find("div", class_="lap-number")
        lap_number_match = re.search(r"\d+", lap_number_label.get_text(strip=True)) if lap_number_label else None
        if lap_number_match is None:
            raise ValueError("Pitwall lap row is missing its lap number.")
        lap_number = int(lap_number_match.group())

        for block_class, driver_name in (
            ("main-driver", main_driver),
            ("compare-driver", compare_driver),
        ):
            driver_block = lap_row.find("div", class_=block_class)
            time_element = driver_block.find("div", class_="time") if driver_block else None
            time_text = time_element.get_text(strip=True) if time_element else ""
            if not time_text:
                continue

            entry = entries_by_driver_and_lap.get((driver_name, lap_number))
            if entry is not None:
                entry["time"] = time_text
                entry["time_in_seconds"] = parse_time(time_text)
