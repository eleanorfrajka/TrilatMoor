"""Reader functions for DShip and triangulation data files.

Based on MATLAB f_parse_triangl.m for reading triangulation files.
"""

import re
from datetime import datetime
from pathlib import Path

REQUIRED_FIELDS = (
    "Loc_name",
    "Release_height",
    "Transducer_depth",
    "Water_depth_anchor_launch",
)
HEADER_FIELD = re.compile(rf"({'|'.join(REQUIRED_FIELDS)}|Sound_speed)[^:]*:\s*(.*)")


def parse_triangulation_file(filename: str) -> dict:
    """Parse a survey file in the format expected by the MATLAB code.

    Based on MATLAB f_parse_triangl.m function.

    File format::

        Release_height (m): 5
        Transducer_depth (m): 10
        Water_depth_anchor_launch (m): 2000
        Loc_name: SIM1
        Sound_speed (m/s): 1503

        # Date (yyyy/mm/dd HH:MM:SS) Range Position (Lat / Lon)
        2030/01/01 12:00:00 0      30 00.021 -39 -59.910
        2030/01/01 12:20:00 2229   30 00.415 -39 -59.600
        2030/01/01 12:40:00 2275   29 59.425 -39 -59.823
        2030/01/01 13:00:00 2206   30 00.089 -40 -00.582

    The ``Sound_speed`` line is optional. It is the sound speed of the water.

    Parameters
    ----------
    filename : str
        Path to triangulation file

    Returns
    -------
    dict
        Parsed triangulation data with keys: 'loc_name', 'release_height',
        'transducer_depth', 'water_depth_anchor_launch', 'times', 'ranges',
        'latitudes', 'longitudes', and 'sound_speed' if the file gives it

    Raises
    ------
    FileNotFoundError
        If file doesn't exist
    ValueError
        If file format is invalid

    """
    header = {}
    times = []
    ranges = []
    latitudes = []
    longitudes = []

    for line_number, text in enumerate(Path(filename).read_text().splitlines(), 1):
        line = text.strip()
        if not line or line.startswith("#"):
            continue

        field = HEADER_FIELD.match(line)
        if field:
            name, value = field.groups()
            if name in header:
                raise ValueError(f"Line {line_number} gives {name} a second time")
            header[name] = value if name == "Loc_name" else _number(value, line_number)
            continue
        if not times and not line[0].isdigit():
            continue  # Header text that is not used

        # Fix: date time range lat_deg lat_min lon_deg lon_min
        parts = line.split()
        if len(parts) < 7:
            raise ValueError(
                f"Insufficient data fields in line {line_number}: '{line}'"
            )
        try:
            time = datetime.strptime(f"{parts[0]} {parts[1]}", "%Y/%m/%d %H:%M:%S")
            slant_range, lat_deg, lat_min, lon_deg, lon_min = map(float, parts[2:7])
        except ValueError as exc:
            raise ValueError(
                f"Error parsing data line {line_number}: '{line}'. {exc}"
            ) from exc
        times.append(time)
        ranges.append(slant_range)
        latitudes.append(lat_deg + lat_min / 60)
        longitudes.append(lon_deg + lon_min / 60)

    missing_fields = [ff for ff in REQUIRED_FIELDS if ff not in header]
    if missing_fields:
        raise ValueError(f"Missing required header fields: {missing_fields}")
    if not times:
        raise ValueError("No data lines found in file")

    triang_data = {ff.lower(): header[ff] for ff in REQUIRED_FIELDS}
    if "Sound_speed" in header:
        triang_data["sound_speed"] = header["Sound_speed"]
    return triang_data | {
        "times": times,
        "ranges": ranges,
        "latitudes": latitudes,
        "longitudes": longitudes,
    }


def _number(value: str, line_number: int) -> float:
    """Convert a header value, naming the line when it is not a number."""
    try:
        return float(value)
    except ValueError as exc:
        raise ValueError(f"Line {line_number} has no number: '{value}'") from exc
