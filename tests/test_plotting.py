"""Tests of the netCDF loaders and the survey figures."""

from datetime import datetime

import numpy as np
import pytest
import xarray as xr

from trilatmoor import (
    load_bathymetry_netcdf,
    load_bathymetry_netcdf_subsampled,
    load_ship_track_netcdf,
    plot_multiple_solutions,
    plot_multiple_surveys,
    plot_survey_grid,
    plot_trilateration_survey,
    process_survey_file,
    query_depth_at_position,
    save_cropped_figure,
)
from trilatmoor.plotting import extract_survey_time_range

BOUNDS = {"lon_bounds": (-29.5, -29.3), "lat_bounds": (65.4, 65.6)}


def _labels(ax):
    return [line.get_label() for line in ax.get_lines()]


def test_query_depth(bathymetry_path):
    depth = query_depth_at_position(bathymetry_path, 65.5, -29.4)
    assert depth == pytest.approx(900, abs=0.01)


def test_query_depth_on_land_or_missing_file(tmp_path):
    path = tmp_path / "land.nc"
    xr.Dataset(
        {"elevation": (("lat", "lon"), np.full((2, 2), 50.0))},
        coords={"lat": [65.0, 66.0], "lon": [-30.0, -29.0]},
    ).to_netcdf(path)
    assert query_depth_at_position(str(path), 65.0, -30.0) is None
    assert query_depth_at_position(str(tmp_path / "absent.nc"), 65.0, -30.0) is None


def test_query_depth_with_a_repeated_latitude(tmp_path):
    path = tmp_path / "repeated.nc"
    xr.Dataset(
        {"elevation": (("lat", "lon"), np.full((3, 2), -900.0))},
        coords={"lat": [65.0, 65.0, 66.0], "lon": [-30.0, -29.0]},
    ).to_netcdf(path)
    assert query_depth_at_position(str(path), 65.0, -30.0) is None


@pytest.mark.parametrize("descending", [False, True])
def test_load_bathymetry_region(descending, bathymetry_path, tmp_path):
    if descending:
        with xr.open_dataset(bathymetry_path) as grid:
            bathymetry_path = str(tmp_path / "descending.nc")
            grid.isel(lat=slice(None, None, -1)).to_netcdf(bathymetry_path)
    region = load_bathymetry_netcdf(bathymetry_path, **BOUNDS)
    assert region["depth"].shape == (len(region["lat"]), len(region["lon"]))
    assert region["lat"].min() >= 65.4 - 1e-9
    assert region["lat"].max() <= 65.6 + 1e-9
    i, j = np.abs(region["lat"] - 65.5).argmin(), np.abs(region["lon"] + 29.4).argmin()
    assert region["depth"][i, j] == pytest.approx(900, abs=0.01)


def test_load_bathymetry_subsampled(bathymetry_path):
    full = load_bathymetry_netcdf_subsampled(bathymetry_path, **BOUNDS, subsample=1)
    region = load_bathymetry_netcdf_subsampled(bathymetry_path, **BOUNDS, subsample=5)
    np.testing.assert_array_equal(region["depth"], full["depth"][::5, ::5])
    empty = load_bathymetry_netcdf_subsampled(bathymetry_path, (0, 1), (0, 1))
    assert empty["depth"].size == 0


def test_bathymetry_without_depth_raises(ship_track_path):
    with pytest.raises(ValueError, match="Available variables"):
        load_bathymetry_netcdf(ship_track_path)
    with pytest.raises(ValueError, match="Available variables"):
        load_bathymetry_netcdf_subsampled(ship_track_path, (0, 1), (0, 1))


def test_load_ship_track(ship_track_path):
    assert (
        len(load_ship_track_netcdf(ship_track_path, subsample_minutes=0)["lat"]) == 720
    )
    assert len(load_ship_track_netcdf(ship_track_path)["lat"]) == 120
    hour = load_ship_track_netcdf(
        ship_track_path,
        time_start=datetime(2026, 5, 6, 16, 30),
        time_end=datetime(2026, 5, 6, 17, 29, 59),
    )
    assert len(hour["lat"]) == 60
    assert hour["time"][0] == np.datetime64("2026-05-06T16:30:00")


