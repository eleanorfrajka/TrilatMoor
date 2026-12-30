#!/usr/bin/env python3
"""Command-line interface for trilatmoor package.

Usage:
    trilatmoor -c survey.txt -o output_name
    trilatmoor --config survey.txt --output output_name
    trilatmoor --multi survey1.txt survey2.txt -o multi_plot
"""

import argparse
import glob
import sys
from datetime import datetime, timedelta
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # Use non-interactive backend for CLI
import matplotlib.pyplot as plt

from . import (
    dec2deg,
    fig_survey,
    fig_survey_grid,
    fig_surveys,
    process_survey_file,
    read_ship_track,
    read_water_depth,
)
from .solve_anchor import RANGE_ERROR, SHIP_POSITION_ERROR


def _hemisphere(lon: float, lat: float) -> tuple:
    """Return (longitude_hemisphere, latitude_hemisphere) strings for a coordinate pair."""
    return ("E" if lon >= 0 else "W", "N" if lat >= 0 else "S")


def _format_position(latitude: float, longitude: float) -> str:
    """Return a position in degrees and decimal minutes with hemisphere letters."""
    longitude_hemisphere, latitude_hemisphere = _hemisphere(longitude, latitude)
    _, _, latitude_text = dec2deg(abs(latitude))
    _, _, longitude_text = dec2deg(abs(longitude))
    return (
        f"{latitude_text}{latitude_hemisphere}, {longitude_text}{longitude_hemisphere}"
    )


def write_anchor_position_file(
    output_path: str,
    loc_name: str,
    triang_data: dict,
    solution: dict,
    gebco_depth: float | None = None,
) -> None:
    """Write anchor position results to a text file."""
    latitude = solution["anchor_lat"]
    longitude = solution["anchor_lon"]

    longitude_hemisphere, latitude_hemisphere = _hemisphere(longitude, latitude)

    with Path(output_path).open("w") as f:
        f.write("Trilatmoor Anchor Position Results\n")
        f.write("=====================================\n\n")
        f.write(f"Location: {loc_name}\n\n")

        f.write("Final Anchor Position:\n")
        f.write(
            f"  Decimal degrees: {abs(latitude):.6f}°{latitude_hemisphere}, {abs(longitude):.6f}°{longitude_hemisphere}\n"
        )
        f.write(f"  Degrees/minutes: {_format_position(latitude, longitude)}\n\n")

        f.write(
            "Position uncertainty (95 %): "
            f"{solution['position_uncertainty']:.0f} m toward "
            f"{solution['position_uncertainty_azimuth']:03.0f}° and opposite, "
            f"{solution['position_uncertainty_across']:.0f} m across\n"
        )
        f.write(
            f"  Assumed errors: {solution['range_error']:g} m in range, "
            f"{solution['ship_position_error']:g} m in ship position "
            "(one standard deviation)\n"
        )
        if len(solution["residuals"]) == 3:
            f.write("  Three ranges leave no check: a wrong one cannot be detected\n")
        f.writelines(f"  Check: {text}\n" for text in solution["warnings"])

        f.write("\nSurvey Quality:\n")
        f.write(f"  Fallback distance: {solution['fallback_distance']:.0f} m\n")
        f.write(f"  Max residual error: {solution['max_residual']:.1f} m\n")
        f.write(f"  RMS residual error: {solution['rms_residual']:.1f} m\n\n")

        f.write("Individual Fix Residuals:\n")
        for i, residual in enumerate(solution["residuals"]):
            f.write(f"  Fix {i + 1}: {residual:.1f} m\n")

        f.write("\nSurvey Parameters:\n")
        f.write(
            f"  Water depth at launch: {triang_data['water_depth_anchor_launch']} m\n"
        )
        f.write(f"  Depth implied by the ranges: {solution['implied_depth']:.0f} m\n")
        for serial_number, water_depth in solution["release_depths"].items():
            name = serial_number or "without a serial number"
            f.write(f"    from release {name}: {water_depth:.0f} m\n")
        if gebco_depth is not None:
            f.write(f"  GEBCO depth at anchor: {gebco_depth:.0f} m\n")
        f.write(f"  Release height: {triang_data['release_height']} m\n")
        f.write(f"  Transducer depth: {triang_data['transducer_depth']} m\n")


_BATHY_PATTERNS = {
    "gebco2025": ["GEBCO_2025.nc", "gebco_2025.nc", "GEBCO2025.nc"],
    "gebco2023": ["GEBCO_2023.nc", "gebco_2023.nc", "GEBCO2023.nc"],
    "gebco": ["GEBCO*.nc", "gebco*.nc"],
    "etopo": ["ETOPO*.nc", "etopo*.nc"],
    "auto": ["*.nc"],
}


