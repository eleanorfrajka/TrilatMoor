"""Tests of the range corrections."""

import numpy as np
import pytest

from trilatmoor import horizontal_range, sound_speed_correction


def test_sound_speed_correction():
    corrected = sound_speed_correction([0, 1507], measured_speed=1507, true_speed=1490)
    np.testing.assert_allclose(corrected, [0, 1490])


def test_horizontal_range():
    slant_range = np.hypot(700, 1000 - 7 - 10)
    assert horizontal_range(slant_range, 1000, 7, 10) == pytest.approx(700)