def test_load_ship_track_without_position_raises(tmp_path):
    path = tmp_path / "empty.nc"
    xr.Dataset({"speed": ("time", [1.0])}).to_netcdf(path)
    with pytest.raises(ValueError, match="latitude/longitude"):
        load_ship_track_netcdf(str(path))


def test_extract_survey_time_range(survey_path):
    survey, _ = process_survey_file(survey_path("dsG1"))
    start, end = extract_survey_time_range(survey)
    assert start == datetime(2026, 5, 6, 16, 32, 42)
    assert end == datetime(2026, 5, 6, 17, 55)
    assert extract_survey_time_range({"times": []}) == (None, None)


def test_plot_trilateration_survey(
    survey_path, bathymetry_path, ship_track_path, tmp_path
):
    survey, solution = process_survey_file(survey_path("dsG1"))
    figure_path = tmp_path / "dsG1.png"
    fig = plot_trilateration_survey(
        survey,
        solution,
        ship_track=load_ship_track_netcdf(ship_track_path),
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


def test_plot_without_title_legend_or_track_in_view(survey_path):
    survey, solution = process_survey_file(survey_path("dsG1"))
    track = {"lat": [0.0], "lon": [0.0]}
    fig = plot_trilateration_survey(
        survey, solution, ship_track=track, no_title=True, no_legend=True
    )
    ax = fig.axes[0]
    assert ax.get_title() == ""
    assert ax.get_legend() is None
    assert "Ship track outside view" in [text.get_text() for text in ax.texts]


@pytest.mark.xfail(strict=True, reason="circles leave out the sound speed correction")
def test_range_circles_match_the_solution(make_survey):
    from trilatmoor import solve_anchor_position, vincenty_distance

    survey = make_survey(65.5, -29.4, (10, 130, 250), true_speed=1490)
    solution = solve_anchor_position(survey, true_sound_speed=1490)
    ax = plot_trilateration_survey(survey, solution).axes[0]
    circle = next(line for line in ax.get_lines() if len(line.get_xdata()) == 361)
    radius = vincenty_distance(
        survey["longitudes"][1],
        survey["latitudes"][1],
        circle.get_xdata()[45],
        circle.get_ydata()[45],
    )[0]
    assert radius == pytest.approx(700, abs=1)


def test_plot_multiple_surveys(survey_path, bathymetry_path, ship_track_path):
    paths = [survey_path(name) for name in ("dsG1", "SIM1")]
    fig, results = plot_multiple_surveys(
        paths, bathymetry_path=bathymetry_path, ship_track_path=ship_track_path
    )
    assert [name for name, _, _ in results] == ["dsG1", "SIM1"]
    assert "dsG1 - Anchor" in _labels(fig.axes[0])
    assert "SIM1 - Anchor" in _labels(fig.axes[0])


def test_plot_multiple_surveys_skips_a_failed_file(survey_path, tmp_path, capsys):
    bad = tmp_path / "bad.txt"
    bad.write_text("Loc_name: bad\n")
    _, results = plot_multiple_surveys([str(bad), survey_path("dsG1")])
    assert [name for name, _, _ in results] == ["dsG1"]
    assert "Error processing" in capsys.readouterr().out
    with pytest.raises(ValueError, match="No valid survey data"):
        plot_multiple_surveys([str(bad)])


def test_plot_survey_grid(survey_path, bathymetry_path):
    names = ["dsG1", "SIM1", "SIM1", "dsG1"]
    solutions = [(name, *process_survey_file(survey_path(name))) for name in names]
    fig = plot_survey_grid(solutions, bathymetry_path=bathymetry_path)
    assert [ax.get_title() for ax in fig.axes[1:]] == names
    assert "RMS: 65.3 m" in fig.axes[1].texts[-1].get_text()


def test_no_solutions_raise():
    with pytest.raises(ValueError, match="No solutions"):
        plot_multiple_solutions([])
    with pytest.raises(ValueError, match="No solutions"):
        plot_survey_grid([])


def test_save_cropped_figure(survey_path, tmp_path):
    fig, _ = plot_multiple_surveys([survey_path("dsG1")])
    path = tmp_path / "cropped.png"
    save_cropped_figure(fig, str(path))
    assert path.stat().st_size > 0