def _resolve_bathy(bathy_dir: str, bathy_source: str = "auto") -> str | None:
    """Resolve a bathymetry NetCDF file from a directory and source name.

    Parameters
    ----------
    bathy_dir : str
        Directory containing bathymetry NetCDF files.
    bathy_source : str
        Named source (e.g. ``'gebco2025'``) used to select the filename pattern.
        Use ``'auto'`` to return the first ``*.nc`` file found.

    """
    if not Path(bathy_dir).exists():
        print(f"Warning: Bathymetry directory not found: {bathy_dir}")
        return None

    patterns = _BATHY_PATTERNS.get(bathy_source.lower(), [f"*{bathy_source}*.nc"])
    # glob.glob skips the hidden "._*" files macOS writes on external drives; Path.glob
    # returns them.
    for pattern in patterns:
        matches = sorted(glob.glob(str(Path(bathy_dir) / pattern)))  # noqa: PTH207  # see above
        if matches:
            print(f"Found bathymetry file: {matches[0]}")
            return matches[0]

    print(f"Warning: No bathymetry file matching '{bathy_source}' in {bathy_dir}")
    available = sorted(glob.glob(str(Path(bathy_dir) / "*.nc")))  # noqa: PTH207  # see above
    if available:
        print(f"  Available: {[Path(f).name for f in available]}")
    return None


def process_single_survey(
    input_file: str,
    output_dir: str = ".",
    output_name: str | None = None,
    sound_speed: float | None = None,
    bathy_dir: str | None = None,
    ship_track_path: str | None = None,
    time_interval_hr: list[float] | None = None,
    format: str = "all",
    figsize: list[float] | None = None,
    no_title: bool = False,
    no_legend: bool = False,
    range_error: float = RANGE_ERROR,
    ship_position_error: float = SHIP_POSITION_ERROR,
) -> bool:
    """Process a single survey file and write a plot and anchor position file.

    Parameters
    ----------
    input_file : str
        Path to the triangulation survey file.
    output_dir : str
        Directory for output files. Created if it does not exist.
    output_name : str, optional
        Base filename (no extension) for outputs. Defaults to the location
        name read from the survey file header.
    sound_speed : float, optional
        True sound speed in m/s to override the file value.
    bathy_dir : str, optional
        Resolved bathymetry NetCDF file path (``--bathy-dir`` + ``--bathy-source``).
    ship_track_path : str, optional
        Path to a ship track NetCDF file (``--ship-track``).
    time_interval_hr : list of float, optional
        [start, end] hours relative to survey time for ship track filtering.
    format : str
        Output format: ``'all'`` (png + txt), ``'png'``, or ``'txt'``.
        ``'grid'`` is not supported for single surveys and falls back to ``'all'``.
    figsize : list of float, optional
        Figure size as [width, height] in inches.
    no_title : bool
        Omit the figure title.
    no_legend : bool
        Omit the figure legend.
    range_error, ship_position_error : float
        Assumed errors in meters, one standard deviation.

    Returns
    -------
    bool
        True if the outputs were written, False if an error was reported.

    """
    try:
        if format == "grid":
            print(
                "Note: 'grid' format does not apply to single-survey mode; writing png and txt."
            )
            format = "all"
        save_png = format in ("all", "png")
        save_txt = format in ("all", "txt")
        print(f"Processing {input_file}...")
        triang_data, solution = process_survey_file(
            input_file, sound_speed, range_error, ship_position_error
        )

        # Look up GEBCO depth at the trilaterated anchor position
        gebco_depth = None
        if bathy_dir:
            gebco_depth = read_water_depth(
                bathy_dir, solution["anchor_lat"], solution["anchor_lon"]
            )
            if gebco_depth is not None:
                print(f"GEBCO depth at anchor position: {gebco_depth:.0f}m")

        base = output_name if output_name else triang_data["loc_name"]
        Path(output_dir).mkdir(parents=True, exist_ok=True)
        plot_file = str(Path(output_dir) / f"{base}.png")
        pos_file = str(Path(output_dir) / f"{base}_anchorposition.txt")

        if bathy_dir:
            print(f"Including bathymetry from: {bathy_dir}")

        # Load ship track if provided
        ship_track = None
        if ship_track_path:
            print(f"Loading ship track from: {ship_track_path}")
            try:
                time_start, time_end = _track_limits([triang_data], time_interval_hr)
                ship_track = read_ship_track(
                    ship_track_path,
                    subsample_minutes=1,
                    time_start=time_start,
                    time_end=time_end,
                )
                print(f"Ship track loaded: {len(ship_track['lat'])} points")
            except (OSError, TypeError, ValueError) as exc:
                print(f"Warning: Failed to load ship track: {exc}")

        if save_png:
            print(f"Creating plot: {plot_file}")
            fig = fig_survey(
                triang_data,
                solution,
                ship_track=ship_track,
                bathymetry=bathy_dir,
                save_figure=plot_file,
                figsize=tuple(figsize) if figsize else (10, 8),
                no_title=no_title,
                no_legend=no_legend,
            )
            plt.close(fig)

        if save_txt:
            print(f"Writing position data: {pos_file}")
            write_anchor_position_file(
                pos_file,
                triang_data["loc_name"],
                triang_data,
                solution,
                gebco_depth=gebco_depth,
            )

        latitude = solution["anchor_lat"]
        longitude = solution["anchor_lon"]
        longitude_hemisphere, latitude_hemisphere = _hemisphere(longitude, latitude)
        print(f"\nResults for {triang_data['loc_name']}:")
        print(
            f"  Position: {abs(latitude):.6f}°{latitude_hemisphere}, {abs(longitude):.6f}°{longitude_hemisphere} ({_format_position(latitude, longitude)})"
        )
        if gebco_depth is not None:
            print(f"  GEBCO depth at anchor: {gebco_depth:.0f}m")
        print(f"  Fallback: {solution['fallback_distance']:.0f}m")
        print(f"  Uncertainty (95 %): {solution['position_uncertainty']:.0f}m")
        print(f"  RMS residual: {solution['rms_residual']:.1f}m")
        for text in solution["warnings"]:
            print(f"  Check: {text}")
        generated = [
            f for f, flag in [(plot_file, save_png), (pos_file, save_txt)] if flag
        ]
        print(f"  Files generated: {', '.join(generated)}")

        return True

    except Exception as exc:  # noqa: BLE001  # reported to the user, exit status 1
        print(f"Error processing {input_file}: {exc}")
        return False


