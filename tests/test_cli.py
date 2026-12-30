"""Tests of the ``trilatmoor`` command."""

import sys
from pathlib import Path

import numpy as np
import pytest
import xarray as xr

from trilatmoor import cli, plotters, read_ship_track


@pytest.fixture
def run_cli(monkeypatch):
    """Run the command and return its exit code."""

    def _run(*arguments):
        monkeypatch.setattr(sys, "argv", ["trilatmoor", *map(str, arguments)])
        with pytest.raises(SystemExit) as stop:
            cli.main()
        return stop.value.code

    return _run


def test_single_survey(
    run_cli, survey_path, bathymetry_path, ship_track_path, tmp_path
):
    out = tmp_path / "out"
    code = run_cli(
        "-c", survey_path("dsG1"), "-o", out,
        "--bathy-dir", tmp_path, "--ship-track", ship_track_path,
    )  # fmt: skip
    assert code == 0
    assert (out / "dsG1.png").stat().st_size > 0
    text = (out / "dsG1_anchorposition.txt").read_text()
    assert "65.589775" in text
    assert "29.462412" in text
    assert "65°35.39'N, 29°27.74'W" in text
    assert "Fallback distance: 220 m" in text
    assert "RMS residual error: 65.3 m" in text
    assert "GEBCO depth at anchor: 912 m" in text
    assert "(95 %): 52 m toward 153° and opposite, 36 m across" in text
    assert "Check: the ranges imply a depth 41 m greater" in text
    assert "Three ranges" not in text


@pytest.mark.parametrize(
    "file_format, written",
    [("txt", {"a_anchorposition.txt"}), ("png", {"a.png"}),
     ("grid", {"a.png", "a_anchorposition.txt"})],
)  # fmt: skip
def test_single_survey_format(file_format, written, run_cli, survey_path, tmp_path):
    out = tmp_path / "out"
    arguments = ["-c", survey_path("SIM1"), "-o", out, "--output", "a"]
    assert run_cli(*arguments, "--format", file_format) == 0
    assert {path.name for path in out.iterdir()} == written


def test_sound_speed_option_replaces_the_file_value(run_cli, survey_path, tmp_path):
    for speed in (1490, 1520):
        arguments = ["-c", survey_path("dsG1"), "-o", tmp_path, "--output", speed]
        assert run_cli(*arguments, "--sound-speed", speed, "--format", "txt") == 0
    from_file = (tmp_path / "1490_anchorposition.txt").read_text()
    assert "RMS residual error: 65.3 m" in from_file
    assert (
        "RMS residual error: 65.3 m"
        not in (tmp_path / "1520_anchorposition.txt").read_text()
    )


def test_assumed_errors_are_options(run_cli, survey_path, tmp_path):
    errors = ["--range-error", 10, "--ship-position-error", 40]
    for mode in ("-c", "--multi"):
        assert run_cli(mode, survey_path("dsG1"), "-o", tmp_path, *errors) == 0
    text = (tmp_path / "dsG1_anchorposition.txt").read_text()
    assert "(95 %): 104 m" in text
    assert "10 m in range, 40 m in ship position" in text
    assert " 104 " in (tmp_path / "multi_survey_summary.txt").read_text()


def test_depth_of_each_release_is_written(run_cli, survey_path, tmp_path):
    lines = Path(survey_path("SIM1")).read_text().splitlines()
    lines[-3:] = [
        f"{line} {name}" for line, name in zip(lines[-3:], "ABA", strict=True)
    ]
    lines.append("2030/01/01 13:20:00 2206 30 00.089 -40 -00.582")
    (tmp_path / "a.txt").write_text("\n".join(lines))
    arguments = ["-c", tmp_path / "a.txt", "-o", tmp_path, "--format", "txt"]
    assert run_cli(*arguments) == 0
    text = (tmp_path / "SIM1_anchorposition.txt").read_text()
    for name in ("A", "B", "without a serial number"):
        assert f"from release {name}: " in text


def test_three_ranges_are_pointed_out(run_cli, survey_path, tmp_path):
    assert run_cli("-c", survey_path("SIM1"), "-o", tmp_path, "--format", "txt") == 0
    text = (tmp_path / "SIM1_anchorposition.txt").read_text()
    assert "Three ranges leave no check" in text
    assert "Check:" not in text


def test_several_surveys(run_cli, survey_path, tmp_path):
    out = tmp_path / "out"
    code = run_cli("--multi", survey_path("dsG1"), survey_path("SIM1"), "-o", out)
    assert code == 0
    assert {path.name for path in out.iterdir()} == {
        "multi_survey.png",
        "multi_survey_grid.png",
        "multi_survey_summary.txt",
    }
    summary = (out / "multi_survey_summary.txt").read_text()
    assert "Processed 2 surveys" in summary
    assert "65°35.39'N, 29°27.74'W" in summary
    assert "SIM1" in summary


