"""Core trilateration algorithm for determining anchor positions.

Based on MATLAB solve_anchor.m using least-squares solution.
"""

import numpy as np

from .coordinates import vincenty_distance, vincenty_forward
from .ranges import horizontal_range, sound_speed_correction
from .readers import read_survey


def solve_anchor_position(
    triang_data: dict,
    true_sound_speed: float = 1503,
    measured_sound_speed: float = 1507,
) -> dict:
    """Solve for anchor position using trilateration with multiple ship positions.

    Based on MATLAB solve_anchor.m and f_run_anchor.m functions.

    Parameters
    ----------
    triang_data : dict
        Survey data containing ship positions and ranges with keys:
        - 'latitudes', 'longitudes', 'ranges', 'water_depth_anchor_launch'
        - 'release_height', 'transducer_depth'
    true_sound_speed : float
        Actual sound speed (m/s), default 1503 m/s
    measured_sound_speed : float
        Sound speed used by transducer (m/s), default 1507 m/s

    Returns
    -------
    dict
        Solution with keys: 'anchor_lat', 'anchor_lon', 'fallback_distance',
        'max_residual', 'rms_residual', 'residuals', 'horizontal_ranges'

    Raises
    ------
    ValueError
        If there are fewer than three ranges, the release is not below the transducer,
        or a range is shorter than the vertical distance between them

    """
    # Count valid fixes (non-zero ranges)
    valid_fixes = sum(1 for rr in triang_data["ranges"] if rr > 0)
    if valid_fixes < 3:
        raise ValueError("Need at least 3 position fixes for trilateration")

    # Correct ranges for sound speed
    corrected_ranges = sound_speed_correction(
        triang_data["ranges"], measured_sound_speed, true_sound_speed
    )

    # Convert to horizontal ranges
    vertical_separation = (
        triang_data["water_depth_anchor_launch"]
        - triang_data["release_height"]
        - triang_data["transducer_depth"]
    )
    if vertical_separation <= 0:
        raise ValueError(
            f"The release is {-vertical_separation:.0f} m above the transducer: check "
            "the water depth, which is positive, and the other depths in the survey"
        )
    horizontal_ranges = []
    positions = []

    for latitude, longitude, range_val in zip(
        triang_data["latitudes"],
        triang_data["longitudes"],
        corrected_ranges,
        strict=True,
    ):
        if range_val > 0:  # Skip anchor drop position (range = 0)
            if range_val < vertical_separation:
                raise ValueError(
                    f"Range {len(positions) + 1} is {range_val:.0f} m after the sound "
                    f"speed correction, shorter than the {vertical_separation:.0f} m "
                    "between the transducer and the release"
                )
            h_range = horizontal_range(
                range_val,
                triang_data["water_depth_anchor_launch"],
                triang_data["release_height"],
                triang_data["transducer_depth"],
            )
            horizontal_ranges.append(h_range)
            positions.append((longitude, latitude))

    # Initial estimate: center of ship positions. Longitudes are averaged as offsets
    # from the first one, so that a survey can cross 180 degrees.
    longitudes, latitudes = zip(*positions, strict=True)
    lon_offsets = (np.array(longitudes) - longitudes[0] + 180) % 360 - 180
    lon0 = longitudes[0] + np.mean(lon_offsets)
    lat0 = np.mean(latitudes)

    # Solve using least squares approach
    anchor_lon, anchor_lat = _solve_trilateration(
        positions, horizontal_ranges, lon0, lat0
    )

    # Calculate residuals
    residuals = _calculate_residuals(
        positions, horizontal_ranges, anchor_lon, anchor_lat
    )

    # Calculate fallback distance from deployment position
    deploy_lat = triang_data["latitudes"][0]
    deploy_lon = triang_data["longitudes"][0]
    fallback_distance, _, _ = vincenty_distance(
        deploy_lon, deploy_lat, anchor_lon, anchor_lat
    )

    # Error statistics
    max_residual = np.max(residuals)
    rms_residual = np.sqrt(np.mean(np.array(residuals) ** 2))

    return {
        "anchor_lat": anchor_lat,
        "anchor_lon": anchor_lon,
        "fallback_distance": fallback_distance,
        "max_residual": max_residual,
        "rms_residual": rms_residual,
        "residuals": residuals.tolist(),
        "horizontal_ranges": [float(rr) for rr in horizontal_ranges],
    }


