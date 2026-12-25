"""Shared fixtures: the survey files and synthetic surveys."""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pytest
import xarray as xr

from trilatmoor import vincenty_forward

SURVEY_DIR = Path(__file__).parent / "surveys"


@pytest.fixture
def survey_path():
    """Return the path of a survey file: dsG1 (real) or SIM1 (simulated)."""

    def _path(name):
        return str(SURVEY_DIR / f"{name}_survey.txt")

    return _path


@pytest.fixture
def make_survey():
    """Build a survey with exact ranges to a known anchor position."""

    def _make(lat, lon, azimuths, distance=700.0, depth=1000.0, true_speed=1503):
        latitudes, longitudes, ranges = [lat], [lon], [0.0]
        for azimuth in azimuths:
            ship_lon, ship_lat, _ = vincenty_forward(lon, lat, azimuth, distance)
            latitudes.append(ship_lat)
            longitudes.append(ship_lon)
            slant_range = np.hypot(distance, depth - 7 - 10)
            ranges.append(slant_range * 1507 / true_speed)
        return {
            "loc_name": "synthetic",
            "release_height": 7,
            "transducer_depth": 10,
            "water_depth_anchor_launch": depth,
            "times": [],
            "ranges": ranges,
            "latitudes": latitudes,
            "longitudes": longitudes,
        }

    return _make


@pytest.fixture
def bathymetry_path(tmp_path):
    """Write a grid around dsG1, elevation negative below sea level."""
    lat = np.arange(65.0, 66.0, 0.01)
    lon = np.arange(-30.0, -28.5, 0.01)
    depth = 900 + 200 * (lat[:, np.newaxis] - 65.5) + 100 * (lon + 29.4)
    path = tmp_path / "GEBCO_2025.nc"
    xr.Dataset(
        {"elevation": (("lat", "lon"), -depth)}, coords={"lat": lat, "lon": lon}
    ).to_netcdf(path)
    return str(path)


@pytest.fixture
def ship_track_path(tmp_path):
    """Write a two-hour ship track past dsG1 with one position every 10 seconds."""
    time = np.datetime64("2026-05-06T16:00:00", "ns") + np.arange(720) * np.timedelta64(
        10, "s"
    )
    path = tmp_path / "track.nc"
    xr.Dataset(
        {
            "lat": ("time", np.linspace(65.58, 65.60, 720)),
            "lon": ("time", np.linspace(-29.48, -29.44, 720)),
        },
        coords={"time": time},
    ).to_netcdf(path)
    return str(path)


@pytest.fixture(autouse=True)
def close_figures():
    """Close all figures after each test."""
    yield
    plt.close("all")
