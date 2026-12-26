"""Tests of the survey file reader."""

from datetime import datetime
from pathlib import Path

import pytest

from trilatmoor import (
    parse_triangulation_file,
    process_survey_file,
)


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


def test_sound_speed_is_read(survey_path):
    assert parse_triangulation_file(survey_path("dsG1"))["sound_speed"] == 1490


def test_header_value_without_a_number_raises(survey_path, tmp_path):
    path = _edit(survey_path("dsG1"), tmp_path / "a.txt", ": 1490", ": fast")
    with pytest.raises(ValueError, match="Line 5 has no number"):
        parse_triangulation_file(path)


def test_other_header_text_is_ignored(survey_path, tmp_path):
    path = _edit(
        survey_path("dsG1"), tmp_path / "a.txt", "Loc_name", "Cruise: X\nLoc_name"
    )
    survey = parse_triangulation_file(survey_path("dsG1"))
    assert parse_triangulation_file(path) == survey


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
        parse_triangulation_file(str(path))


def test_file_without_fixes_raises(survey_path, tmp_path):
    header = Path(survey_path("dsG1")).read_text().split("2026/")[0]
    path = tmp_path / "a.txt"
    path.write_text(header)
    with pytest.raises(ValueError, match="No data lines"):
        parse_triangulation_file(str(path))
