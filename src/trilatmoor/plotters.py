"""Figures of the surveys: ship positions, range circles and anchor positions.

Based on MATLAB f_run_anchor.m plotting functionality.
"""

import textwrap
from datetime import datetime
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.gridspec import GridSpec
from matplotlib.lines import Line2D
from matplotlib.ticker import MaxNLocator

from .coordinates import dec2deg, vincenty_forward
from .readers import read_bathymetry, read_ship_track, read_water_depth

SURVEY_COLORS = ("red", "blue", "green", "orange", "purple", "brown")


def fig_survey(
    triang_data: dict,
    solution: dict,
    *,
    ship_track: dict | None = None,
    bathymetry: dict | str | None = None,
    save_figure: str | None = None,
    figsize: tuple[int, int] = (10, 8),
    no_title: bool = False,
    no_legend: bool = False,
) -> plt.Figure:
    """Create the figure of one survey: ship positions, range circles, and solution.

    Based on the plotting functionality in MATLAB f_run_anchor.m.

    Parameters
    ----------
    triang_data : dict
        Trilateration survey data
    solution : dict
        Anchor position solution
    ship_track : dict, optional
        Ship track data with 'lat', 'lon' keys for plotting ship path
    bathymetry : dict or str, optional
        Bathymetry data with 'lat', 'lon', 'depth' keys, or path to NetCDF file
    save_figure : str, optional
        Filename to save figure (e.g., 'trilateration.png')
    figsize : tuple, optional
        Figure size (width, height) in inches.
    no_title : bool
        Omit the figure title.
    no_legend : bool
        Omit the figure legend.

    Returns
    -------
    plt.Figure
        Matplotlib figure object

    """
    # Extract data
    anchor_latitude = solution["anchor_lat"]
    anchor_longitude = solution["anchor_lon"]
    deploy_latitude = triang_data["latitudes"][0]
    deploy_longitude = triang_data["longitudes"][0]

    # Calculate plot bounds first — needed to load only the regional bathymetry subset
    west, east, south, north = _limits_around_anchor(solution, margin_factor=1.2)

    # Expand bounds to fill figsize with geographically correct proportions so
    # that set_aspect(adjustable='box') fills the axes without shrinking it.
    center_longitude = (west + east) / 2
    center_latitude = (south + north) / 2
    cos_latitude = np.cos(np.radians(center_latitude))
    longitude_half = (east - west) / 2
    latitude_half = (north - south) / 2
    figure_width, figure_height = figsize if figsize else (10, 8)
    figure_aspect = figure_width / figure_height
    map_aspect = (longitude_half * cos_latitude) / latitude_half
    if map_aspect < figure_aspect:
        longitude_half = latitude_half * figure_aspect / cos_latitude
    else:
        latitude_half = longitude_half * cos_latitude / figure_aspect
    west = center_longitude - longitude_half
    east = center_longitude + longitude_half
    south = center_latitude - latitude_half
    north = center_latitude + latitude_half

    # Handle bathymetry parameter — load only the regional subset for efficiency.
    # Use a generous margin so contour lines that originate outside the plot area
    # are computed fully and then clipped cleanly at the axes boundary.
    gebco_depth = None
    bathymetry_margin = 0.5  # degrees beyond plot bounds
    if isinstance(bathymetry, str):
        gebco_depth = read_water_depth(bathymetry, anchor_latitude, anchor_longitude)
        bathymetry = read_bathymetry(
            bathymetry,
            longitude_bounds=(west - bathymetry_margin, east + bathymetry_margin),
            latitude_bounds=(south - bathymetry_margin, north + bathymetry_margin),
        )
    elif isinstance(bathymetry, dict):
        gebco_depth = _nearest_water_depth(
            bathymetry, anchor_latitude, anchor_longitude
        )

    # Create figure with constrained layout so decorations (title, labels,
    # legend) are handled before the axes size is determined, which lets
    # set_aspect work correctly without shrinking the axes to a tiny square.
    fig, ax = plt.subplots(figsize=figsize, layout="constrained")

    # Compute contours over a region slightly wider than the tight display so
    # the marching-squares path is complete and clips cleanly at the axes limits.
    # Using the full bathymetry_margin (0.5°) makes the isobath a multi-thousand-vertex
    # global path whose tight-area segment can vanish; a modest margin (0.05°, ≈5km)
    # gives ~12 extra GEBCO cells per side — enough for well-formed paths without
    # changing the isobath topology relative to the display area.
    contour_margin = 0.05
    if bathymetry is not None:
        anchor_depth = triang_data.get("water_depth_anchor_launch")
        draw_bathymetry(
            ax,
            bathymetry,
            [west - contour_margin, east + contour_margin],
            [south - contour_margin, north + contour_margin],
            anchor_depth=anchor_depth,
        )

    if ship_track is not None:
        track_line = draw_ship_track(ax, ship_track, (west, east, south, north))
        if track_line is None:
            ax.text(
                0.02,
                0.98,
                "Ship track outside view",
                transform=ax.transAxes,
                fontsize=8,
                alpha=0.7,
                verticalalignment="top",
            )

    # Plot range circles and ship positions
    draw_range_circles(ax, triang_data, solution)

    draw_position_uncertainty(ax, solution, label="Position uncertainty (95 %)")

    # Plot anchor positions
    ax.plot(
        deploy_longitude,
        deploy_latitude,
        "go",
        markersize=8,
        markeredgecolor="green",
        markerfacecolor="lightgreen",
        label="Anchor deployment",
    )
    ax.plot(
        anchor_longitude,
        anchor_latitude,
        "ro",
        markersize=8,
        markeredgecolor="red",
        markerfacecolor="red",
        label="Calculated anchor position",
    )

    # Plot fallback line
    ax.plot(
        [deploy_longitude, anchor_longitude],
        [deploy_latitude, anchor_latitude],
        "m:",
        linewidth=2,
        label=f"Fallback: {solution['fallback_distance']:.0f}m",
    )

    # Add position label
    draw_anchor_label(ax, solution)

    # Formatting
    ax.set_xlim(west, east)
    ax.set_ylim(south, north)
    ax.set_aspect(1.0 / np.cos(np.radians(anchor_latitude)))
    ax.grid(True, alpha=0.3)
    ax.set_xlabel("Longitude")
    ax.set_ylabel("Latitude")
    if not no_legend:
        ax.legend(loc="lower right")

    if not no_title:
        loc_name = triang_data["loc_name"]
        water_depth = triang_data["water_depth_anchor_launch"]
        release_height = triang_data["release_height"]
        transducer_depth = triang_data["transducer_depth"]
        title1 = f"Trilateration: {loc_name}"
        if gebco_depth is not None:
            title2 = (
                f"Launch depth: {water_depth:.0f}m, GEBCO: {gebco_depth:.0f}m, "
                f"Release height: {release_height:.0f}m, Transducer: {transducer_depth:.0f}m"
            )
        else:
            title2 = f"Water depth: {water_depth:.0f}m, Release height: {release_height:.0f}m, Transducer: {transducer_depth:.0f}m"
        title3 = (
            f"Position uncertainty (95 %): {solution['position_uncertainty']:.0f} m, "
            f"RMS residual: {solution['rms_residual']:.1f} m"
        )
        warnings = [f"Check: {text}" for text in solution["warnings"]]
        ax.set_title("\n".join([title1, title2, title3, *warnings]), pad=20)

    # Format axis ticks to degrees/minutes
    _format_coordinate_ticks(ax)

    # Save if requested
    if save_figure:
        write_figure(fig, save_figure)

    return fig


