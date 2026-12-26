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
    load_ship_track_netcdf,
    plot_multiple_solutions,
    plot_survey_grid,
    plot_trilateration_survey,
    process_survey_file,
    query_depth_at_position,
)


def _hemisphere(lon: float, lat: float) -> tuple:
    """Return (lon_hemi, lat_hemi) strings for a coordinate pair."""
    return ("E" if lon >= 0 else "W", "N" if lat >= 0 else "S")


def write_anchor_position_file(
    output_path: str,
    loc_name: str,
    triang_data: dict,
    solution: dict,
    gebco_depth: float | None = None,
) -> None:
    """Write anchor position results to a text file."""
    lat = solution["anchor_lat"]
    lon = solution["anchor_lon"]

    # Convert to degrees/minutes
    _, _, lat_str = dec2deg(abs(lat))
    _, _, lon_str = dec2deg(abs(lon))
    lon_hemi, lat_hemi = _hemisphere(lon, lat)

    with Path(output_path).open("w") as f:
        f.write("Trilatmoor Anchor Position Results\n")
        f.write("=====================================\n\n")
        f.write(f"Location: {loc_name}\n\n")

        f.write("Final Anchor Position:\n")
        f.write(
            f"  Decimal degrees: {abs(lat):.6f}°{lat_hemi}, {abs(lon):.6f}°{lon_hemi}\n"
        )
        f.write(f"  Degrees/minutes: {lat_str}{lat_hemi}, {lon_str}{lon_hemi}\n\n")

        f.write("Survey Quality:\n")
        f.write(f"  Fallback distance: {solution['fallback_distance']:.0f} m\n")
        f.write(f"  Max residual error: {solution['max_residual']:.1f} m\n")
        f.write(f"  RMS residual error: {solution['rms_residual']:.1f} m\n\n")

        # Quality assessment
        rms = solution["rms_residual"]
        if rms < 10:
            quality = "Excellent"
        elif rms < 50:
            quality = "Good"
        elif rms < 100:
            quality = "Fair"
        else:
            quality = "Poor"
        f.write(f"  Overall quality: {quality}\n\n")

        f.write("Individual Fix Residuals:\n")
        for i, residual in enumerate(solution["residuals"]):
            f.write(f"  Fix {i + 1}: {residual:.1f} m\n")

        f.write("\nSurvey Parameters:\n")
        f.write(
            f"  Water depth at launch: {triang_data['water_depth_anchor_launch']} m\n"
        )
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
        triang_data, solution = process_survey_file(input_file, sound_speed)

        # Look up GEBCO depth at the trilaterated anchor position
        gebco_depth = None
        if bathy_dir:
            gebco_depth = query_depth_at_position(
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
                ship_track = load_ship_track_netcdf(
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
            fig = plot_trilateration_survey(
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
        _, _, lat_str = dec2deg(abs(latitude))
        _, _, lon_str = dec2deg(abs(longitude))
        lon_hemi, lat_hemi = _hemisphere(longitude, latitude)
        print(f"\nResults for {triang_data['loc_name']}:")
        print(
            f"  Position: {abs(latitude):.6f}°{lat_hemi}, {abs(longitude):.6f}°{lon_hemi} ({lat_str}{lat_hemi}, {lon_str}{lon_hemi})"
        )
        if gebco_depth is not None:
            print(f"  GEBCO depth at anchor: {gebco_depth:.0f}m")
        print(f"  Fallback: {solution['fallback_distance']:.0f}m")
        print(f"  RMS residual: {solution['rms_residual']:.1f}m")
        generated = [
            f for f, flag in [(plot_file, save_png), (pos_file, save_txt)] if flag
        ]
        print(f"  Files generated: {', '.join(generated)}")

        return True

    except Exception as exc:  # noqa: BLE001  # reported to the user, exit status 1
        print(f"Error processing {input_file}: {exc}")
        return False


def _quality_label(rms: float) -> str:
    if rms < 10:
        return "Excellent"
    if rms < 50:
        return "Good"
    if rms < 100:
        return "Fair"
    return "Poor"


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
                triang_data, solution = process_survey_file(survey_path, sound_speed)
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
        fig = plot_multiple_solutions(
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
            fig_grid = plot_survey_grid(
                survey_results,
                bathymetry_path=bathy_dir,
                figsize=tuple(figsize) if figsize else None,
                no_title=no_title,
                no_legend=no_legend,
            )
            fig_grid.savefig(grid_file, dpi=300, bbox_inches="tight")
            plt.close(fig_grid)
            generated_files.append(grid_file)

        # Summary file
        summary_file = str(Path(output_dir) / f"{base}_summary.txt")
        if save_txt:
            print(f"Writing summary: {summary_file}")
            with Path(summary_file).open("w") as f:
                f.write("Trilatmoor Multi-Survey Results\n")
                f.write("===============================\n\n")
                f.write(f"Processed {len(survey_results)} surveys:\n\n")
                f.write(
                    f"{'Location':<10} {'Position':<30} {'Fallback':>9} {'RMS':>7} {'Quality':<9}\n"
                )
                f.write(f"{'-' * 70}\n")
                for loc_name, _triang_data, solution in survey_results:
                    latitude = solution["anchor_lat"]
                    longitude = solution["anchor_lon"]
                    fallback = solution["fallback_distance"]
                    rms = solution["rms_residual"]
                    lon_hemi, lat_hemi = _hemisphere(longitude, latitude)
                    _, _, lat_str = dec2deg(abs(latitude))
                    _, _, lon_str = dec2deg(abs(longitude))
                    pos_str = f"{lat_str}{lat_hemi}, {lon_str}{lon_hemi}"
                    f.write(
                        f"{loc_name:<10} {pos_str:<30} {fallback:>9.0f} {rms:>7.1f} {_quality_label(rms):<9}\n"
                    )
            generated_files.append(summary_file)

        # Console summary table
        print(
            f"\n{'Location':<10} {'Position':<30} {'Fallback':>9} {'RMS':>7} {'Quality'}"
        )
        print("-" * 65)
        for loc_name, _triang_data, solution in survey_results:
            latitude = solution["anchor_lat"]
            longitude = solution["anchor_lon"]
            lon_hemi, lat_hemi = _hemisphere(longitude, latitude)
            _, _, lat_str = dec2deg(abs(latitude))
            _, _, lon_str = dec2deg(abs(longitude))
            pos_str = f"{lat_str}{lat_hemi}, {lon_str}{lon_hemi}"
            print(
                f"{loc_name:<10} {pos_str:<30} {solution['fallback_distance']:>9.0f} "
                f"{solution['rms_residual']:>7.1f} {_quality_label(solution['rms_residual'])}"
            )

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
        )

    if success:
        print("\nProcessing completed successfully!")
        sys.exit(0)
    else:
        print("\nProcessing failed!")
        sys.exit(1)


if __name__ == "__main__":
    main()
