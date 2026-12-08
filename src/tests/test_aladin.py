from __future__ import annotations

import json
import warnings
from collections.abc import Iterable
from typing import Callable
from unittest.mock import Mock

import astropy.units as u
import numpy as np
import pytest
from astropy.coordinates import Angle, Latitude, Longitude, SkyCoord
from astropy.table import Column, MaskedColumn, Table

from ipyaladin import Aladin
from ipyaladin.elements.error_shape import CircleError, EllipseError
from ipyaladin.overlays.overlay import Overlay
from ipyaladin.utils._coordinate_parser import _parse_coordinate_string

from .test_coordinate_parser import test_is_coordinate_string_values

aladin = Aladin()

# Tell python that the JS part is loaded
# so that adding overlay requests are sent
# through the events/traitlets system.
aladin._is_loaded = True


# monkeypatched sesame call to avoid remote access during tests
@pytest.fixture
def mock_sesame(monkeypatch: Callable) -> None:
    """Sesame calls mocked."""
    monkeypatch.setattr(SkyCoord, "from_name", lambda _: SkyCoord(0, 0, unit="deg"))


class MockResponse:
    """Mock response object for requests.get."""

    def __init__(self) -> None:
        self.status_code = 200

    def json(self) -> dict:
        """Return a mock JSON response."""
        return {
            "data": [
                [
                    None,
                    None,
                    None,
                    None,
                    None,
                    0,
                    0,
                    None,
                    None,
                    None,
                    None,
                    "",
                ]
            ]
        }


test_aladin_string_target, _ = zip(*test_is_coordinate_string_values)


@pytest.mark.parametrize("target", test_aladin_string_target)
def test_aladin_string_target_set(target: str, mock_sesame: Callable) -> None:  # noqa: ARG001
    """Test setting the target of an Aladin object with a string or a SkyCoord object.

    Parameters
    ----------
    target : str
        The target string.
    """
    aladin._survey_body = "sky"
    aladin.target = target
    parsed_target = _parse_coordinate_string(target)
    assert np.isclose(aladin.target.icrs.ra.deg, parsed_target[0])
    assert np.isclose(aladin.target.icrs.dec.deg, parsed_target[1])


@pytest.mark.parametrize("target", test_aladin_string_target)
def test_aladin_sky_coord_target_set(target: str, mock_sesame: Callable) -> None:  # noqa: ARG001
    """Test setting and getting the target of an Aladin object with a SkyCoord object.

    Parameters
    ----------
    target : str
        The target string.
    """
    aladin._survey_body = "sky"
    sc_target = _parse_coordinate_string(target)
    aladin.target = (
        Longitude(sc_target[0], unit=u.deg),
        Latitude(sc_target[1], unit=u.deg),
    )
    assert np.isclose(aladin.target.icrs.ra.deg, sc_target[0])
    assert np.isclose(aladin.target.icrs.dec.deg, sc_target[1])


@pytest.mark.parametrize("coord", [(0.0, 0.0), (180.0, 90.0)])
def test_aladin_sky_coord_target_init(coord: tuple, mock_sesame: Callable) -> None:  # noqa: ARG001
    """Test setting the target of an Aladin object with a SkyCoord object at init.

    Parameters
    ----------
    target : astropy.coordinates.SkyCoord
        The target coordinate.
    """
    sky_coordinate = SkyCoord(*coord, unit=u.deg, frame="icrs")
    test_aladin = Aladin(target=sky_coordinate)
    assert test_aladin.target == sky_coordinate


test_aladin_fov = [
    0,
    360,
    180,
    -180,
    720,
    0 * u.deg,
    45 * u.deg,
]


@pytest.mark.parametrize("angle", test_aladin_fov)
def test_aladin_float_fov_set(angle: float | u.Quantity) -> None:
    """Test setting the angle of an Aladin object with a float.

    Parameters
    ----------
    angle : float
        The angle to set.

    """
    aladin.fov = angle
    if hasattr(angle, "unit"):
        angle = angle.to_value(u.deg)
    assert aladin.fov.deg == angle


@pytest.mark.parametrize("angle", test_aladin_fov)
def test_aladin_angle_fov_set(angle: float | u.Quantity) -> None:
    """Test setting the angle of an Aladin object with an Angle object.

    Parameters
    ----------
    angle : float
        The angle to set.

    """
    angle_fov = Angle(angle, unit="deg")
    aladin.fov = angle_fov
    assert aladin.fov.deg == angle_fov.deg


test_aladin_rotation = [
    0,
    360,
    180,
    -180,
    720,
    0 * u.deg,
    180 * u.deg,
]