def _limits_around_anchor(
    solution: dict, margin_factor: float
) -> tuple[float, float, float, float]:
    """Return (west, east, south, north) that hold the largest range circle."""
    latitude = solution["anchor_lat"]
    longitude = solution["anchor_lon"]
    latitude_margin = max(solution["horizontal_ranges"]) / 111320 * margin_factor
    longitude_margin = latitude_margin / np.cos(np.radians(latitude))
    return (
        longitude - longitude_margin,
        longitude + longitude_margin,
        latitude - latitude_margin,
        latitude + latitude_margin,
    )


def _nearest_water_depth(
    bathymetry: dict, latitude: float, longitude: float
) -> float | None:
    """Return the depth of the nearest grid point, None on land or without data."""
    if bathymetry["depth"].size == 0:
        return None

    latitude_idx = np.abs(bathymetry["lat"] - latitude).argmin()
    longitude_idx = np.abs(bathymetry["lon"] - longitude).argmin()
    water_depth = float(bathymetry["depth"][latitude_idx, longitude_idx])
    return water_depth if water_depth > 0 else None


def draw_ship_track(
    ax: plt.Axes,
    ship_track: dict,
    limits: tuple[float, float, float, float],
    *,
    max_points: int = 500,
    alpha: float = 0.5,
    linewidth: float = 0.8,
) -> Line2D | None:
    """Draw the part of the ship track within (west, east, south, north).

    Returns the line, or None if no position is within the limits.
    """
    west, east, south, north = limits
    longitude = np.array(ship_track["lon"])
    latitude = np.array(ship_track["lat"])
    in_view = (
        (longitude >= west)
        & (longitude <= east)
        & (latitude >= south)
        & (latitude <= north)
    )
    if not in_view.any():
        return None

    step = max(1, in_view.sum() // max_points)
    longitude = longitude[in_view][::step]
    latitude = latitude[in_view][::step]
    (line,) = ax.plot(
        longitude,
        latitude,
        "k-",
        alpha=alpha,
        linewidth=linewidth,
        label=f"Ship track ({len(longitude)} pts)",
    )
    return line


def draw_bathymetry(
    ax: plt.Axes,
    bathymetry: dict,
    longitude_limits: list[float],
    latitude_limits: list[float],
    *,
    anchor_depth: float | None = None,
) -> None:
    """Draw isobaths within the limits, closer together around the anchor depth."""
    longitude_idx = np.flatnonzero(
        (bathymetry["lon"] >= longitude_limits[0])
        & (bathymetry["lon"] <= longitude_limits[1])
    )
    latitude_idx = np.flatnonzero(
        (bathymetry["lat"] >= latitude_limits[0])
        & (bathymetry["lat"] <= latitude_limits[1])
    )
    region = {
        "lon": bathymetry["lon"][longitude_idx],
        "lat": bathymetry["lat"][latitude_idx],
        "depth": bathymetry["depth"][np.ix_(latitude_idx, longitude_idx)],
    }

    # Coarse levels for the whole region plus 50 m levels around the anchor depth, so
    # that the isobath nearest to the deployment site is always included.
    levels = set(range(200, 6001, 200))
    if anchor_depth is not None:
        center = round(anchor_depth / 50) * 50
        levels.update(range(max(50, center - 200), center + 251, 50))
    draw_isobaths(ax, region, sorted(levels), fontsize=8, inline_spacing=10)


def draw_isobaths(
    ax: plt.Axes,
    bathymetry: dict,
    levels: list[int],
    *,
    fontsize: int = 9,
    inline_spacing: int = 5,
) -> None:
    """Draw and label the isobaths that are within the depth range of the data."""
    depth = bathymetry["depth"]
    if depth.size == 0:
        return
    depth_min, depth_max = np.nanmin(depth), np.nanmax(depth)
    levels = [level for level in levels if depth_min <= level <= depth_max]
    if levels:
        contours = ax.contour(
            bathymetry["lon"],
            bathymetry["lat"],
            depth,
            levels=levels,
            colors="black",
            alpha=0.7,
            linewidths=1.0,
        )
        ax.clabel(
            contours,
            inline=True,
            fontsize=fontsize,
            fmt="%0.0fm",
            inline_spacing=inline_spacing,
        )


def _ship_positions(triang_data: dict) -> list[tuple[float, float]]:
    """Return the (longitude, latitude) of the ship at each range measurement."""
    return [
        (longitude, latitude)
        for latitude, longitude, slant_range in zip(
            triang_data["latitudes"],
            triang_data["longitudes"],
            triang_data["ranges"],
            strict=True,
        )
        if slant_range > 0  # 0 marks the anchor drop
    ]


def draw_range_circles(
    ax: plt.Axes,
    triang_data: dict,
    solution: dict,
    *,
    color: str | None = None,
    alpha: float = 0.7,
) -> None:
    """Draw the ship positions and the range circle around each.

    With a color, for figures of several surveys, the markers are smaller. Without one,
    the first three positions are blue, the others red, and all are numbered.
    """
    for ii, ((longitude, latitude), horizontal_range) in enumerate(
        zip(_ship_positions(triang_data), solution["horizontal_ranges"], strict=True)
    ):
        if color is None:
            fix_color = "blue" if ii < 3 else "red"
            marker = {"markersize": 8}
            ax.text(longitude, latitude, f" {ii + 1}", fontsize=10, color=fix_color)
        else:
            fix_color = color
            marker = {"markersize": 6, "alpha": 0.8}
        ax.plot(longitude, latitude, "+", color=fix_color, markeredgewidth=2, **marker)
        circle_longitudes, circle_latitudes = _generate_range_circle(
            longitude, latitude, horizontal_range
        )
        ax.plot(
            circle_longitudes,
            circle_latitudes,
            color=fix_color,
            linewidth=1,
            alpha=alpha,
        )


def draw_position_uncertainty(
    ax: plt.Axes, solution: dict, *, color: str = "red", label: str | None = None
) -> None:
    """Fill the ellipse that holds the anchor with 95 % probability."""
    angles = np.linspace(0, 2 * np.pi, 72)
    along = solution["position_uncertainty"] * np.cos(angles)
    across = solution["position_uncertainty_across"] * np.sin(angles)
    azimuths = solution["position_uncertainty_azimuth"] + np.degrees(
        np.arctan2(across, along)
    )
    longitudes, latitudes, _ = zip(
        *(
            vincenty_forward(
                solution["anchor_lon"], solution["anchor_lat"], azimuth, distance
            )
            for azimuth, distance in zip(azimuths, np.hypot(along, across), strict=True)
        ),
        strict=True,
    )
    ax.fill(longitudes, latitudes, color=color, alpha=0.25, linewidth=0, label=label)


def _generate_range_circle(
    center_lon: float, center_latitude: float, radius: float, num_points: int = 360
) -> tuple[list[float], list[float]]:
    """Generate points for a range circle around a center point."""
    azimuths = np.linspace(0, 360, num_points, endpoint=False)
    circle_longitudes = []
    circle_latitudes = []

    for azimuth in azimuths:
        lon, lat, _ = vincenty_forward(center_lon, center_latitude, azimuth, radius)
        circle_longitudes.append(lon)
        circle_latitudes.append(lat)

    # Close the circle
    circle_longitudes.append(circle_longitudes[0])
    circle_latitudes.append(circle_latitudes[0])

    return circle_longitudes, circle_latitudes


def draw_anchor_label(ax: plt.Axes, solution: dict) -> None:
    """Draw the anchor position as text beside the anchor."""
    anchor_latitude = solution["anchor_lat"]
    anchor_longitude = solution["anchor_lon"]

    _, _, latitude_text = dec2deg(anchor_latitude)
    _, _, longitude_text = dec2deg(anchor_longitude)

    # Determine hemispheres
    latitude_hemisphere = "N" if anchor_latitude >= 0 else "S"
    longitude_hemisphere = "E" if anchor_longitude >= 0 else "W"

    position_text = (
        f"{latitude_text}{latitude_hemisphere}\n{longitude_text}{longitude_hemisphere}"
    )

    # Place label offset from anchor position
    xlim = ax.get_xlim()
    ylim = ax.get_ylim()
    x_offset = (xlim[1] - xlim[0]) * 0.02
    y_offset = (ylim[1] - ylim[0]) * 0.02

    ax.text(
        anchor_longitude + x_offset,
        anchor_latitude + y_offset,
        position_text,
        bbox={"boxstyle": "round,pad=0.3", "facecolor": "white", "alpha": 0.8},
        fontsize=9,
        verticalalignment="bottom",
    )


def _format_coordinate_ticks(
    ax: plt.Axes, max_xticks: int = 5, max_yticks: int = 6
) -> None:
    """Format axis ticks as degrees/minutes with hemisphere labels.

    Limits tick count via MaxNLocator to prevent label overlap, and rotates
    x-axis labels 30° because longitude strings are wider than plain numbers.
    """

    def _coord_label(value: float, is_lon: bool) -> str:
        if value == 0:
            return "0°"
        _, _, deg_str = dec2deg(abs(value))
        positive, negative = ("E", "W") if is_lon else ("N", "S")
        hemi = positive if value >= 0 else negative
        return f"{deg_str}{hemi}"

    # Latitude (y): limit tick count, keep labels horizontal
    ax.yaxis.set_major_locator(MaxNLocator(nbins=max_yticks, prune="both"))
    ylim = ax.get_ylim()
    yticks = [t for t in ax.get_yticks() if ylim[0] <= t <= ylim[1]]
    ax.set_yticks(yticks)
    ax.set_yticklabels([_coord_label(t, is_lon=False) for t in yticks])

    # Longitude (x): limit tick count, rotate to avoid overlap
    ax.xaxis.set_major_locator(MaxNLocator(nbins=max_xticks, prune="both"))
    xlim = ax.get_xlim()
    xticks = [t for t in ax.get_xticks() if xlim[0] <= t <= xlim[1]]
    ax.set_xticks(xticks)
    ax.set_xticklabels(
        [_coord_label(t, is_lon=True) for t in xticks],
        rotation=30,
        ha="right",
    )


def write_figure(fig: plt.Figure, figure_path: str) -> None:
    """Write a figure to a file with cropped whitespace, like the MATLAB crop() function.

    Parameters
    ----------
    fig : plt.Figure
        Figure to save
    figure_path : str
        File to write

    """
    fig.savefig(figure_path, dpi=300, bbox_inches="tight", pad_inches=0.1)
    print(f"Figure saved: {figure_path}")


def fig_surveys(
    solutions: list[tuple[str, dict, dict]],
    *,
    bathymetry_path: str | None = None,
    ship_track_path: str | None = None,
    figsize: tuple[int, int] = (10, 8),
    colors: list[str] | None = None,
    no_title: bool = False,
    no_legend: bool = False,
    time_start: datetime | None = None,
    time_end: datetime | None = None,
) -> plt.Figure:
    """Create one figure of several surveys.

    Parameters
    ----------
    solutions : list of tuple
        List of (loc_name, triang_data, solution) tuples
    bathymetry_path : str, optional
        Path to bathymetry NetCDF file
    ship_track_path : str, optional
        Path to ship track NetCDF file
    figsize : tuple, optional
        Figure size (width, height)
    colors : list of str, optional
        Colors for each survey. If None, uses default colors
    no_title : bool
        Omit the figure title.
    no_legend : bool
        Omit the figure legend.
    time_start, time_end : datetime, optional
        Limits of the ship track that is drawn. Default: all of it.

    Returns
    -------
    fig : matplotlib.figure.Figure
        The figure object

    """
    if not solutions:
        raise ValueError("No solutions provided")

    # Set up the plot
    fig, ax = plt.subplots(figsize=figsize)

    draw_surveys(
        ax,
        solutions,
        bathymetry_path=bathymetry_path,
        ship_track_path=ship_track_path,
        colors=colors,
        time_start=time_start,
        time_end=time_end,
    )

    if not no_title:
        ax.set_title(
            "Multi-Survey Trilateration Results\n"
            "Range circles (○), deployment positions (□), anchor positions (★)",
            fontsize=12,
            fontweight="bold",
            pad=20,
        )

    _format_coordinate_ticks(ax)
    if not no_legend:
        ax.legend(bbox_to_anchor=(1.05, 1), loc="upper left")
    plt.tight_layout()

    return fig


def draw_surveys(
    ax: plt.Axes,
    solutions: list[tuple[str, dict, dict]],
    *,
    bathymetry_path: str | None = None,
    ship_track_path: str | None = None,
    colors: list[str] | None = None,
    time_start: datetime | None = None,
    time_end: datetime | None = None,
) -> None:
    """Draw several surveys on one map, with limits that hold all positions.

    Bathymetry or a ship track that cannot be read is left out, with a message.
    """
    colors = colors or SURVEY_COLORS

    # Calculate plot bounds
    longitudes = []
    latitudes = []

    for _, triang_data, solution in solutions:
        # Add all ship positions and anchor position
        longitudes.extend(triang_data["longitudes"])
        latitudes.extend(triang_data["latitudes"])
        longitudes.append(solution["anchor_lon"])
        latitudes.append(solution["anchor_lat"])

    # Set plot bounds with margin
    latitude_range = max(latitudes) - min(latitudes)
    longitude_range = max(longitudes) - min(longitudes)

    margin_factor = 0.1
    latitude_margin = latitude_range * margin_factor if latitude_range > 0 else 0.01
    longitude_margin = longitude_range * margin_factor if longitude_range > 0 else 0.01

    west = min(longitudes) - longitude_margin
    east = max(longitudes) + longitude_margin
    south = min(latitudes) - latitude_margin
    north = max(latitudes) + latitude_margin

    # Load and plot bathymetry if available
    if bathymetry_path and Path(bathymetry_path).exists():
        try:
            bathymetry = read_bathymetry(
                bathymetry_path,
                longitude_bounds=(west - 1, east + 1),
                latitude_bounds=(south - 1, north + 1),
                subsample=2,
            )
            draw_isobaths(ax, bathymetry, [600, 700, 800, 900, 1000, 1100])
        except (IndexError, OSError, TypeError, ValueError) as exc:
            print(f"Could not load bathymetry: {exc}")

    # Load and plot ship track if available
    if ship_track_path and Path(ship_track_path).exists():
        try:
            ship_track = read_ship_track(
                ship_track_path,
                subsample_minutes=1,
                time_start=time_start,
                time_end=time_end,
            )
            draw_ship_track(
                ax,
                ship_track,
                (west - 1, east + 1, south - 1, north + 1),
                max_points=1000,
                alpha=0.4,
                linewidth=0.6,
            )
        except (OSError, TypeError, ValueError) as exc:
            print(f"Could not load ship track: {exc}")

    # Plot all surveys
    for ii, (loc_name, triang_data, solution) in enumerate(solutions):
        color = colors[ii % len(colors)]

        # Plot range circles and ship positions
        draw_range_circles(ax, triang_data, solution, color=color, alpha=0.4)
        draw_position_uncertainty(ax, solution, color=color)

        # Plot deployment location
        deploy_latitude = triang_data["latitudes"][0]
        deploy_longitude = triang_data["longitudes"][0]
        ax.plot(
            deploy_longitude,
            deploy_latitude,
            "s",
            color=color,
            markersize=8,
            markeredgecolor="black",
            markeredgewidth=1,
            label=f"{loc_name} - Deployment",
        )

        # Plot final anchor position
        anchor_latitude = solution["anchor_lat"]
        anchor_longitude = solution["anchor_lon"]
        ax.plot(
            anchor_longitude,
            anchor_latitude,
            "*",
            color=color,
            markersize=12,
            markeredgecolor="black",
            markeredgewidth=1,
            label=f"{loc_name} - Anchor",
        )

        # Plot fallback line
        ax.plot(
            [deploy_longitude, anchor_longitude],
            [deploy_latitude, anchor_latitude],
            "--",
            color=color,
            linewidth=2,
            alpha=0.8,
        )

    # Set plot limits and formatting
    ax.set_xlim(west, east)
    ax.set_ylim(south, north)
    ax.grid(True, alpha=0.3)
    ax.set_xlabel("Longitude", fontsize=12)
    ax.set_ylabel("Latitude", fontsize=12)

    # Set aspect ratio for correct circles at high latitudes
    center_latitude = (south + north) / 2
    lat_lon_ratio = 1.0 / np.cos(np.radians(center_latitude))
    ax.set_aspect(lat_lon_ratio)


def fig_survey_grid(
    solutions: list[tuple[str, dict, dict]],
    *,
    bathymetry_path: str | None = None,
    figsize: tuple[int, int] | None = None,
    colors: list[str] | None = None,
    no_title: bool = False,
    no_legend: bool = False,
) -> plt.Figure:
    """Create a grid figure with an overview map on top and per-mooring subplots below.

    Parameters
    ----------
    solutions : list of tuple
        List of (loc_name, triang_data, solution) tuples
    bathymetry_path : str, optional
        Path to bathymetry NetCDF file
    figsize : tuple, optional
        Figure size (width, height). Defaults to (20, 6 + 5 * n_subplot_rows).
    colors : list of str, optional
        Colors for each survey. If None, uses default colors.
    no_title : bool
        Omit the figure titles.
    no_legend : bool
        Omit the figure legends.

    Returns
    -------
    fig : matplotlib.figure.Figure
        The figure object

    """
    colors = colors or SURVEY_COLORS

    if not solutions:
        raise ValueError("No solutions provided")

    n = len(solutions)
    n_cols = min(n, 3)
    n_subplot_rows = (n + 2) // 3  # ceil(n / 3)
    n_rows = 1 + n_subplot_rows

    if figsize is None:
        figsize = (20, 6 + 5 * n_subplot_rows)

    fig = plt.figure(figsize=figsize)
    gs = GridSpec(n_rows, n_cols, figure=fig, hspace=0.35, wspace=0.3)

    # --- Overview panel (top row, full width) ---
    ax_main = fig.add_subplot(gs[0, :])

    draw_surveys(ax_main, solutions, bathymetry_path=bathymetry_path, colors=colors)
    if not no_title:
        ax_main.set_title(
            "Trilateration Survey Overview\n"
            "Range circles (○), deployment positions (□), anchor positions (★)",
            fontsize=12,
            fontweight="bold",
            pad=10,
        )
    _format_coordinate_ticks(ax_main)
    if not no_legend:
        ax_main.legend(bbox_to_anchor=(1.02, 1), loc="upper left", fontsize=9)

    # --- Individual per-mooring subplots (bottom rows) ---
    for ii, (loc_name, triang_data, solution) in enumerate(solutions):
        row = 1 + ii // n_cols
        col = ii % n_cols
        ax = fig.add_subplot(gs[row, col])
        color = colors[ii % len(colors)]

        draw_range_circles(ax, triang_data, solution, color=color, alpha=0.4)
        draw_position_uncertainty(ax, solution, color=color, label="95 %")

        deploy_latitude = triang_data["latitudes"][0]
        deploy_longitude = triang_data["longitudes"][0]
        anchor_latitude = solution["anchor_lat"]
        anchor_longitude = solution["anchor_lon"]

        ax.plot(
            deploy_longitude,
            deploy_latitude,
            "s",
            color=color,
            markersize=8,
            markeredgecolor="black",
            markeredgewidth=1,
            label="Deployment",
        )
        ax.plot(
            anchor_longitude,
            anchor_latitude,
            "*",
            color="black",
            markersize=10,
            markeredgewidth=1,
            label="Anchor",
        )
        ax.plot(
            [deploy_longitude, anchor_longitude],
            [deploy_latitude, anchor_latitude],
            "--",
            color=color,
            linewidth=1.5,
            alpha=0.8,
        )

        west, east, south, north = _limits_around_anchor(solution, margin_factor=1.3)
        ax.set_xlim(west, east)
        ax.set_ylim(south, north)
        ax.set_aspect(1.0 / np.cos(np.radians(anchor_latitude)))

        text = [
            f"Uncertainty (95 %): {solution['position_uncertainty']:.0f} m",
            f"RMS residual: {solution['rms_residual']:.1f} m",
            f"Fallback: {solution['fallback_distance']:.0f} m",
            *(textwrap.fill(f"Check: {tt}", 30) for tt in solution["warnings"]),
        ]
        ax.text(
            0.02,
            0.98,
            "\n".join(text),
            transform=ax.transAxes,
            verticalalignment="top",
            fontsize=8,
            bbox={"boxstyle": "round", "facecolor": "wheat", "alpha": 0.8},
        )

        if not no_title:
            ax.set_title(loc_name, fontsize=10, fontweight="bold")
        ax.grid(True, alpha=0.3)
        _format_coordinate_ticks(ax)
        if not no_legend:
            ax.legend(fontsize=7, loc="lower right")

    plt.tight_layout()
    return fig
