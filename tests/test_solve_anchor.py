"""Tests of the anchor solver on a real survey and on synthetic surveys."""

import numpy as np
import pytest

from trilatmoor import (
    process_survey_file,
    read_survey,
    solve_anchor_position,
    vincenty_distance,
)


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
    survey = read_survey(survey_path("dsG1"))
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


def test_survey_across_the_dateline(make_survey):
    solution = solve_anchor_position(make_survey(65.5, 179.999, (10, 130, 250)))
    assert _position_error(solution, 65.5, 179.999) < 0.01


def test_range_shorter_than_depth_raises(make_survey):
    survey = make_survey(65.5, -29.4, (10, 130, 250))
    survey["ranges"][2] = 900.0
    with pytest.raises(ValueError, match="Range 2 is 898 m"):
        solve_anchor_position(survey)


def test_negative_water_depth_raises(make_survey):
    survey = make_survey(65.5, -29.4, (10, 130, 250))
    survey["water_depth_anchor_launch"] *= -1
    with pytest.raises(ValueError, match="check the water depth"):
        solve_anchor_position(survey)


def test_ship_positions_at_two_places_raise(make_survey):
    with pytest.raises(ValueError, match="three or more places"):
        solve_anchor_position(make_survey(65.5, -29.4, (10, 10, 130)))


@pytest.mark.parametrize("name", ["dsG1", "SIM1"])
def test_uncertainty_matches_random_trials(name, survey_path):
    survey = read_survey(survey_path(name))
    speed = survey["sound_speed"]
    solution = solve_anchor_position(survey, true_sound_speed=speed)
    rng = np.random.default_rng(1)
    cos_latitude = np.cos(np.radians(survey["latitudes"][0]))
    shape = (1500, len(survey["ranges"]))
    ranges = survey["ranges"] + rng.normal(0, 5, shape) * (
        np.array(survey["ranges"]) > 0
    )
    latitudes = survey["latitudes"] + rng.normal(0, 20, shape) / 111320
    longitudes = survey["longitudes"] + rng.normal(0, 20, shape) / 111320 / cos_latitude

    shifts = []
    for trial in zip(ranges, latitudes, longitudes, strict=True):
        keys = ("ranges", "latitudes", "longitudes")
        result = solve_anchor_position(
            survey | dict(zip(keys, trial, strict=True)), true_sound_speed=speed
        )
        distance, azimuth, _ = vincenty_distance(
            solution["anchor_lon"],
            solution["anchor_lat"],
            result["anchor_lon"],
            result["anchor_lat"],
        )
        angle = np.radians(azimuth - solution["position_uncertainty_azimuth"])
        shifts.append((distance * np.cos(angle), distance * np.sin(angle)))
    half_axes = (
        solution["position_uncertainty"],
        solution["position_uncertainty_across"],
    )
    inside = (np.square(np.array(shifts) / half_axes).sum(axis=1) < 1).mean()
    assert inside == pytest.approx(0.95, abs=0.02)
    assert np.std(shifts, axis=0) * 2.448 == pytest.approx(half_axes, rel=0.07)


def test_uncertainty_follows_the_errors_and_the_ship_positions(make_survey):
    even = make_survey(65.5, -29.4, (10, 130, 250))
    one_side = make_survey(65.5, -29.4, (10, 40, 70))
    before = solve_anchor_position(even)["position_uncertainty"]
    doubled = solve_anchor_position(even, range_error=10, ship_position_error=40)
    assert doubled["position_uncertainty"] == pytest.approx(2 * before)
    assert solve_anchor_position(one_side)["position_uncertainty"] > 3 * before


def test_depth_error_is_pointed_out(make_survey):
    survey = make_survey(65.5, -29.4, (10, 130, 250))
    assert solve_anchor_position(survey)["warnings"] == []
    for launch_depth, comparison in ((960, "greater"), (1040, "less")):
        survey["water_depth_anchor_launch"] = launch_depth
        solution = solve_anchor_position(survey)
        assert solution["implied_depth"] == pytest.approx(1000, abs=0.01)
        assert solution["warnings"] == [
            f"the ranges imply a depth 40 m {comparison} than the launch depth"
        ]


def test_wrong_ship_latitude_is_pointed_out(make_survey):
    survey = make_survey(65.5, -29.4, (10, 130, 250))
    survey["latitudes"][2] += 0.1
    solution = solve_anchor_position(survey)
    assert solution["warnings"] == ["the ranges are too short for the ship positions"]
    assert np.isnan(solution["implied_depth"])


def test_one_wrong_range_among_four_is_pointed_out(make_survey):
    survey = make_survey(65.5, -29.4, (10, 100, 190, 280))
    assert solve_anchor_position(survey)["warnings"] == []
    survey["ranges"][2] += 200
    assert (
        "the ranges disagree more than the assumed errors explain"
        in solve_anchor_position(survey)["warnings"]
    )


def test_depth_from_each_release(make_survey):
    survey = make_survey(65.5, -29.4, (10, 10, 130, 130, 250, 250))
    survey["release_serial_numbers"] = ["", *"ABABAB"]
    survey["ranges"][2::2] = [rr + 30 for rr in survey["ranges"][2::2]]
    solution = solve_anchor_position(survey)
    assert list(solution["release_depths"]) == ["A", "B"]
    assert solution["release_depths"]["A"] == pytest.approx(1000, abs=1)
    assert solution["release_depths"]["B"] == pytest.approx(1036, abs=1)
