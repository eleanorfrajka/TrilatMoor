"""Trilaterate Moor - Python package for seafloor mooring position determination.

This package provides tools for trilateration/triangulation of seafloor moorings
using acoustic ranging from ship positions.
"""

from .coordinates import dec2deg, deg2dec, vincenty_distance, vincenty_forward
from .plotters import fig_survey, fig_survey_grid, fig_surveys, write_figure
from .ranges import horizontal_range, sound_speed_correction
from .readers import (
    read_bathymetry,
    read_ship_track,
    read_survey,
    read_water_depth,
)
from .solve_anchor import process_survey_file, solve_anchor_position

__version__ = "0.1.0"
__all__ = [
    "solve_anchor_position",
    "vincenty_distance",
    "vincenty_forward",
    "dec2deg",
    "deg2dec",
    "sound_speed_correction",
    "horizontal_range",
    "process_survey_file",
    "read_survey",
    "read_bathymetry",
    "read_ship_track",
    "read_water_depth",
    "fig_survey",
    "fig_surveys",
    "fig_survey_grid",
    "write_figure",
]
