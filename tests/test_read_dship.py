"""Tests of the survey file readers and the ship track interpolation."""

from datetime import datetime
from pathlib import Path

import pytest

from trilatmoor import (
    load_ship_track_netcdf,
    parse_survey_file,
    parse_triangulation_file,
    process_survey_file,
)
from trilatmoor.read_dship import (
    interpolate_ship_position,
    update_triangulation_with_ship_track,
)

TRACK_TIMES = [datetime(2026, 5, 6, 12), datetime(2026, 5, 6, 13)]
HALF_PAST = datetime(2026, 5, 6, 12, 30)


def _edit(source, target, old, new):
    """Copy a survey file with one piece of text replaced."""
    text = Path(source).read_text()
    assert old in text
    target.write_text(text.replace(old, new))
    return str(target)


def test_parse_triangulation_file(survey_path):
    survey = parse_triangulation_file(survey_path("dsG1"))
    assert survey["loc_name"] == "dsG1"
    assert survey["release_height"] == 7
    assert survey["transducer_depth"] == 7.7
    assert survey["water_depth_anchor_launch"] == 690
    assert survey["ranges"] == [0, 936, 900, 755, 850]
    assert survey["times"][0] == datetime(2026, 5, 6, 16, 32, 42)
    assert survey["latitudes"][0] == pytest.approx(65 + 35.42 / 60)
    assert survey["longitudes"][0] == pytest.approx(-(29 + 27.47 / 60))


@pytest.mark.parametrize("name", ["dsG1", "SIM1"])
def test_both_readers_agree(name, survey_path):
    survey = parse_triangulation_file(survey_path(name))
    params, fixes = parse_survey_file(survey_path(name))
    for key, value in params.items():
        if key != "sound_speed":
            assert survey[key] == value
    assert survey["ranges"] == [fix[5] for fix in fixes]
    assert survey["latitudes"] == [fix[1] + fix[2] / 60 for fix in fixes]
    assert survey["longitudes"] == [fix[3] + fix[4] / 60 for fix in fixes]


def test_parse_survey_file_sound_speed(survey_path):
    assert parse_survey_file(survey_path("dsG1"))[0]["sound_speed"] == 1490
    assert parse_survey_file(survey_path("SIM1"))[0]["sound_speed"] == 1503


def test_sound_speed_is_1500_without_a_header_field(survey_path, tmp_path):
    path = _edit(
        survey_path("SIM1"), tmp_path / "a.txt", "Sound_speed (m/s): 1503\n", ""
    )
    assert process_survey_file(path)[1] == process_survey_file(path, 1500)[1]
    assert process_survey_file(path)[1] != process_survey_file(path, 1503)[1]


def test_missing_header_field_raises(survey_path, tmp_path):
    path = _edit(survey_path("dsG1"), tmp_path / "a.txt", "Release_height", "Height")
    with pytest.raises(ValueError, match="Release_height"):
        parse_triangulation_file(path)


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
        parse_triangulation_file(path)


@pytest.mark.xfail(strict=True, reason="parse_survey_file drops an incomplete fix")
def test_parse_survey_file_incomplete_fix_raises(survey_path, tmp_path):
    path = _edit(survey_path("dsG1"), tmp_path / "a.txt", "16:48:15 936 ", "16:48:15 ")
    with pytest.raises(ValueError):
        parse_survey_file(path)


def test_file_without_fixes_raises(survey_path, tmp_path):
    header = Path(survey_path("dsG1")).read_text().split("2026/")[0]
    path = tmp_path / "a.txt"
    path.write_text(header)
    with pytest.raises(ValueError, match="No data lines"):
        parse_triangulation_file(str(path))


def test_interpolate_ship_position():
    track = {"time": TRACK_TIMES, "lat": [60, 61], "lon": [-30, -29]}
    (position,) = interpolate_ship_position(track, [HALF_PAST])
    assert position == pytest.approx((60.5, -29.5))


def test_update_triangulation_with_ship_track(survey_path):
    survey = parse_triangulation_file(survey_path("dsG1"))
    survey["times"] = [HALF_PAST] * len(survey["ranges"])
    track = {"time": TRACK_TIMES, "lat": [60, 61], "lon": [-30, -29]}
    updated = update_triangulation_with_ship_track(survey, track)
    assert updated["latitudes"] == pytest.approx([60.5] * 5)
    assert updated["longitudes"] == pytest.approx([-29.5] * 5)
    assert updated["ranges"] == survey["ranges"]
    assert survey["latitudes"][0] == pytest.approx(65 + 35.42 / 60)


@pytest.mark.xfail(strict=True, reason="MATLAB datenum is read as 366 days too late")
def test_interpolate_matlab_datenum():
    # MATLAB datenum(2026,5,6) is the Python ordinal plus 366.
    midnight = datetime(2026, 5, 6).toordinal() + 366
    track = {"time": [midnight, midnight + 1], "lat": [60, 61], "lon": [-30, -29]}
    (position,) = interpolate_ship_position(track, [datetime(2026, 5, 6, 12)])
    assert position[0] == pytest.approx(60.5, abs=0.1)


@pytest.mark.xfail(strict=True, reason="returns the last position outside the track")
def test_interpolate_outside_track_raises():
    track = {"time": TRACK_TIMES, "lat": [60, 61], "lon": [-30, -29]}
    with pytest.raises(ValueError):
        interpolate_ship_position(track, [datetime(2026, 5, 9)])


@pytest.mark.xfail(strict=True, reason="numpy times are read as MATLAB datenum")
def test_loaded_ship_track_can_be_interpolated(ship_track_path):
    track = load_ship_track_netcdf(ship_track_path)
    (position,) = interpolate_ship_position(track, [datetime(2026, 5, 6, 17)])
    assert position[0] == pytest.approx(65.59, abs=0.001)