def _solve_trilateration(
    positions: list[tuple[float, float]], ranges: list[float], lon0: float, lat0: float
) -> tuple[float, float]:
    """Solve trilateration using least squares approach.

    Based on MATLAB solve_anchor.m algorithm.

    Parameters
    ----------
    positions : List[Tuple[float, float]]
        Ship positions as (lon, lat) tuples in decimal degrees
    ranges : List[float]
        Horizontal ranges in meters
    lon0, lat0 : float
        Initial position estimate in decimal degrees

    Returns
    -------
    Tuple[float, float]
        Solved position as (lon, lat) in decimal degrees

    """
    n_fixes = len(positions)
    ranges = np.array(ranges)

    # Convert positions to Cartesian coordinates relative to initial estimate
    x = np.zeros(n_fixes)
    y = np.zeros(n_fixes)

    for i, (lon, lat) in enumerate(positions):
        dist, azimuth, _ = vincenty_distance(lon0, lat0, lon, lat)
        azimuth_rad = np.radians(azimuth)
        x[i] = dist * np.sin(azimuth_rad)  # East
        y[i] = dist * np.cos(azimuth_rad)  # North

    # Set up least squares problem: A * solution = b
    # where solution = [delta_x, delta_y] is correction to initial estimate

    # Calculate terms
    xyr = x**2 + y**2 - ranges**2

    # Build matrices for overdetermined system
    A = np.zeros((n_fixes, 2))
    b = np.zeros(n_fixes)

    # Use differences between consecutive equations
    for i in range(n_fixes - 1):
        b[i] = xyr[i] - xyr[i + 1]
        A[i, 0] = 2 * (x[i] - x[i + 1])  # d/dx
        A[i, 1] = 2 * (y[i] - y[i + 1])  # d/dy

    # Add final equation (difference with first)
    b[n_fixes - 1] = xyr[n_fixes - 1] - xyr[0]
    A[n_fixes - 1, 0] = 2 * (x[n_fixes - 1] - x[0])
    A[n_fixes - 1, 1] = 2 * (y[n_fixes - 1] - y[0])

    # Solve least squares: solution = (A^T A)^-1 A^T b
    try:
        solution = np.linalg.lstsq(A, b, rcond=None)[0]
    except np.linalg.LinAlgError as err:
        raise ValueError("Unable to solve trilateration - singular matrix") from err

    # Convert solution back to geographic coordinates
    delta_x, delta_y = solution

    # Calculate distance and azimuth of correction
    correction_dist = np.sqrt(delta_x**2 + delta_y**2)
    correction_azimuth = np.degrees(np.arctan2(delta_x, delta_y))

    # Apply correction to get final position
    anchor_lon, anchor_lat, _ = vincenty_forward(
        lon0, lat0, correction_azimuth, correction_dist
    )

    return anchor_lon, anchor_lat


def _calculate_residuals(
    positions: list[tuple[float, float]],
    ranges: list[float],
    anchor_lon: float,
    anchor_lat: float,
) -> np.ndarray:
    """Calculate residual errors between measured and calculated ranges.

    Parameters
    ----------
    positions : List[Tuple[float, float]]
        Ship positions as (lon, lat) tuples
    ranges : List[float]
        Measured horizontal ranges in meters
    anchor_lon, anchor_lat : float
        Calculated anchor position in decimal degrees

    Returns
    -------
    np.ndarray
        Residual errors in meters

    """
    residuals = []

    for (lon, lat), measured_range in zip(positions, ranges, strict=True):
        calculated_distance, _, _ = vincenty_distance(lon, lat, anchor_lon, anchor_lat)
        residual = abs(calculated_distance - measured_range)
        residuals.append(residual)

    return np.array(residuals)


def process_survey_file(
    survey_path: str, sound_speed: float | None = None
) -> tuple[dict, dict]:
    """Read a survey file and solve for the anchor position.

    Parameters
    ----------
    survey_path : str
        Path to the survey data file
    sound_speed : float, optional
        Sound speed of the water in m/s, instead of the value in the file

    Returns
    -------
    triang_data : dict
        Survey data
    solution : dict
        Trilateration solution

    """
    triang_data = read_survey(survey_path)
    if sound_speed is None:
        sound_speed = triang_data.get("sound_speed", 1500)

    solution = solve_anchor_position(triang_data, true_sound_speed=sound_speed)

    return triang_data, solution
