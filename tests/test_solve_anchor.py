"""Tests of the anchor solver on a real survey and on synthetic surveys."""

import numpy as np
import pytest

from trilatmoor import (
    parse_triangulation_file,
    process_survey_file,
    solve_anchor_position,
    vincenty_distance,
)
from trilatmoor.solve_anchor import iterative_solve_anchor_position


def _position_error(solution, lat, lon):
    return vincenty_distance(lon, lat, solution["anchor_lon"], solution["anchor_lat"])[
        0
    ]


def test_dsg1_position(survey_path):
    _, solution = process_survey_file(survey_path("dsG1"))
    assert solution["anchor_lat"] == pytest.approx(65.58977474, abs=1e-7)
    assert solution["anchor_lon"] == pytest.approx(-29.46241174, abs=1e-7)
    assert solution["fallback_distance"] == pytest.approx(220.205, abs=0.01)
    assert solution["rms_residual"] == pytest.approx(65.318, abs=0.01)
    assert solution["max_residual"] == max(solution["residuals"])


def test_simulated_survey_position(survey_path):
    # SIM1 is an anchor at 30 N, 40 W dropped from 150 m away. Its ship positions are
    # rounded to 0.001 minutes (2 m) and its ranges to 1 m.
    _, solution = process_survey_file(survey_path("SIM1"))
    assert _position_error(solution, 30, -40) < 3
    assert solution["fallback_distance"] == pytest.approx(150, abs=3)
    assert solution["rms_residual"] < 3


@pytest.mark.parametrize(
    "lat, lon", [(65.5, -29.4), (65.5, 29.4), (-45, -29.4), (-45, 170), (0.001, -0.001)]
)
@pytest.mark.parametrize(
    "azimuths", [(10, 130, 250), (10, 100, 190, 280), (20, 70, 150)]
)
def test_recovers_known_anchor(lat, lon, azimuths, make_survey):
    solution = solve_anchor_position(make_survey(lat, lon, azimuths))
    assert _position_error(solution, lat, lon) < 0.01
    assert solution["rms_residual"] < 0.01
    assert len(solution["residuals"]) == len(azimuths)


def test_sound_speeds_are_applied(make_survey):
    survey = make_survey(65.5, -29.4, (10, 130, 250), true_speed=1490)
    solution = solve_anchor_position(survey, true_sound_speed=1490)
    assert solution["rms_residual"] < 0.01
    assert solve_anchor_position(survey)["rms_residual"] > 5


def test_water_depth_changes_residuals_not_position(survey_path):
    survey = parse_triangulation_file(survey_path("dsG1"))
    before = solve_anchor_position(survey)
    survey["water_depth_anchor_launch"] -= 50
    after = solve_anchor_position(survey)
    assert _position_error(after, before["anchor_lat"], before["anchor_lon"]) < 0.001
    assert abs(after["rms_residual"] - before["rms_residual"]) > 10


def test_opposite_range_errors_at_one_place_cancel(make_survey):
    survey = make_survey(65.5, -29.4, (10, 10, 130, 130, 250, 250))
    error = [0, 15, -15, 15, -15, 15, -15]
    survey["ranges"] = [r + e for r, e in zip(survey["ranges"], error, strict=True)]
    solution = solve_anchor_position(survey)
    assert _position_error(solution, 65.5, -29.4) < 0.5
    assert solution["rms_residual"] > 10


def test_two_fixes_raise(make_survey):
    with pytest.raises(ValueError, match="at least 3"):
        solve_anchor_position(make_survey(65.5, -29.4, (10, 130)))


def test_iterative_solver_gives_the_same_position(survey_path):
    survey = parse_triangulation_file(survey_path("dsG1"))
    assert iterative_solve_anchor_position(survey) == solve_anchor_position(survey)


@pytest.mark.xfail(strict=True, reason="a ship on the mean longitude is misplaced")
def test_ship_on_the_mean_longitude(make_survey):
    survey = make_survey(65.501, -29.503, (0, 90, 180, 270))
    # Fractions of 1/64 degree, so that two ships are exactly on the mean longitude.
    survey["latitudes"][1:] = [65.5078125, 65.5, 65.4921875, 65.5]
    survey["longitudes"][1:] = [-29.5, -29.484375, -29.5, -29.515625]
    for i in range(1, 5):
        distance = vincenty_distance(
            survey["longitudes"][i], survey["latitudes"][i], -29.503, 65.501
        )[0]
        survey["ranges"][i] = np.hypot(distance, 1000 - 7 - 10) * 1507 / 1503
    solution = solve_anchor_position(survey)
    assert _position_error(solution, 65.501, -29.503) < 0.01


@pytest.mark.xfail(strict=True, reason="longitudes are averaged across the dateline")
def test_survey_across_the_dateline(make_survey):
    solution = solve_anchor_position(make_survey(65.5, 179.999, (10, 130, 250)))
    assert _position_error(solution, 65.5, 179.999) < 0.01


@pytest.mark.filterwarnings("ignore:invalid value:RuntimeWarning")
@pytest.mark.xfail(strict=True, reason="returns nan for a range shorter than the depth")
def test_range_shorter_than_depth_raises(make_survey):
    survey = make_survey(65.5, -29.4, (10, 130, 250))
    survey["ranges"][2] = 900.0
    with pytest.raises(ValueError):
        solve_anchor_position(survey)