@pytest.mark.parametrize("angle", test_aladin_rotation)
def test_aladin_rotation_set(angle: float | u.Quantity) -> None:
    """Test setting the rotation of an Aladin object with a float or Quantity.

    Parameters
    ----------
    angle : float
        The angle to set.

    """
    aladin.rotation = angle
    if hasattr(angle, "unit"):
        angle = angle.to_value(u.deg)
    assert aladin.rotation.deg == angle


@pytest.mark.parametrize("angle", test_aladin_rotation[:-2])
def test_aladin_angle_rotation_set(angle: float | u.Quantity) -> None:
    """Test setting the rotation of an Aladin object with an Angle object.

    Parameters
    ----------
    angle : float
        The angle to set.

    """
    angle_rotation = Angle(angle, unit="deg")
    aladin.rotation = angle_rotation
    assert aladin.rotation.deg == angle_rotation.deg


@pytest.mark.parametrize("angle", test_aladin_rotation)
def test_aladin_init_rotation(angle: float | u.Quantity) -> None:
    """Test initializing an Aladin object with rotation set.

    Parameters
    ----------
    angle : float, astropy.units.Quantity
        The angle to set.

    """
    test_aladin = Aladin(rotation=angle)
    if hasattr(angle, "unit"):
        angle = angle.to_value(u.deg)
    assert test_aladin.rotation.deg == angle


test_stcs_iterables = [
    "CIRCLE ICRS 258.93205686 43.13632863 0.625",
    [
        "POLYGON ICRS 257 38 261.005016 50.011125 278.305761 46.00127 257 38",
        "CIRCLE ICRS 259.29230291 42.63394602 0.625",
    ],
    "POLYGON ICRS 259.254026 43.196761 259 43 259.202 43.118 259.254026 43.196761",
    (
        "POLYGON ICRS 257 38 261.005016 50.011125 278.305761 46.00127 257 38",
        "CIRCLE ICRS 259.29230291 42.63394602 0.625",
    ),
    Column(
        name="s_regions",
        data=[
            "CIRCLE ICRS 259.29230291 42.63394602 0.625",
            "CIRCLE ICRS 259.22668619 42.76082126 0.625",
            "CIRCLE ICRS 258.93205686 43.13632863 0.625",
        ],
    ),
]


@pytest.mark.parametrize("stcs_strings", test_stcs_iterables)
def test_add_graphic_overlay_from_stcs_iterables(
    monkeypatch: Callable,
    stcs_strings: Iterable[str] | str,
) -> None:
    """Test generating region overlay info from iterable STC-S string(s).

    Parameters
    ----------
    stcs_strings : Union[Iterable[str], str]
        The stcs strings to create region overlay info from.

    """
    mock_send = Mock()
    monkeypatch.setattr(Aladin, "send", mock_send)
    aladin.add_graphic_overlay_from_stcs(stcs_strings)
    regions_info = mock_send.call_args[0][0]["regions_infos"]
    assert isinstance(regions_info, list)
    assert regions_info[0]["infos"]["stcs"] in stcs_strings


test_stcs_noniterables = [
    0,
    1000,
    -100,
    np.nan,
]


@pytest.mark.parametrize("stcs_strings", test_stcs_noniterables)
def test_add_graphic_overlay_from_stcs_noniterables(
    stcs_strings: Iterable[str] | str,
) -> None:
    """Test generating region overlay info from iterable STC-S string(s).

    Parameters
    ----------
    stcs_strings : non-Iterables
        The stcs strings to create region overlay info from.

    """
    with pytest.raises(TypeError) as info:
        aladin.add_graphic_overlay_from_stcs(stcs_strings)
    assert info.type is TypeError


def test_add_table(monkeypatch: Callable) -> None:
    """Test generating region overlay info from iterable STC-S string(s).

    Parameters
    ----------
    stcs_strings : Union[Iterable[str], str]
        The stcs strings to create region overlay info from.

    """
    table = Table({"a": [1, 2, 3]})
    table["a"].unit = "deg"
    mock_send = Mock()
    monkeypatch.setattr(Aladin, "send", mock_send)

    # normal table call
    aladin.add_table(table)
    table_sent_message = mock_send.call_args[0][0]
    assert table_sent_message["event_name"] == "add_table"

    # circle error
    aladin.add_table(
        table, shape=CircleError(radius="a", default_shape="cross"), color="pink"
    )
    table_sent_message = mock_send.call_args[0][0]
    assert table_sent_message["options"]["circle_error"] == {
        "radius": "a",
        "conversion_radius": 1,
    }
    assert table_sent_message["options"]["shape"] == "cross"

    # ellipse error
    aladin.add_table(table, shape=EllipseError(maj_axis="a", min_axis="a", angle="a"))
    table_sent_message = mock_send.call_args[0][0]
    ellipse_options = {
        "maj_axis": "a",
        "min_axis": "a",
        "angle": "a",
        "conversion_angle": 1,
        "conversion_min_axis": 1,
        "conversion_maj_axis": 1,
    }
    assert table_sent_message["options"]["ellipse_error"] == ellipse_options


