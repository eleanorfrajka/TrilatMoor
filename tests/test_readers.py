"""Tests of the readers: survey files, bathymetry and ship tracks."""

from datetime import datetime
from pathlib import Path

import numpy as np
import pytest
import xarray as xr

from trilatmoor import (
    process_survey_file,
    read_bathymetry,
    read_ship_track,
    read_survey,
    read_water_depth,
)

BOUNDS = {"longitude_bounds": (-29.5, -29.3), "latitude_bounds": (65.4, 65.6)}


def _edit(source, target, old, new):
    """Copy a survey file with one piece of text replaced."""
    text = Path(source).read_text()
    assert old in text
    target.write_text(text.replace(old, new))
    return str(target)


def test_read_survey(survey_path):
    survey = read_survey(survey_path("dsG1"))
    assert survey["loc_name"] == "dsG1"
    assert survey["release_height"] == 7
    assert survey["transducer_depth"] == 7.7
    assert survey["water_depth_anchor_launch"] == 690
    assert survey["ranges"] == [0, 936, 900, 755, 850]
    assert survey["times"][0] == datetime(2026, 5, 6, 16, 32, 42)
    assert survey["latitudes"][0] == pytest.approx(65 + 35.42 / 60)
    assert survey["longitudes"][0] == pytest.approx(-(29 + 27.47 / 60))


def test_sound_speed_is_read(survey_path):
    assert read_survey(survey_path("dsG1"))["sound_speed"] == 1490


def test_release_serial_numbers_are_read(survey_path, tmp_path):
    assert "release_serial_numbers" not in read_survey(survey_path("dsG1"))
    path = _edit(
        survey_path("dsG1"), tmp_path / "a.txt", "-29 -27.0447", "-29 -27.0447 1234"
    )
    assert read_survey(path)["release_serial_numbers"] == ["", "1234", "", "", ""]


def test_header_value_without_a_number_raises(survey_path, tmp_path):
    path = _edit(survey_path("dsG1"), tmp_path / "a.txt", ": 1490", ": fast")
    with pytest.raises(ValueError, match="Line 5 has no number"):
        read_survey(path)


def test_other_header_text_is_ignored(survey_path, tmp_path):
    path = _edit(
        survey_path("dsG1"), tmp_path / "a.txt", "Loc_name", "Cruise: X\nLoc_name"
    )
    survey = read_survey(survey_path("dsG1"))
    assert read_survey(path) == survey


def test_sound_speed_is_1500_without_a_header_field(survey_path, tmp_path):
    path = _edit(
        survey_path("SIM1"), tmp_path / "a.txt", "Sound_speed (m/s): 1503\n", ""
    )
    assert process_survey_file(path)[1] == process_survey_file(path, 1500)[1]
    assert process_survey_file(path)[1] != process_survey_file(path, 1503)[1]


def test_missing_header_field_raises(survey_path, tmp_path):
    path = _edit(survey_path("dsG1"), tmp_path / "a.txt", "Release_height", "Height")
    with pytest.raises(ValueError, match="Release_height"):
        read_survey(path)


@pytest.mark.parametrize(
    "old, new, message",
    [
        ("16:48:15 936 ", "16:48:15 ", "Insufficient data fields"),
        (" 936 ", " 9x6 ", "Error parsing data line"),
        ("2026/05/06 16:48:15", "06.05.2026 16:48:15", "Error parsing data line"),
    ],
)
def test_malformed_fix_raises(old, new, message, survey_path, tmp_path):
    path = _edit(survey_path("dsG1"), tmp_path / "a.txt", old, new)
    with pytest.raises(ValueError, match=message):
        read_survey(path)


def test_incomplete_fix_stops_the_solver(survey_path, tmp_path):
    path = _edit(survey_path("dsG1"), tmp_path / "a.txt", "16:48:15 936 ", "16:48:15 ")
    with pytest.raises(ValueError, match="Insufficient data fields in line 9"):
        process_survey_file(path)


def test_repeated_header_field_raises(survey_path, tmp_path):
    path = tmp_path / "a.txt"
    path.write_text(
        Path(survey_path("dsG1")).read_text() + "\nWater_depth_anchor_launch (m): 700\n"
    )
    with pytest.raises(ValueError, match="Water_depth_anchor_launch a second time"):
        read_survey(str(path))


def test_file_without_fixes_raises(survey_path, tmp_path):
    header = Path(survey_path("dsG1")).read_text().split("2026/")[0]
    path = tmp_path / "a.txt"
    path.write_text(header)
    with pytest.raises(ValueError, match="No data lines"):
        read_survey(str(path))


def test_read_water_depth(bathymetry_path):
    depth = read_water_depth(bathymetry_path, 65.5, -29.4)
    assert depth == pytest.approx(900, abs=0.01)


