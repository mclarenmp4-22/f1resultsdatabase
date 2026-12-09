# Third-party notices

## Wikipedia (RaceReports)

The narrative text in the `RaceReports` table is sourced from Wikipedia articles.
Wikipedia article text is generally available under the **Creative Commons
Attribution-ShareAlike 4.0 International licence (CC BY-SA 4.0)** and the **GNU
Free Documentation License (GFDL)**; check the relevant article's history and
licensing information for exceptions. Reusers must provide attribution, link to
applicable licence terms, and identify changes; adaptations are subject to the
share-alike requirements. The database's ODbL licence does not replace the
licence on this text. See [Wikipedia's reuse guide](https://en.wikipedia.org/wiki/Wikipedia:Reusing_Wikipedia_content).

## Open-Meteo (historical weather and elevation)

Historical weather and elevation data retrieved from the Open-Meteo API are
provided under **Creative Commons Attribution 4.0 International (CC BY 4.0)**.
Credit Open-Meteo, link to [Open-Meteo](https://open-meteo.com/) and the
[CC BY 4.0 licence](https://creativecommons.org/licenses/by/4.0/), and indicate
if changes were made. Open-Meteo aggregates upstream data sources, which may
have additional attribution details; see [Open-Meteo's licence page](https://open-meteo.com/en/license).


## TracingInsights (car telemetry)

The telemetry files in `telemetry/` can be downloaded from the data repositories of
[TracingInsights](https://tracinginsights.com/) (for example
[TracingInsights/2026](https://github.com/TracingInsights/2026)), which are licensed
under the **Apache License, Version 2.0**. The licence text is in
[licenses/TracingInsights-Apache-2.0.txt](licenses/TracingInsights-Apache-2.0.txt), copied
from https://github.com/TracingInsights/2026/blob/main/LICENSE.

- **What it is:** telemetry derived from the Formula 1 live timing feed and processed with FastF1.
- **Changes made here** (Apache-2.0, section 4b): the per-lap JSON files are combined into
  one Parquet file per driver per session; times are converted to milliseconds since the
  start of the lap; DRS is stored as 0 or 1; columns are cast to compact types; and the
  columns TracingInsights computes itself (`acc_x`, `acc_y`, `acc_z`, `rel_distance`,
  `DriverAhead`, `DistanceToDriverAhead`) are left out.
- **Affiliation:** TracingInsights states that it is not affiliated with Formula 1, the FIA
  or any F1 team, and that all trademarks belong to their respective owners.
- **Attribution:** TracingInsights asks for credit but does not require it. These files
  are credited in `TelemetryIndex.Source` and in the README.

If you redistribute telemetry files that came from TracingInsights, keep this notice and
the licence text with them.

## FastF1 (optional telemetry source)

Telemetry that `Source = 'FastF1'` marks was loaded with
[FastF1](https://github.com/theOehrly/Fast-F1) (MIT licence) from the Formula 1 live timing
service, using the F1 TV account of whoever ran the scraper. FastF1 is used as a library
and is not redistributed in this repository. The data belongs to Formula 1; read the F1 TV
terms of use before sharing files obtained that way.

## TUMFTM f1-timing-database (optional, 2014-2017 timing)

`HistoricalRaceTiming`, `VSC_SC_Phases` and some `LapByLap` tyre columns can be loaded from the
[TUMFTM f1-timing-database](https://github.com/TUMFTM/f1-timing-database) with
`updaters/update_tum_timing.py`. The file is not part of this repository and is only read when
`F1_TUM_DATABASE` points at it.

- **What it is:** a SQLite database of lap-by-lap race data for 2014-2019, built mainly on the Ergast
  Motor Racing Developer API, with Safety Car/Virtual Safety Car phases, tyre compounds and other data
  added by its authors. The number of accidents and failures it holds comes from RaceFans.
- **Licence:** Creative Commons Attribution-NonCommercial-ShareAlike 3.0 Unported (CC BY-NC-SA 3.0),
  <https://creativecommons.org/licenses/by-nc-sa/3.0/>. It is not the ODbL used for this database.
- **Changes made here:** gap, interval and elapsed race time are copied as they are; compounds are
  renamed from absolute names (A1 to A5) to the season's tyre names; stint numbers are counted from the pit stops.
- **Attribution:** TUMFTM (Technical University of Munich) and its contact person Alexander Heilmeier, as named in the database's README.