def test_update_selected_mask_listener(monkeypatch: Callable) -> None:
    """Test that Overlay.update() replaces or preserves the selected_mask_listener."""
    monkeypatch.setattr(Aladin, "send", Mock())
    table = Table({"a": [1, 2, 3]})

    def first_listener(mask: list[bool]) -> None:
        pass

    def second_listener(mask: list[bool]) -> None:
        pass

    overlay = aladin.add_table(
        table, name="listener_test", selected_mask_listener=first_listener
    )
    assert overlay["selected_mask_listener"] is first_listener

    # an update without a listener preserves the existing one
    overlay = overlay.update(color="red")
    assert overlay["selected_mask_listener"] is first_listener

    # an update with a listener replaces the existing one
    overlay = overlay.update(selected_mask_listener=second_listener)
    assert overlay["selected_mask_listener"] is second_listener
    assert "selected_mask_listener" not in overlay.options

    # an explicit None removes the listener
    overlay = overlay.update(selected_mask_listener=None)
    assert overlay["selected_mask_listener"] is None

    aladin.remove_overlay(overlay)


def test_selected_mask_listener_dispatch(monkeypatch: Callable) -> None:
    """selected_mask events reach the listener registered for the overlay."""
    monkeypatch.setattr(Aladin, "send", Mock())
    table = Table({"a": [1, 2, 3]})
    # masks received by two listeners, a and b (list.append serves as the listener)
    received_by_a, received_by_b = [], []

    # distinct masks so that each event can be traced to the assertions below
    FIRST_AND_THIRD = [True, False, True]
    MIDDLE_ONLY = [False, True, False]
    ALL_ROWS = [True, True, True]
    NO_ROWS = [False, False, False]
    FIRST_ONLY = [True, False, False]

    def selected_mask_event(name: str, mask: list[bool]) -> None:
        aladin._handle_custom_message(
            None,
            {
                "event_type": "selected_mask",
                "content": {"overlay_name": name, "mask": mask},
            },
            None,
        )

    overlay = aladin.add_table(
        table, name="tiny_table", selected_mask_listener=received_by_a.append
    )
    selected_mask_event("tiny_table", FIRST_AND_THIRD)
    assert received_by_a == [FIRST_AND_THIRD]

    # a second table with the same requested name is renamed, and the listener
    # is registered under the final name
    with pytest.warns(UserWarning, match="tiny_table_1"):
        other = aladin.add_table(
            table, name="tiny_table", selected_mask_listener=received_by_b.append
        )
    assert other.name == "tiny_table_1"
    selected_mask_event("tiny_table_1", MIDDLE_ONLY)
    assert received_by_b == [MIDDLE_ONLY]
    assert received_by_a == [FIRST_AND_THIRD]
    aladin.remove_overlay(other)
    assert "tiny_table_1" not in aladin._selected_mask_listeners

    # update() without a listener keeps dispatching to the existing one
    overlay = overlay.update(color="red")
    selected_mask_event("tiny_table", ALL_ROWS)
    assert received_by_a == [FIRST_AND_THIRD, ALL_ROWS]

    # update() with a new listener redirects dispatch
    overlay = overlay.update(selected_mask_listener=received_by_b.append)
    selected_mask_event("tiny_table", NO_ROWS)
    assert received_by_b == [MIDDLE_ONLY, NO_ROWS]
    assert received_by_a == [FIRST_AND_THIRD, ALL_ROWS]

    # update() with None unregisters the listener, so this event reaches nobody
    overlay = overlay.update(selected_mask_listener=None)
    assert "tiny_table" not in aladin._selected_mask_listeners
    selected_mask_event("tiny_table", FIRST_ONLY)
    assert received_by_b == [MIDDLE_ONLY, NO_ROWS]
    assert received_by_a == [FIRST_AND_THIRD, ALL_ROWS]

    aladin.remove_overlay(overlay)