def test_read_water_depth_on_land_or_missing_file(tmp_path):
    path = tmp_path / "land.nc"
    xr.Dataset(
        {"elevation": (("lat", "lon"), np.full((2, 2), 50.0))},
        coords={"lat": [65.0, 66.0], "lon": [-30.0, -29.0]},
    ).to_netcdf(path)
    assert read_water_depth(str(path), 65.0, -30.0) is None
    assert read_water_depth(str(tmp_path / "absent.nc"), 65.0, -30.0) is None


def test_read_water_depth_with_a_repeated_latitude(tmp_path):
    path = tmp_path / "repeated.nc"
    xr.Dataset(
        {"elevation": (("lat", "lon"), np.full((3, 2), -900.0))},
        coords={"lat": [65.0, 65.0, 66.0], "lon": [-30.0, -29.0]},
    ).to_netcdf(path)
    assert read_water_depth(str(path), 65.0, -30.0) is None


@pytest.mark.parametrize("descending", [False, True])
def test_read_bathymetry_region(descending, bathymetry_path, tmp_path):
    if descending:
        with xr.open_dataset(bathymetry_path) as grid:
            bathymetry_path = str(tmp_path / "descending.nc")
            grid.isel(lat=slice(None, None, -1)).to_netcdf(bathymetry_path)
    region = read_bathymetry(bathymetry_path, **BOUNDS)
    assert region["depth"].shape == (len(region["lat"]), len(region["lon"]))
    assert region["lat"].min() >= 65.4 - 1e-9
    assert region["lat"].max() <= 65.6 + 1e-9
    i, j = np.abs(region["lat"] - 65.5).argmin(), np.abs(region["lon"] + 29.4).argmin()
    assert region["depth"][i, j] == pytest.approx(900, abs=0.01)


def test_read_bathymetry_subsampled(bathymetry_path):
    full = read_bathymetry(bathymetry_path, **BOUNDS, subsample=1)
    region = read_bathymetry(bathymetry_path, **BOUNDS, subsample=5)
    np.testing.assert_array_equal(region["depth"], full["depth"][::5, ::5])
    empty = read_bathymetry(
        bathymetry_path, longitude_bounds=(0, 1), latitude_bounds=(0, 1)
    )
    assert empty["depth"].size == 0


def test_read_bathymetry_where_most_of_the_region_is_land(tmp_path):
    path = tmp_path / "coast.nc"
    elevation = np.array([[-900.0, 1500.0], [-800.0, 1500.0]])
    xr.Dataset(
        {"elevation": (("lat", "lon"), elevation)},
        coords={"lat": [65.0, 66.0], "lon": [-30.0, -29.0]},
    ).to_netcdf(path)
    np.testing.assert_array_equal(read_bathymetry(str(path))["depth"], -elevation)


def test_read_bathymetry_on_a_curvilinear_grid(bathymetry_path, tmp_path):
    path = tmp_path / "curvilinear.nc"
    with xr.open_dataset(bathymetry_path) as grid:
        nav_lat, nav_lon = np.meshgrid(grid["lat"], grid["lon"], indexing="ij")
        depth = -grid["elevation"].values
    xr.Dataset(
        {
            "nav_lat": (("row", "column"), nav_lat),
            "nav_lon": (("row", "column"), nav_lon),
            "depth": (("row", "column"), depth),
        }
    ).to_netcdf(path)
    expected = read_bathymetry(bathymetry_path, **BOUNDS)
    region = read_bathymetry(str(path), **BOUNDS)
    for name in ("lat", "lon", "depth"):
        np.testing.assert_array_equal(region[name], expected[name])


def test_bathymetry_without_depth_raises(ship_track_path):
    with pytest.raises(ValueError, match="Available variables"):
        read_bathymetry(ship_track_path)


def test_read_ship_track(ship_track_path):
    assert len(read_ship_track(ship_track_path, subsample_minutes=0)["lat"]) == 720
    assert len(read_ship_track(ship_track_path)["lat"]) == 120
    hour = read_ship_track(
        ship_track_path,
        time_start=datetime(2026, 5, 6, 16, 30),
        time_end=datetime(2026, 5, 6, 17, 29, 59),
    )
    assert len(hour["lat"]) == 60
    assert hour["time"][0] == np.datetime64("2026-05-06T16:30:00")


def test_read_ship_track_without_position_raises(tmp_path):
    path = tmp_path / "empty.nc"
    xr.Dataset({"speed": ("time", [1.0])}).to_netcdf(path)
    with pytest.raises(ValueError, match="latitude/longitude"):
        read_ship_track(str(path))


def test_ship_track_without_times_to_select_raises(tmp_path):
    path = tmp_path / "numeric.nc"
    xr.Dataset(
        {"lat": ("time", [30.0, 30.1]), "lon": ("time", [-40.0, -40.1])},
        coords={"time": [0.0, 1.0]},
    ).to_netcdf(path)
    with pytest.raises(ValueError, match="no times to select"):
        read_ship_track(str(path), time_start=datetime(2030, 1, 1))
