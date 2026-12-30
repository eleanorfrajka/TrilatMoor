"""Core trilateration algorithm for determining anchor positions.

Based on MATLAB solve_anchor.m using least-squares solution.
"""

import numpy as np

from .coordinates import vincenty_distance, vincenty_forward
from .ranges import horizontal_range, sound_speed_correction
from .readers import read_survey

RANGE_ERROR = 5  # m, one standard deviation; the deck unit's data sheet gives none
SHIP_POSITION_ERROR = (
    20  # m, mostly the distance from the GPS antenna to the transducer
)


def solve_anchor_position(
    triang_data: dict,
    true_sound_speed: float = 1503,
    measured_sound_speed: float = 1507,
    range_error: float = RANGE_ERROR,
    ship_position_error: float = SHIP_POSITION_ERROR,
) -> dict:
    """Solve for anchor position using trilateration with multiple ship positions.

    Based on MATLAB solve_anchor.m and f_run_anchor.m functions.

    Parameters
    ----------
    triang_data : dict
        Survey data containing ship positions and ranges with keys:
        - 'latitudes', 'longitudes', 'ranges', 'water_depth_anchor_launch'
        - 'release_height', 'transducer_depth'
        - 'release_serial_numbers', optional: the release that gave each range
    true_sound_speed : float
        Actual sound speed (m/s), default 1503 m/s
    measured_sound_speed : float
        Sound speed used by transducer (m/s), default 1507 m/s
    range_error : float
        Assumed error of a range (m), one standard deviation
    ship_position_error : float
        Assumed error of a ship position (m), one standard deviation, north and east

    Returns
    -------
    dict
        Solution with keys: 'anchor_lat', 'anchor_lon', 'fallback_distance',
        'max_residual', 'rms_residual', 'residuals', 'horizontal_ranges', and

        - 'position_uncertainty': long half-axis of the ellipse that holds the anchor
          with 95 % probability (m)
        - 'position_uncertainty_across': its short half-axis (m)
        - 'position_uncertainty_azimuth': direction of the long axis, 0 to 180 degrees
          clockwise from north
        - 'range_error', 'ship_position_error': the assumed errors (m)
        - 'implied_depth': water depth that fits the ranges best (m), nan if
          they are too short for the ship positions
        - 'release_depths': the same from the ranges of each release (m), by serial
          number; empty if the survey gives no serial numbers
        - 'warnings': signs of an error in the survey, as text; often empty

    Raises
    ------
    ValueError
        If there are fewer than three ranges, the ship positions are at fewer than
        three places or on one line, the release is not below the transducer,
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

    offsets = _east_north(positions, anchor_lon, anchor_lat)
    slant_ranges = corrected_ranges[corrected_ranges > 0]
    uncertainty = _estimate_uncertainty(
        offsets, slant_ranges, vertical_separation, range_error, ship_position_error
    )

    # Water depth that fits the ranges of each release
    instrument_depths = triang_data["release_height"] + triang_data["transducer_depth"]
    release_depths = {}
    if "release_serial_numbers" in triang_data:
        serial_numbers = np.array(triang_data["release_serial_numbers"])[
            corrected_ranges > 0
        ]
        for serial_number in dict.fromkeys(serial_numbers.tolist()):
            from_release = serial_numbers == serial_number
            release_depths[serial_number] = instrument_depths + _implied_separation(
                offsets[from_release], slant_ranges[from_release]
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
        "range_error": range_error,
        "ship_position_error": ship_position_error,
        "implied_depth": instrument_depths + _implied_separation(offsets, slant_ranges),
        "release_depths": release_depths,
        **uncertainty,
    }


def _east_north(
    positions: list[tuple[float, float]], longitude: float, latitude: float
) -> np.ndarray:
    """Return the distance east and north (m) of each (lon, lat) from one position."""
    offsets = []
    for ship_longitude, ship_latitude in positions:
        distance, azimuth, _ = vincenty_distance(
            longitude, latitude, ship_longitude, ship_latitude
        )
        azimuth = np.radians(azimuth)
        offsets.append((distance * np.sin(azimuth), distance * np.cos(azimuth)))
    return np.array(offsets)


def _implied_separation(offsets: np.ndarray, slant_ranges: np.ndarray) -> float:
    """Return the depth of the release below the transducer (m) that fits the ranges.

    It is nan if the ranges are shorter than the distances to the ship positions.
    """
    mean_square = (slant_ranges**2 - (offsets**2).sum(axis=1)).mean()
    return float(np.sqrt(mean_square)) if mean_square >= 0 else float("nan")


def _estimate_uncertainty(
    offsets: np.ndarray,
    slant_ranges: np.ndarray,
    vertical_separation: float,
    range_error: float,
    ship_position_error: float,
) -> dict:
    """Estimate the uncertainty of the position and look for signs of an error.

    Each fix gives (slant range)**2 = (horizontal distance)**2 + (vertical
    separation)**2. The errors are followed through half of this equation and through
    the least-squares solution, which are linear for errors small against the ranges.

    Parameters
    ----------
    offsets : np.ndarray
        Ship positions, east and north of the anchor (m)
    slant_ranges : np.ndarray
        Ranges after the sound speed correction (m)
    vertical_separation : float
        Depth of the release below the transducer from the launch depth (m)
    range_error, ship_position_error : float
        Assumed errors (m), one standard deviation

    Returns
    -------
    dict
        The 'position_uncertainty...' and 'warnings' of ``solve_anchor_position``

    """
    n_fixes = len(slant_ranges)
    variances = (slant_ranges * range_error) ** 2
    variances += (offsets**2).sum(axis=1) * ship_position_error**2

    # The solver takes differences between the fixes, in which the depth cancels.
    differences = np.eye(n_fixes) - np.roll(np.eye(n_fixes), 1, axis=1)
    to_position = -np.linalg.pinv(differences @ offsets) @ differences
    eigenvalues, eigenvectors = np.linalg.eigh(to_position * variances @ to_position.T)
    # 95 % of a normal distribution in two dimensions
    across, along = np.sqrt(-2 * np.log(0.05) * eigenvalues)
    east, north = eigenvectors[:, 1]

    # What the shift of the position leaves of the error of each fix. The mean over the
    # fixes is an error in depth, the rest a disagreement between them.
    to_remainder = np.eye(n_fixes) + offsets @ to_position
    halves = (slant_ranges**2 - (offsets**2).sum(axis=1)) / 2
    depth_term = halves.mean() - vertical_separation**2 / 2
    depth_term_error = np.sqrt((to_remainder.mean(axis=0) ** 2 * variances).sum())

    warnings = []
    if halves.mean() < 0:
        warnings.append("the ranges are too short for the ship positions")
    elif abs(depth_term) > 2 * depth_term_error:
        difference = np.sqrt(2 * halves.mean()) - vertical_separation
        comparison = "greater" if difference > 0 else "less"
        warnings.append(
            f"the ranges imply a depth {abs(difference):.0f} m {comparison} "
            "than the launch depth"
        )
    if n_fixes > 3:  # Three fixes always agree
        disagreement = np.sqrt(((halves - halves.mean()) ** 2).sum())
        to_disagreement = to_remainder - to_remainder.mean(axis=0)
        expected = np.sqrt((to_disagreement**2 * variances).sum())
        if disagreement > 2 * expected:
            warnings.append("the ranges disagree more than the assumed errors explain")

    return {
        "position_uncertainty": float(along),
        "position_uncertainty_across": float(across),
        "position_uncertainty_azimuth": float(
            np.degrees(np.arctan2(east, north)) % 180
        ),
        "warnings": warnings,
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
    x, y = _east_north(positions, lon0, lat0).T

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
    solution, _, rank, _ = np.linalg.lstsq(A, b, rcond=None)
    if rank < 2:
        raise ValueError(
            "The ranges need ship positions at three or more places, not on one line"
        )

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
    survey_path: str,
    sound_speed: float | None = None,
    range_error: float = RANGE_ERROR,
    ship_position_error: float = SHIP_POSITION_ERROR,
) -> tuple[dict, dict]:
    """Read a survey file and solve for the anchor position.

    Parameters
    ----------
    survey_path : str
        Path to the survey data file
    sound_speed : float, optional
        Sound speed of the water in m/s, instead of the value in the file
    range_error, ship_position_error : float
        Assumed errors in meters, one standard deviation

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

    solution = solve_anchor_position(
        triang_data,
        true_sound_speed=sound_speed,
        range_error=range_error,
        ship_position_error=ship_position_error,
    )

    return triang_data, solution
