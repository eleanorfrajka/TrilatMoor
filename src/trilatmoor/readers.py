"""Readers for survey files and for NetCDF ship tracks and bathymetry."""

import re
from datetime import datetime
from pathlib import Path

import numpy as np
import xarray as xr

REQUIRED_FIELDS = (
    "Loc_name",
    "Release_height",
    "Transducer_depth",
    "Water_depth_anchor_launch",
)
HEADER_FIELD = re.compile(rf"({'|'.join(REQUIRED_FIELDS)}|Sound_speed)[^:]*:\s*(.*)")

LATITUDE_NAMES = ("lat", "latitude", "y", "nav_lat")
LONGITUDE_NAMES = ("lon", "longitude", "x", "nav_lon")
DEPTH_NAMES = ("depth", "elevation", "z", "bathymetry", "topo")
ELEVATION_NAMES = ("elevation", "topo", "z")  # Positive upward, as in GEBCO


def read_survey(survey_path: str) -> dict:
    """Read a survey file in the format expected by the MATLAB code.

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
    A line with a range can end with the serial number of the release that answered.

    Parameters
    ----------
    survey_path : str
        Path to survey file

    Returns
    -------
    dict
        Parsed triangulation data with keys: 'loc_name', 'release_height',
        'transducer_depth', 'water_depth_anchor_launch', 'times', 'ranges',
        'latitudes', 'longitudes', and 'sound_speed' and 'release_serial_numbers' if the
        file gives them; a line without a serial number has '' there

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
    serial_numbers = []

    for line_number, text in enumerate(Path(survey_path).read_text().splitlines(), 1):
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

        # Fix: date time range lat_deg lat_min lon_deg lon_min [serial_number]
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
        serial_numbers.append(parts[7] if len(parts) > 7 else "")

    missing_fields = [ff for ff in REQUIRED_FIELDS if ff not in header]
    if missing_fields:
        raise ValueError(f"Missing required header fields: {missing_fields}")
    if not times:
        raise ValueError("No data lines found in file")

    triang_data = {ff.lower(): header[ff] for ff in REQUIRED_FIELDS}
    if "Sound_speed" in header:
        triang_data["sound_speed"] = header["Sound_speed"]
    if any(serial_numbers):
        triang_data["release_serial_numbers"] = serial_numbers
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


def _find_variable(ds: xr.Dataset, names: tuple[str, ...]) -> str | None:
    """Return the first of the names that is in the dataset, None without one."""
    return next((name for name in names if name in ds.variables), None)


def read_water_depth(
    bathymetry_path: str, latitude: float, longitude: float
) -> float | None:
    """Read the water depth at one position from a NetCDF bathymetry file.

    Takes the nearest grid cell. Only the coordinates and that cell are read, so it is
    fast even for large global files such as GEBCO.

    Parameters
    ----------
    bathymetry_path : str
        Path to NetCDF bathymetry file (e.g. GEBCO_2025.nc)
    latitude : float
        Latitude in decimal degrees
    longitude : float
        Longitude in decimal degrees

    Returns
    -------
    float or None
        Water depth in meters (positive = below sea surface), or None if the
        lookup fails (bad path, land point, NaN, out-of-bounds, etc.)

    """
    try:
        with xr.open_dataset(bathymetry_path, engine="netcdf4") as ds:
            depth_name = _find_variable(ds, DEPTH_NAMES)
            nearest = {
                _find_variable(ds, LATITUDE_NAMES): latitude,
                _find_variable(ds, LONGITUDE_NAMES): longitude,
            }
            value = ds[depth_name].sel(nearest, method="nearest").values.item()
    except Exception:  # noqa: BLE001  # any failed lookup gives None, as documented
        return None

    water_depth = -value if depth_name in ELEVATION_NAMES else value
    return float(water_depth) if water_depth > 0 else None  # None on land and for NaN


def read_bathymetry(
    bathymetry_path: str,
    *,
    longitude_bounds: tuple[float, float] | None = None,
    latitude_bounds: tuple[float, float] | None = None,
    subsample: int = 1,
) -> dict:
    """Read a region of a NetCDF bathymetry file.

    Parameters
    ----------
    bathymetry_path : str
        Path to NetCDF bathymetry file
    longitude_bounds : tuple of float, optional
        (west, east) limits of the region. Default: all longitudes. Give both limits
        for a large global file such as GEBCO, so that only the region is read.
    latitude_bounds : tuple of float, optional
        (south, north) limits of the region. Default: all latitudes.
    subsample : int
        Use each nth grid point in both directions. Default: 1, all points.

    Returns
    -------
    dict
        Bathymetry data with 'lat', 'lon' and 'depth' keys, the depth in meters and
        positive below the sea surface. The arrays are empty if the file has no data
        in the region.

    Raises
    ------
    ValueError
        If the file has no longitude, latitude or depth variable

    """
    with xr.open_dataset(bathymetry_path, engine="netcdf4") as ds:
        longitude_name = _find_variable(ds, LONGITUDE_NAMES)
        latitude_name = _find_variable(ds, LATITUDE_NAMES)
        depth_name = _find_variable(ds, DEPTH_NAMES)
        if longitude_name is None or latitude_name is None or depth_name is None:
            raise ValueError(
                f"Could not find coordinate/depth variables in NetCDF file. "
                f"Available variables: {list(ds.variables.keys())}"
            )

        longitude = ds[longitude_name].values
        latitude = ds[latitude_name].values
        if longitude.ndim == 2 and latitude.ndim == 2:
            # Curvilinear grid: the first row and column stand for the coordinates
            longitude = longitude[0, :]
            latitude = latitude[:, 0]
        elif longitude.ndim != 1 or latitude.ndim != 1:
            raise ValueError("Unexpected coordinate dimensions")
        if ds[depth_name].shape != (latitude.size, longitude.size):
            raise ValueError(
                f"{depth_name} is not on a latitude by longitude grid: "
                f"its dimensions are {ds[depth_name].dims}"
            )

        rows = _region_slice(latitude, latitude_bounds, subsample)
        columns = _region_slice(longitude, longitude_bounds, subsample)
        depth = ds[depth_name][rows, columns].values

    if depth_name in ELEVATION_NAMES:
        depth = -depth
    return {"lon": longitude[columns], "lat": latitude[rows], "depth": depth}


def _region_slice(
    coordinate: np.ndarray, bounds: tuple[float, float] | None, subsample: int
) -> slice:
    """Return the slice of an ascending or descending coordinate within the bounds."""
    if bounds is None:
        return slice(None, None, subsample)
    inside_idx = np.flatnonzero((coordinate >= bounds[0]) & (coordinate <= bounds[1]))
    if inside_idx.size == 0:
        return slice(0, 0)
    return slice(int(inside_idx[0]), int(inside_idx[-1]) + 1, subsample)


def read_ship_track(
    ship_track_path: str,
    *,
    subsample_minutes: int = 1,
    time_start: datetime | np.datetime64 | str | None = None,
    time_end: datetime | np.datetime64 | str | None = None,
) -> dict:
    """Read the ship's positions from a NetCDF file.

    Parameters
    ----------
    ship_track_path : str
        Path to NetCDF file containing ship position data
    subsample_minutes : int
        Interval between positions in minutes. Default is 1 minute, 0 keeps all
        positions.
    time_start : datetime-like, optional
        Start of the ship track. Default: the start of the file.
    time_end : datetime-like, optional
        End of the ship track. Default: the end of the file.

    Returns
    -------
    dict
        Ship track data with 'lat', 'lon', and 'time' if the file gives it

    Raises
    ------
    ValueError
        If the file has no latitude or longitude, or no times to select from

    """
    with xr.open_dataset(ship_track_path, engine="netcdf4") as ds:
        latitude_name = _find_variable(
            ds, ("lat", "latitude", "Latitude", "ship_latitude")
        )
        longitude_name = _find_variable(
            ds, ("lon", "longitude", "Longitude", "ship_longitude")
        )
        time_name = _find_variable(ds, ("time", "Time", "datetime"))
        if latitude_name is None or longitude_name is None:
            raise ValueError(
                f"Could not find latitude/longitude variables in NetCDF file. "
                f"Available variables: {list(ds.variables.keys())}"
            )

        track = ds
        if time_name is not None:
            if time_start is not None or time_end is not None:
                try:
                    track = track.sel({time_name: slice(time_start, time_end)})
                except (KeyError, TypeError) as exc:
                    raise ValueError(
                        f"The ship track has no times to select {time_start} to {time_end} from"
                    ) from exc
            if subsample_minutes > 0:
                track = track.resample({time_name: f"{subsample_minutes}min"}).first()
                # Intervals without a position are NaN
                track = track.dropna(time_name, subset=[latitude_name, longitude_name])

        ship_track = {
            "lat": track[latitude_name].values,
            "lon": track[longitude_name].values,
        }
        if time_name is not None:
            ship_track["time"] = track[time_name].values
    return ship_track