def _summary_row(loc_name: str, solution: dict) -> str:
    """Return the line of the ``--multi`` summary table for one survey."""
    position = _format_position(solution["anchor_lat"], solution["anchor_lon"])
    return (
        f"{loc_name:<10} {position:<30} {solution['fallback_distance']:>9.0f} "
        f"{solution['rms_residual']:>7.1f} {solution['position_uncertainty']:>11.0f}  "
        f"{'; '.join(solution['warnings'])}"
    )


def _track_limits(
    surveys: list[dict], time_interval_hr: list[float] | None
) -> tuple[datetime | None, datetime | None]:
    """Return the start and end of the ship track to draw, None without an interval."""
    if time_interval_hr is None:
        return None, None
    times = [tt for triang_data in surveys for tt in triang_data["times"]]
    hours_before, hours_after = time_interval_hr
    time_start = min(times) + timedelta(hours=hours_before)
    time_end = max(times) + timedelta(hours=hours_after)
    print(
        f"Time filtering: {time_start} to {time_end} "
        f"({hours_before:+.0f} to {hours_after:+.0f} hours)"
    )
    return time_start, time_end


def process_multiple_surveys(
    input_files: list[str],
    output_dir: str = ".",
    output_name: str | None = None,
    sound_speed: float | None = None,
    bathy_dir: str | None = None,
    ship_track_path: str | None = None,
    time_interval_hr: list[float] | None = None,
    format: str = "all",
    figsize: list[float] | None = None,
    no_title: bool = False,
    no_legend: bool = False,
    range_error: float = RANGE_ERROR,
    ship_position_error: float = SHIP_POSITION_ERROR,
) -> bool:
    """Process multiple survey files and write overview plot and summary.

    A survey that cannot be processed is left out of the outputs and named at the end.

    Parameters
    ----------
    input_files : list of str
        Paths to triangulation survey files.
    output_dir : str
        Directory for output files. Created if it does not exist.
    output_name : str, optional
        Base filename (no extension) for outputs. Defaults to ``'multi_survey'``.
    sound_speed : float, optional
        True sound speed in m/s to override file values for all surveys.
    bathy_dir : str, optional
        Resolved bathymetry NetCDF file path (``--bathy-dir`` + ``--bathy-source``).
    ship_track_path : str, optional
        Path to a ship track NetCDF file (``--ship-track``).
    time_interval_hr : list of float, optional
        [start, end] hours relative to survey time for ship track filtering.
    format : str
        Output format: ``'all'`` (png + grid + txt), ``'png'`` (overview only),
        ``'grid'`` (per-mooring grid only), or ``'txt'`` (summary file only).
    figsize : list of float, optional
        Figure size as [width, height] in inches.
    no_title : bool
        Omit figure titles.
    no_legend : bool
        Omit figure legends.
    range_error, ship_position_error : float
        Assumed errors in meters, one standard deviation.

    Returns
    -------
    bool
        True if all surveys were processed, False if an error was reported.

    """
    try:
        print(f"Processing {len(input_files)} survey files...")

        if bathy_dir:
            print(f"Including bathymetry from: {bathy_dir}")
        if ship_track_path:
            print(f"Including ship track from: {ship_track_path}")

        save_png = format in ("all", "png")
        save_grid = format in ("all", "grid")
        save_txt = format in ("all", "txt")

        base = output_name if output_name else "multi_survey"
        Path(output_dir).mkdir(parents=True, exist_ok=True)

        survey_results = []
        failed_paths = []
        for survey_path in input_files:
            try:
                triang_data, solution = process_survey_file(
                    survey_path, sound_speed, range_error, ship_position_error
                )
            except (OSError, ValueError) as exc:
                print(f"Error processing {survey_path}: {exc}")
                failed_paths.append(survey_path)
            else:
                survey_results.append((triang_data["loc_name"], triang_data, solution))
        if not survey_results:
            raise ValueError("No survey could be processed")

        time_start, time_end = None, None
        if ship_track_path:
            time_start, time_end = _track_limits(
                [triang_data for _, triang_data, _ in survey_results], time_interval_hr
            )

        # Overview plot
        plot_file = str(Path(output_dir) / f"{base}.png")
        overview_figsize = tuple(figsize) if figsize else (12, 8)
        fig = fig_surveys(
            survey_results,
            bathymetry_path=bathy_dir,
            ship_track_path=ship_track_path,
            figsize=overview_figsize,
            no_title=no_title,
            no_legend=no_legend,
            time_start=time_start,
            time_end=time_end,
        )
        generated_files = []
        if save_png:
            print(f"Creating multi-survey plot: {plot_file}")
            fig.savefig(plot_file, dpi=300, bbox_inches="tight")
            generated_files.append(plot_file)
        plt.close(fig)

        # Grid figure (overview + per-mooring subplots)
        if save_grid:
            grid_file = str(Path(output_dir) / f"{base}_grid.png")
            print(f"Creating grid figure: {grid_file}")
            fig_grid = fig_survey_grid(
                survey_results,
                bathymetry_path=bathy_dir,
                figsize=tuple(figsize) if figsize else None,
                no_title=no_title,
                no_legend=no_legend,
            )
            fig_grid.savefig(grid_file, dpi=300, bbox_inches="tight")
            plt.close(fig_grid)
            generated_files.append(grid_file)

        summary_header = (
            f"{'Location':<10} {'Position':<30} {'Fallback':>9} {'RMS':>7} "
            f"{'Uncertainty':>11}  Check"
        )
        summary_rows = [
            _summary_row(loc_name, solution)
            for loc_name, _triang_data, solution in survey_results
        ]

        # Summary file
        summary_file = str(Path(output_dir) / f"{base}_summary.txt")
        if save_txt:
            print(f"Writing summary: {summary_file}")
            with Path(summary_file).open("w") as f:
                f.write("Trilatmoor Multi-Survey Results\n")
                f.write("===============================\n\n")
                f.write(f"Processed {len(survey_results)} surveys:\n\n")
                f.write(f"{summary_header}\n")
                f.write(f"{'-' * 77}\n")
                f.writelines(f"{row}\n" for row in summary_rows)
            generated_files.append(summary_file)

        # Console summary table
        print(f"\n{summary_header}")
        print("-" * 77)
        for row in summary_rows:
            print(row)

        print(f"\nFiles generated: {', '.join(generated_files)}")
        if failed_paths:
            print(f"Surveys left out because of errors: {', '.join(failed_paths)}")
        return not failed_paths

    except Exception as exc:  # noqa: BLE001  # reported to the user, exit status 1
        print(f"Error processing multiple surveys: {exc}")
        return False


