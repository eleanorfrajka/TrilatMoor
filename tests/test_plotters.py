"""Tests of the survey figures."""

import numpy as np
import pytest

from trilatmoor import (
    fig_survey,
    fig_survey_grid,
    fig_surveys,
    process_survey_file,
    read_bathymetry,
    read_ship_track,
    vincenty_distance,
    write_figure,
)


def _labels(ax):
    return [line.get_label() for line in ax.get_lines()]


def test_fig_survey(survey_path, bathymetry_path, ship_track_path, tmp_path):
    survey, solution = process_survey_file(survey_path("dsG1"))
    figure_path = tmp_path / "dsG1.png"
    fig = fig_survey(
        survey,
        solution,
        ship_track=read_ship_track(ship_track_path),
        bathymetry=bathymetry_path,
        save_figure=str(figure_path),
    )
    ax = fig.axes[0]
    assert figure_path.stat().st_size > 0
    assert "Fallback: 220m" in _labels(ax)
    assert any(label.startswith("Ship track") for label in _labels(ax))
    assert "GEBCO: 912m" in ax.get_title()
    anchor = ax.get_lines()[_labels(ax).index("Calculated anchor position")]
    assert anchor.get_xdata()[0] == solution["anchor_lon"]
    assert anchor.get_ydata()[0] == solution["anchor_lat"]


def test_fig_survey_with_bathymetry_already_read(survey_path, bathymetry_path):
    survey, solution = process_survey_file(survey_path("dsG1"))
    fig = fig_survey(survey, solution, bathymetry=read_bathymetry(bathymetry_path))
    assert "GEBCO: 912m" in fig.axes[0].get_title()


def test_fig_survey_outside_the_bathymetry(survey_path, bathymetry_path):
    survey, solution = process_survey_file(survey_path("SIM1"))
    fig = fig_survey(survey, solution, bathymetry=bathymetry_path)
    assert not fig.axes[0].collections  # No isobaths


def test_fig_survey_without_title_legend_or_track_in_view(survey_path):
    survey, solution = process_survey_file(survey_path("dsG1"))
    track = {"lat": [0.0], "lon": [0.0]}
    fig = fig_survey(survey, solution, ship_track=track, no_title=True, no_legend=True)
    ax = fig.axes[0]
    assert ax.get_title() == ""
    assert ax.get_legend() is None
    assert "Ship track outside view" in [text.get_text() for text in ax.texts]


def test_range_circles_match_the_solution(make_survey):
    from trilatmoor import solve_anchor_position, vincenty_distance

    survey = make_survey(65.5, -29.4, (10, 130, 250), true_speed=1490)
    solution = solve_anchor_position(survey, true_sound_speed=1490)
    ax = fig_survey(survey, solution).axes[0]
    circle = next(line for line in ax.get_lines() if len(line.get_xdata()) == 361)
    radius = vincenty_distance(
        survey["longitudes"][1],
        survey["latitudes"][1],
        circle.get_xdata()[45],
        circle.get_ydata()[45],
    )[0]
    assert radius == pytest.approx(700, abs=1)


def test_fig_surveys(survey_path, bathymetry_path, ship_track_path):
    names = ["dsG1", "SIM1"]
    solutions = [(name, *process_survey_file(survey_path(name))) for name in names]
    fig = fig_surveys(
        solutions, bathymetry_path=bathymetry_path, ship_track_path=ship_track_path
    )
    assert "dsG1 - Anchor" in _labels(fig.axes[0])
    assert "SIM1 - Anchor" in _labels(fig.axes[0])


def test_fig_survey_grid(survey_path, bathymetry_path):
    names = ["dsG1", "SIM1", "SIM1", "dsG1"]
    solutions = [(name, *process_survey_file(survey_path(name))) for name in names]
    fig = fig_survey_grid(solutions, bathymetry_path=bathymetry_path)
    assert [ax.get_title() for ax in fig.axes[1:]] == names
    text = fig.axes[1].texts[-1].get_text()
    assert "Uncertainty (95 %): 52 m" in text
    assert "Check: the ranges imply" in text


def test_uncertainty_ellipse(survey_path):
    survey, solution = process_survey_file(survey_path("dsG1"))
    ax = fig_survey(survey, solution).axes[0]
    distances, azimuths = [], []
    for longitude, latitude in ax.patches[0].get_xy():
        distance, azimuth, _ = vincenty_distance(
            solution["anchor_lon"], solution["anchor_lat"], longitude, latitude
        )
        distances.append(distance)
        azimuths.append(azimuth % 180)
    longest = solution["position_uncertainty"]
    assert max(distances) == pytest.approx(longest, rel=1e-3)
    assert min(distances) == pytest.approx(
        solution["position_uncertainty_across"], rel=1e-2
    )
    assert azimuths[np.argmax(distances)] == pytest.approx(
        solution["position_uncertainty_azimuth"], abs=0.1
    )
    assert "Check: the ranges imply" in ax.get_title()


def test_no_solutions_raise():
    with pytest.raises(ValueError, match="No solutions"):
        fig_surveys([])
    with pytest.raises(ValueError, match="No solutions"):
        fig_survey_grid([])


def test_write_figure(survey_path, tmp_path):
    fig = fig_survey(*process_survey_file(survey_path("dsG1")))
    path = tmp_path / "cropped.png"
    write_figure(fig, str(path))
    assert path.stat().st_size > 0