@pytest.mark.parametrize("method_name", ["select_by_mask", "filter_by_mask"])
def test_by_mask_normalizes_input(monkeypatch: Callable, method_name: str) -> None:
    """Masks from lists, numpy arrays and masked astropy columns are sent as bools.

    Parameters
    ----------
    method_name : str
        The name of the Aladin method under test.

    """
    mock_send = Mock()
    monkeypatch.setattr(Aladin, "send", mock_send)
    method = getattr(aladin, method_name)

    # astropy column with missing values: the comparison is a numpy MaskedArray
    table = Table(
        {"band": MaskedColumn(["O", "U", "O", "V"], mask=[False, True, False, False])}
    )
    overlay = Overlay(
        {"type": "table", "table": table, "options": {"name": "overlay"}}, aladin
    )
    with warnings.catch_warnings(record=True) as w:
        # a mask matching the table length must not warn
        method(overlay, table["band"] == "O")
    assert len(w) == 0
    sent = mock_send.call_args[0][0]
    assert sent["event_name"] == method_name
    assert sent["overlay_name"] == "overlay"
    assert sent["mask"] == [True, False, True, False]
    assert all(type(value) is bool for value in sent["mask"])
    json.dumps(sent)  # ensures content is JSON serializable

    # plain numpy bool array
    method("overlay", np.array([True, False]))
    assert mock_send.call_args[0][0]["mask"] == [True, False]

    # python list of numpy bools (e.g. from a comprehension over a numpy array)
    method("overlay", [np.True_, np.False_])
    sent = mock_send.call_args[0][0]
    assert sent["mask"] == [True, False]
    assert all(type(value) is bool for value in sent["mask"])
    json.dumps(sent)  # ensures content is JSON serializable

    # plain python list is passed through unchanged
    method("overlay", [False, True])
    assert mock_send.call_args[0][0]["mask"] == [False, True]


@pytest.mark.parametrize("method_name", ["select_by_mask", "filter_by_mask"])
def test_by_mask_warns_on_length_mismatch(
    monkeypatch: Callable, method_name: str
) -> None:
    """Test that a mask whose length differs from the overlay table length warns.

    Parameters
    ----------
    method_name : str
        The name of the Aladin method under test.

    """
    mock_send = Mock()
    monkeypatch.setattr(Aladin, "send", mock_send)
    method = getattr(aladin, method_name)
    table = Table({"a": [1, 2, 3]})
    overlay = Overlay(
        {"type": "table", "table": table, "options": {"name": "known"}}, aladin
    )
    # register the overlay so that it can be resolved by name
    monkeypatch.setitem(aladin._overlay_manager._overlays_dict, "known", overlay)

    with pytest.warns(UserWarning, match="mask has 2 values .* 3 rows"):
        method(overlay, [True, False])
    # the message is still sent
    assert mock_send.call_args[0][0]["mask"] == [True, False]

    # a known overlay name resolves to the same check
    with pytest.warns(UserWarning, match="overlay 'known' has 3 rows"):
        method("known", [True, False])

    # a single value has no length and warns even without a resolvable table
    with pytest.warns(UserWarning, match="single value"):
        method("unknown", True)

    with warnings.catch_warnings(record=True) as w:
        # an unknown overlay name cannot be checked
        method("unknown", [True, False])
        # an overlay without a table cannot be checked
        no_table = Overlay({"type": "table", "options": {"name": "overlay"}}, aladin)
        method(no_table, [True, False])
    assert len(w) == 0


test_overlay_names = [
    "overlay",
    ["overlay", "overlay_1", "2MASS"],
    "cat",
    ["overlay_1", "2MASS"],
]


@pytest.mark.parametrize("overlay_names", test_overlay_names)
def test_remove_overlay(
    monkeypatch: Callable,
    overlay_names: Iterable[str] | str,
) -> None:
    """Test proper messages sent for removing overlays using their name string(s).

    Parameters
    ----------
    overlay_names : Union[Iterable[str], str]
        The name strings of overlays.
    """
    adding_overlay_list = (
        [overlay_names] if isinstance(overlay_names, str) else overlay_names
    )

    for overlay_name in adding_overlay_list:
        aladin.add_graphic_overlay_from_stcs(
            "CIRCLE ICRS 259.29230291 42.63394602 0.625", name=overlay_name
        )

    mock_send = Mock()
    monkeypatch.setattr(Aladin, "send", mock_send)
    aladin.remove_overlay(overlay_names)

    event_name = mock_send.call_args[0][0]["event_name"]
    assert isinstance(event_name, str)
    assert event_name == "remove_overlay"

    name_info = mock_send.call_args[0][0]["overlay_names"]
    assert isinstance(name_info, list)
    assert name_info[0] in overlay_names

    if isinstance(overlay_names, list):
        assert name_info == overlay_names