def main() -> None:
    """Run the command-line interface."""
    parser = argparse.ArgumentParser(
        description="Process acoustic trilateration survey data",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  trilatmoor -c survey.txt
  trilatmoor -c survey.txt -o results/ --output FC1
  trilatmoor --multi survey1.txt survey2.txt -o results/ --output campaign --format grid
  trilatmoor -c survey.txt --sound-speed 1480
  trilatmoor -c survey.txt --bathy-dir data/bathymetry --bathy-source gebco2025
        """,
    )

    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "-c", "--config", help="Survey file to process (single-survey mode)"
    )
    group.add_argument(
        "--multi",
        nargs="+",
        metavar="FILE",
        help="Two or more survey files to process together (multi-survey mode)",
    )

    parser.add_argument(
        "-o",
        "--output-directory",
        default=".",
        metavar="DIR",
        help="Directory for output files (default: current directory)",
    )

    parser.add_argument(
        "--output",
        default=None,
        metavar="NAME",
        help="Base filename for outputs, without extension "
        "(default: location name for single survey, 'multi_survey' for --multi)",
    )

    parser.add_argument(
        "--sound-speed",
        type=float,
        help="Override sound speed in m/s (default: use file value or 1500)",
    )

    parser.add_argument(
        "--range-error",
        type=float,
        default=RANGE_ERROR,
        metavar="M",
        help="Assumed error of a range in m, one standard deviation (default: %(default)s)",
    )

    parser.add_argument(
        "--ship-position-error",
        type=float,
        default=SHIP_POSITION_ERROR,
        metavar="M",
        help="Assumed error of a ship position in m, one standard deviation "
        "(default: %(default)s)",
    )

    parser.add_argument(
        "--bathy-dir",
        default=None,
        metavar="DIR",
        help="Directory containing bathymetry NetCDF files",
    )

    parser.add_argument(
        "--bathy-source",
        default="gebco2025",
        choices=list(_BATHY_PATTERNS.keys()),
        help="Bathymetry dataset name used to select the file (default: gebco2025)",
    )

    parser.add_argument(
        "--ship-track", help="Ship track NetCDF file to overlay on plots"
    )

    parser.add_argument(
        "--time-interval-hr",
        nargs=2,
        type=float,
        default=[-12, 12],
        metavar=("START_HR", "END_HR"),
        help="Time interval around survey (hours before/after). Default: -12 12",
    )

    parser.add_argument(
        "--format",
        choices=["all", "png", "grid", "txt"],
        default="all",
        help=(
            "Output format: 'all' (default), 'png' (overview plot only), "
            "'grid' (per-mooring grid, --multi only), 'txt' (summary file only)"
        ),
    )

    parser.add_argument(
        "--figsize",
        nargs=2,
        type=float,
        metavar=("WIDTH", "HEIGHT"),
        default=None,
        help="Figure size in inches, e.g. --figsize 12 8",
    )

    parser.add_argument(
        "--no-title",
        action="store_true",
        help="Omit figure title(s)",
    )

    parser.add_argument(
        "--no-legend",
        action="store_true",
        help="Omit figure legend(s)",
    )

    args = parser.parse_args()

    # Validate input files exist
    input_files = []
    if args.config:
        input_files = [args.config]
    elif args.multi:
        input_files = args.multi

    for file_path in input_files:
        if not Path(file_path).exists():
            print(f"Error: Input file not found: {file_path}")
            sys.exit(1)

    # Resolve bathymetry file (None if no directory specified or directory not found)
    resolved_bathy = (
        _resolve_bathy(args.bathy_dir, args.bathy_source) if args.bathy_dir else None
    )

    # Process based on mode
    success = False
    if args.config:
        success = process_single_survey(
            args.config,
            args.output_directory,
            args.output,
            args.sound_speed,
            resolved_bathy,
            args.ship_track,
            args.time_interval_hr,
            format=args.format,
            figsize=args.figsize,
            no_title=args.no_title,
            no_legend=args.no_legend,
            range_error=args.range_error,
            ship_position_error=args.ship_position_error,
        )
    elif args.multi:
        success = process_multiple_surveys(
            args.multi,
            args.output_directory,
            args.output,
            args.sound_speed,
            resolved_bathy,
            args.ship_track,
            args.time_interval_hr,
            format=args.format,
            figsize=args.figsize,
            no_title=args.no_title,
            no_legend=args.no_legend,
            range_error=args.range_error,
            ship_position_error=args.ship_position_error,
        )

    if success:
        print("\nProcessing completed successfully!")
        sys.exit(0)
    else:
        print("\nProcessing failed!")
        sys.exit(1)


if __name__ == "__main__":
    main()
