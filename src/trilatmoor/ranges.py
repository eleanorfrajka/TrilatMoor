"""Corrections from the measured acoustic range to the horizontal range."""

import numpy as np


def sound_speed_correction(
    measured_range: float | list[float] | np.ndarray,
    measured_speed: float = 1507,
    true_speed: float = 1503,
) -> float | np.ndarray:
    """Correct acoustic ranges for sound speed differences.

    Parameters
    ----------
    measured_range : float or array
        Measured ranges in meters
    measured_speed : float
        Sound speed used by transducer (m/s), default 1507 m/s
    true_speed : float
        True sound speed (m/s), default 1503 m/s

    Returns
    -------
    corrected_range : float or array
        Range corrected for true sound speed

    """
    return np.array(measured_range) * true_speed / measured_speed


def horizontal_range(
    slant_range: float | list[float] | np.ndarray,
    water_depth: float,
    release_height: float = 1,
    transducer_depth: float = 10,
) -> float | np.ndarray:
    """Calculate horizontal range from slant range and water depth.

    Parameters
    ----------
    slant_range : float or array
        Slant range measurements in meters
    water_depth : float
        Water depth at anchor position in meters
    release_height : float
        Height of release above seafloor in meters (default 1m)
    transducer_depth : float
        Depth of ship's transducer below surface in meters (default 10m)

    Returns
    -------
    horizontal_range : float or array
        Horizontal range in meters

    """
    vertical_separation = water_depth - release_height - transducer_depth
    return np.sqrt(np.array(slant_range) ** 2 - vertical_separation**2)
