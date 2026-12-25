"""Trilaterate Moor - Python package for seafloor mooring position determination.

This package provides tools for trilateration/triangulation of seafloor moorings
using acoustic ranging from ship positions.
"""

from .plotting import (
    load_bathymetry_netcdf,
    load_bathymetry_netcdf_subsampled,
    load_ship_track_netcdf,
    parse_survey_file,
    plot_multiple_solutions,
    plot_multiple_surveys,
    plot_survey_grid,
    plot_trilateration_survey,
    process_survey_file,
    query_depth_at_position,
    save_cropped_figure,
)
from .read_dship import parse_triangulation_file
from .solve_anchor import solve_anchor_position
from .utilities import (
    dec2deg,
    deg2dec,
    horizontal_range,
    sound_speed_correction,
    vincenty_distance,
    vincenty_forward,
)

__version__ = "0.1.0"
__all__ = [
    "solve_anchor_position",
    "vincenty_distance",
    "vincenty_forward",
    "dec2deg",
    "deg2dec",
    "sound_speed_correction",
    "horizontal_range",
    "parse_triangulation_file",
    "plot_trilateration_survey",
    "plot_survey_grid",
    "save_cropped_figure",
    "load_bathymetry_netcdf",
    "load_bathymetry_netcdf_subsampled",
    "load_ship_track_netcdf",
    "plot_multiple_surveys",
    "plot_multiple_solutions",
    "process_survey_file",
    "parse_survey_file",
    "query_depth_at_position",
]
