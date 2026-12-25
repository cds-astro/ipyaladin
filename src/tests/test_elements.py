import math

import astropy.units as u
import numpy as np
import pytest
from astropy.coordinates import SkyCoord

from ipyaladin.elements.error_shape import _error_radius_conversion_factor
from ipyaladin.elements.marker import Marker


def test_error_radius_conversion_factor() -> None:
    # degrees and 1 sigma should give 1
    assert np.isclose(_error_radius_conversion_factor(u.deg, 1 - math.exp(-1 / 2)), 1)


test_marker_skycoords = [
    SkyCoord(ra=10 * u.deg, dec=20 * u.deg, frame="icrs"),
    SkyCoord(l=120.5 * u.deg, b=-45.7 * u.deg, frame="galactic"),
    SkyCoord(ra=10 * u.deg, dec=20 * u.deg, frame="fk4", equinox="B1950"),
]


@pytest.mark.parametrize("position", test_marker_skycoords)
def test_marker_from_skycoord_is_icrs(position: SkyCoord) -> None:
    """Test that a marker position is in ICRS degrees whatever the input frame.

    Parameters
    ----------
    position : SkyCoord
        The position of the marker.

    """
    marker = Marker(position, title="title", description="description")
    assert np.isclose(marker.lon, position.icrs.ra.deg)
    assert np.isclose(marker.lat, position.icrs.dec.deg)
