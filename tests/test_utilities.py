"""Tests of the geodetic, range and coordinate functions."""

import numpy as np
import pytest

from trilatmoor import (
    dec2deg,
    deg2dec,
    horizontal_range,
    sound_speed_correction,
    vincenty_distance,
    vincenty_forward,
)
from trilatmoor.utilities import round_to_n

# (lat1, lon1, lat2, lon2, distance (m), forward azimuth (degrees)), WGS84,
# computed with geographiclib 2.x, which uses a different algorithm (Karney 2013).
GEODESICS = [
    (65.5, -29.45, 65.51, -29.43, 1449.1643480, 39.6899632),
    (
        -37.951033416,
        144.424867889,
        -37.652821139,
        143.926495528,
        54972.2710795,
        306.8681592,
    ),
    (65.0, -179.99, 65.0, 179.99, 943.5106172, 270.0090631),
    (0.0, 0.0, 0.0, 1.0, 111319.4907933, 90.0),
]


@pytest.mark.parametrize("lat1, lon1, lat2, lon2, distance, azimuth", GEODESICS)
def test_vincenty_distance(lat1, lon1, lat2, lon2, distance, azimuth):
    result = vincenty_distance(lon1, lat1, lon2, lat2)
    assert result[0] == pytest.approx(distance, abs=1e-5)
    assert result[1] == pytest.approx(azimuth, abs=1e-6)


def test_vincenty_distance_same_point():
    assert vincenty_distance(-29.0, 65.0, -29.0, 65.0)[0] == 0


@pytest.mark.xfail(strict=True, reason="returns 0 m for points on one longitude")
def test_vincenty_distance_same_longitude():
    distance, azimuth, _ = vincenty_distance(-29.0, 65.51, -29.0, 65.5)
    assert distance == pytest.approx(1115.0015557, abs=1e-5)
    assert azimuth == pytest.approx(180)


@pytest.mark.xfail(strict=True, reason="backward azimuth is mirrored about north")
def test_vincenty_distance_backward_azimuth():
    azimuth = vincenty_distance(-29.45, 65.5, -29.43, 65.51)[2]
    assert azimuth == pytest.approx(219.7081632, abs=1e-6)


def test_vincenty_forward():
    lon, lat, azimuth_back = vincenty_forward(-29.45, 65.5, 50, 1500)
    assert lon == pytest.approx(-29.4251696012, abs=1e-9)
    assert lat == pytest.approx(65.5086453236, abs=1e-9)
    assert azimuth_back == pytest.approx(230.0225955, abs=1e-6)


def test_vincenty_forward_crosses_dateline():
    lon, _, _ = vincenty_forward(179.99, 65.0, 90, 1000)
    assert -180 < lon < -179.9


@pytest.mark.parametrize("lat", [90.0, -90.0])
def test_vincenty_at_the_poles(lat):
    lon2, lat2, _ = vincenty_forward(0.0, lat, 0 if lat < 0 else 180, 1000)
    assert vincenty_distance(10.0, lat, lon2, lat2)[0] == pytest.approx(1000, abs=1e-3)


@pytest.mark.parametrize(
    "decimal, degrees, minutes, text",
    [
        (65.5, 65, 30.0, "65°30.00'"),
        (-29.25, 29, 15.0, "29°15.00'"),
        (12.0, 12, 0, "12°"),
        (12.99999, 13, 0, "13°"),
        (0, 0, 0.0, "0°"),
    ],
)
def test_dec2deg(decimal, degrees, minutes, text):
    assert dec2deg(decimal) == (degrees, minutes, text)


def test_deg2dec_signs_must_match():
    assert deg2dec(-29, -27.0) == pytest.approx(-29.45)


def test_sound_speed_correction():
    corrected = sound_speed_correction([0, 1507], measured_speed=1507, true_speed=1490)
    np.testing.assert_allclose(corrected, [0, 1490])


def test_horizontal_range():
    slant_range = np.hypot(700, 1000 - 7 - 10)
    assert horizontal_range(slant_range, 1000, 7, 10) == pytest.approx(700)


def test_round_to_n():
    assert round_to_n(1.23456) == 1.23