@pytest.mark.parametrize("time", [None, [0.0, 1.0]], ids=["not netCDF", "numeric time"])
def test_unreadable_ship_track_is_left_out(
    time, run_cli, survey_path, tmp_path, capsys
):
    track, out = tmp_path / "bad.nc", tmp_path / "out"
    if time is None:
        track.write_text("not a netCDF file")
    else:
        position = {"lat": ("time", [30.0, 30.1]), "lon": ("time", [-40.0, -40.1])}
        xr.Dataset(position, coords={"time": time}).to_netcdf(track)
    survey = survey_path("SIM1")
    assert run_cli("-c", survey, "-o", out, "--ship-track", track) == 0
    assert "Failed to load ship track" in capsys.readouterr().out
    assert run_cli("--multi", survey, "-o", out, "--ship-track", track) == 0
    assert "Could not load ship track" in capsys.readouterr().out
    assert (out / "SIM1.png").exists()
    assert (out / "multi_survey.png").exists()


@pytest.mark.parametrize("dims", [None, ("time", "lat", "lon")])
def test_unreadable_bathymetry_is_left_out(
    dims, run_cli, survey_path, tmp_path, capsys
):
    path, out = tmp_path / "GEBCO_2025.nc", tmp_path / "out"
    if dims is None:
        path.write_text("not a netCDF file")
    else:
        xr.Dataset(
            {"elevation": (dims, np.full((1, 3, 3), -2000.0))},
            coords={"lat": [29.0, 30.0, 31.0], "lon": [-41.0, -40.0, -39.0]},
        ).to_netcdf(path)
    code = run_cli("--multi", survey_path("SIM1"), "-o", out, "--bathy-dir", tmp_path)
    assert code == 0
    assert capsys.readouterr().out.count("Could not load bathymetry") == 2
    assert (out / "multi_survey_grid.png").exists()


def test_failed_survey_is_left_out_and_named(run_cli, survey_path, tmp_path, capsys):
    bad, out = tmp_path / "bad.txt", tmp_path / "out"
    bad.write_text("Loc_name: bad\n")
    assert run_cli("--multi", bad, survey_path("dsG1"), "-o", out) == 1
    assert f"left out because of errors: {bad}\n" in capsys.readouterr().out
    summary = (out / "multi_survey_summary.txt").read_text()
    assert "Processed 1 surveys" in summary
    assert "dsG1" in summary


@pytest.mark.parametrize("mode", ["-c", "--multi"])
def test_time_interval_limits_the_ship_track(
    mode, run_cli, survey_path, ship_track_path, tmp_path, capsys, monkeypatch
):
    # The track runs from 16:00 to 18:00, the fixes from 16:32:42 to 17:55.
    lengths = []

    def _read(*args, **kwargs):
        track = read_ship_track(*args, **kwargs)
        lengths.append(len(track["time"]))
        return track

    monkeypatch.setattr(cli, "read_ship_track", _read)
    monkeypatch.setattr(plotters, "read_ship_track", _read)
    args = (mode, survey_path("dsG1"), "-o", tmp_path, "--ship-track", ship_track_path)
    assert run_cli(*args, "--time-interval-hr", "0", "0") == 0
    assert run_cli(*args) == 0
    assert lengths == [84, 120]


def test_failures_exit_with_one(run_cli, tmp_path, capsys):
    assert run_cli("-c", tmp_path / "absent.txt") == 1
    assert "Input file not found" in capsys.readouterr().out
    bad = tmp_path / "bad.txt"
    bad.write_text("Loc_name: bad\n")
    assert run_cli("-c", bad, "-o", tmp_path) == 1
    assert run_cli("--multi", bad, "-o", tmp_path) == 1


def test_resolve_bathymetry(bathymetry_path, tmp_path, capsys):
    assert cli._resolve_bathy(str(tmp_path), "gebco2025") == bathymetry_path
    assert cli._resolve_bathy(str(tmp_path)) == bathymetry_path
    assert cli._resolve_bathy(str(tmp_path), "etopo") is None
    assert "Available: ['GEBCO_2025.nc']" in capsys.readouterr().out
    assert cli._resolve_bathy(str(tmp_path / "absent")) is None


@pytest.mark.parametrize(
    "lon, lat, expected", [(-29, 65, ("W", "N")), (150, -40, ("E", "S"))]
)
def test_hemisphere(lon, lat, expected):
    assert cli._hemisphere(lon, lat) == expected
