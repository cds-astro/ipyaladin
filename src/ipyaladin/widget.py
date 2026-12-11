"""
Aladin Lite widget for Jupyter Notebook.

This module provides a Python wrapper around the Aladin Lite JavaScript library.
It allows to display astronomical images and catalogs in an interactive way.
"""

from __future__ import annotations

import functools
import io
import pathlib
from collections.abc import Callable, Iterable
from json import JSONDecodeError
from pathlib import Path
from typing import ClassVar, Final, Union

try:  # drop this clause when we drop python 3.9
    from typing_extensions import TypeAlias
except ImportError:
    from typing import TypeAlias
import warnings

import anywidget
import numpy as np
import traitlets
from astropy import units as u
from astropy.coordinates import Angle, Latitude, Longitude, SkyCoord
from astropy.coordinates.name_resolve import NameResolveError
from astropy.io import fits as astropy_fits
from astropy.io.fits import HDUList
from astropy.table.table import QTable, Table
from astropy.units import Quantity
from astropy.wcs import WCS
from numpy.typing import ArrayLike

from .elements.error_shape import (
    CircleError,
    EllipseError,
    _error_radius_conversion_factor,
)
from .elements.marker import Marker
from .overlays.overlay import Overlay
from .overlays.overlay_manager import OverlayManager
from .utils._coordinate_parser import _parse_coordinate_string
from .utils.call_store import CallStore
from .utils.exceptions import WidgetNotReadyError, WidgetReducedError

try:
    from regions import (
        CircleSkyRegion,
        EllipseSkyRegion,
        LineSkyRegion,
        PolygonSkyRegion,
        RectangleSkyRegion,
        Region,
        Regions,
    )
except ImportError:
    CircleSkyRegion = None
    EllipseSkyRegion = None
    LineSkyRegion = None
    PolygonSkyRegion = None
    RectangleSkyRegion = None
    Region = None
    Regions = None
from traitlets import (
    Any,
    Bool,
    Float,
    Int,
    Unicode,
)

SupportedRegion: TypeAlias = Union[
    list[
        Union[
            CircleSkyRegion,
            EllipseSkyRegion,
            LineSkyRegion,
            PolygonSkyRegion,
            RectangleSkyRegion,
        ]
    ],
    CircleSkyRegion,
    EllipseSkyRegion,
    LineSkyRegion,
    PolygonSkyRegion,
    RectangleSkyRegion,
    Regions,
]

# supported projections: https://cds-astro.github.io/aladin-lite/Aladin.html#setProjection
SupportedProjections: list[str] = ["TAN", "STG", "SIN", "ZEA", "MER", "AIT", "MOL"]


def widget_should_be_loaded(function: Callable) -> Callable:
    """Check if the widget is ready to execute a function.

    Store the call for a later execution.

    Parameters
    ----------
    function : Callable
        The function to decorate.

    Returns
    -------
    Callable
        The decorated function.

    """

    @functools.wraps(function)
    def wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
        """Check if the widget is ready to execute a function.

        If not, do not exit the call and store it so that it is
        called later when the widget is ready.

        Parameters
        ----------
        self : any
            The widget object.
        *args : any
            The arguments of the function.
        **kwargs : any
            The keyword arguments of the function.

        Returns
        -------
        any
            The result of the function if the widget is ready.

        """
        if not getattr(self, "_is_loaded", False):
            self._call_store.add(function, self, *args, **kwargs)
            return None

        return function(self, *args, **kwargs)

    return wrapper


class Aladin(anywidget.AnyWidget):
    """Aladin Lite widget.

    This widget is a Python wrapper around the Aladin Lite JavaScript library.
    It allows to display astronomical images and catalogs in an interactive way.
    """

    _esm: Final = pathlib.Path(__file__).parent / "static" / "widget.js"
    _css: Final = pathlib.Path(__file__).parent / "static" / "widget.css"

    _call_store = CallStore()

    # Options for the view initialization
    _init_options = traitlets.Dict().tag(sync=True)
    _height = Int(400).tag(sync=True, init_option=True)
    _rotation = Float(0).tag(sync=True, init_option=True)
    _target = Unicode(
        "0 0",
        help="A private trait that stores the current target of the widget in a string."
        " Its public version is the 'target' property that returns an "
        "`astropy.coordinates.SkyCoord` object",
    ).tag(sync=True, init_option=True)
    _fov = Float(
        60.0,
        help="A private trait that stores the current field of view of the widget."
        " Its public version is the 'fov' property that returns an "
        "`astropy.units.Angle` object",
    ).tag(sync=True, init_option=True)
    _full_screen = Bool(
        False,
        help="A private trait that stores the current boolean indicating the full "
        "screen state of the widget. Its public version is the 'full_screen' property "
        "that returns a Boolean.",
    ).tag(sync=True, init_option=True)
    survey = Unicode(
        "https://alaskybis.unistra.fr/DSS/DSSColor",
        help="The lowest HiPS in the stack of HiPS.",
    ).tag(
        sync=True,
        init_option=True,
    )
    coo_frame = Unicode(
        "ICRS",
        help="The frame coordinate. Can be either 'ICRS', 'ICRSd', or 'galactic'.",
    ).tag(sync=True, init_option=True)
    _projection = Unicode(
        "SIN",
        help="The projection for the view. The keywords follow the FITS standard.",
    ).tag(sync=True, init_option=True)
    # Values
    _ready = Bool(
        False,
        help="A private trait that stores the readiness of the widget.",
    ).tag(sync=True)
    _wcs = traitlets.Dict().tag(sync=True)
    _fov_xy = traitlets.Dict().tag(sync=True)

    # content of the last click
    clicked_object = traitlets.Dict().tag(sync=True)
    _selected_objects = traitlets.List(
        trait=traitlets.List(trait=traitlets.Any()),
        help="A list of catalogs selected by the user.",
    ).tag(sync=True)
    # listener callback is on the python side and contains functions to link to events
    listener_callback: ClassVar[dict[str, callable]] = {}

    # overlay survey
    _survey_body = Unicode(
        "sky",
        help="The body name of the base layer survey, 'sky' for the sky survey",
    ).tag(sync=True, init_option=True)
    overlay_survey = Unicode("").tag(sync=True, init_option=True)
    overlay_survey_opacity = Float(0.0).tag(sync=True, init_option=True)
    _base_layer_last_view = Unicode(
        survey.default_value,
        help="A private trait for the base layer of the last view. It is useful "
        "to convert the view to an astropy.HDUList",
    ).tag(sync=True)

    _is_loaded = Bool(
        False,
        help="A private trait that stores whether the widget is loaded.",
    ).tag(
        sync=True,
    )

    # Temporary traitlet for widget size problem
    _is_reduced = Bool(
        False,
        help="A private trait that stores if the widget "
        "is reduced in size when hidden.",
    ).tag(sync=True)

    def __init__(self, **init_options: object) -> None:
        # get traits with init_option True, map the names/traits
        trait_names = self.traits(init_option=True).keys()
        properties = ["target", "rotation", "height", "fov", "full_screen"]
        init_trait_map = {x: x for x in trait_names}
        init_trait_map.update({x: "_" + x for x in properties})

        widget_kwargs = {}
        ipywidget_kwargs = {}
        aladin_kwargs = {}

        # handle special cases, sort and update widget/aladin kwargs,
        # separate init options of ipywidgets.DOMWidget that would choke ipyaladin
        # https://github.com/jupyter-widgets/ipywidgets/blob/main/python/ipywidgets/ipywidgets/widgets/domwidget.py
        coord_len = 2
        for key, val in list(init_options.items()):
            widget_val = val

            if key == "target":
                if isinstance(val, (tuple, list)) and len(val) == coord_len:
                    widget_val = f"{val[0]} {val[1]}"
                elif isinstance(val, SkyCoord):
                    widget_val = f"{val.ra.deg} {val.dec.deg}"

            if key in ["rotation", "fov"] and hasattr(val, "unit"):
                widget_val = val.to_value("deg")

            if key in init_trait_map:
                widget_kwargs[init_trait_map[key]] = widget_val
            elif key in ["layout", "tabbable", "tooltip"]:
                ipywidget_kwargs[key] = widget_val
            else:
                aladin_kwargs[key] = widget_val

        # apply different default options from Aladin-Lite
        ipyaladin_default = {
            "show_simbad_pointer_control": True,
            "show_coo_grid_control": True,
            "show_settings_control": True,
            "show_context_menu": True,
        }

        # set the traitlet
        self._init_options = {**ipyaladin_default, **widget_kwargs, **aladin_kwargs}

        # Initialize only with kwargs that are traits and for ipywidget
        super().__init__(**widget_kwargs, **ipywidget_kwargs)

        # and set the properties
        for prop in properties:
            setattr(self, prop, getattr(self, f"_{prop}"))

        # initialize overlay
        self._overlay_manager = OverlayManager(self)

        self.on_msg(self._handle_custom_message)

        def on_load_change(change: traitlets.Dict) -> None:
            if change["new"]:
                self._call_store.run_all()

        # There can be a race condition if the JS is already load
        # leading to _is_loaded = True before observing it.
        # If this is the case there should not be any problem because no python commands
        # are expected to be called on an object before the object itself
        # is instantiated.
        self.observe(on_load_change, names="_is_loaded")

        self._selected_mask_listeners = {}

    def _handle_custom_message(self, _: any, message: dict, buffers: any) -> None:
        event_type = message["event_type"]
        if (
            event_type == "object_clicked"
            and "object_clicked" in self.listener_callback
        ):
            self.listener_callback["object_clicked"](message["content"])
        elif (
            event_type == "object_hovered"
            and "object_hovered" in self.listener_callback
        ):
            self.listener_callback["object_hovered"](message["content"])
        elif event_type == "click" and "click" in self.listener_callback:
            self.listener_callback["click"](message["content"])
        elif event_type == "select" and "select" in self.listener_callback:
            self.listener_callback["select"](message["content"])
        elif event_type == "save_view_as_image":
            self._save_file(message["path"], buffers[0])
        elif event_type == "stack_changed":
            content = message["content"]
            if content["change"] == "removed":
                self.handle_overlay_removed(content["name"])
            elif content["change"] == "added":
                self.handle_overlay_added(content["name"], content["type"])
        elif event_type == "selected_mask":
            name = message["content"]["overlay_name"]
            if name in self._overlay_manager:
                callback = self._selected_mask_listeners.get(name)
                if callback is not None:
                    callback(message["content"]["mask"])

    def handle_overlay_removed(self, overlay_name: str) -> None:
        """Remove overlay from _overlay_manager dict."""
        if overlay_name in self._overlay_manager:
            self._overlay_manager.pop(overlay_name)

    def handle_overlay_added(self, overlay_name: str, aladin_type: str) -> None:
        """Add overlay into _overlay_manager dict."""
        if overlay_name not in self._overlay_manager:
            # defining type as javascript to indicate layer was added via GUI
            overlay_info = {
                "type": "javascript",
                "options": {"name": overlay_name, "aladin_type": aladin_type},
            }
            self._overlay_manager.add_overlay(overlay_info)

    def _send_or_queue(self, message: dict, buffers: list[Any] | None = None) -> None:
        if not self._is_loaded:
            self._call_store.add(
                self.send,
                message,
                buffers=buffers,
            )
            return

        self.send(message, buffers=buffers)

    @property
    def selected_objects(self) -> list[Table]:
        """The list of catalogs selected by the user.

        Returns
        -------
        list[Table]
            A list of astropy.table.Table objects representing the selected catalogs.

        """
        catalogs = []
        for selected_object in self._selected_objects:
            objects_data = [obj["data"] for obj in selected_object if "data" in obj]
            if objects_data:
                catalogs.append(Table(objects_data))
        return catalogs

    @property
    def overlays(self) -> list:
        """The list of overlays on the widget.

        Returns
        -------
        list
            A list of strings representing the widget overlays.
        """
        return list(self._overlay_manager.keys())

    @property
    def height(self) -> int:
        """The height of the widget.

        Returns
        -------
        int
            The height of the widget in pixels.
            Setting the height to -1 will expand the widget at 100% height of its
            container. This is generally a bad idea in a notebook but can be usefull
            for dashbord applications.
            The default height is 400 pixels.
        """
        return self._height

    @height.setter
    def height(self, height: int) -> None:
        if np.isclose(self._height, height):
            return
        self._wcs = {}
        self._fov_xy = {}
        self._height = height

    @property
    def rotation(self) -> float:
        """The center rotation of the widget.

        This is the view center to north pole angle in degrees.
        This is equivalent to getting the 3rd Euler angle.
        Positive angles rotates the view in the counter clockwise
        order (or towards the east).

        It can be set with either a float number in degrees
        or an astropy.coordinates.Angle object.

        Returns
        -------
        astropy.coordinates.Angle
            An astropy.coordinates.Angle object representing the center
            rotation of the widget in degrees. The default rotation is
            0 degrees.
        """
        return Angle(self._rotation, unit="deg")

    @rotation.setter
    def rotation(self, rotation: float | Angle | Quantity) -> None:
        if isinstance(rotation, u.Quantity):
            rotation = rotation.to_value(u.deg)
        if np.isclose(self._rotation, rotation):
            return
        self._rotation = rotation

    @property
    def projection(self) -> str:
        """The projection of the widget.

        Returns
        -------
        str
            The projection type used by the current view of ipyaladin. Supported
            projections are "TAN", "STG", "SIN", "ZEA", "MER", "AIT", and "MOL".
            https://cds-astro.github.io/aladin-lite/Aladin.html#setProjection.
        """
        return self._projection

    @projection.setter
    def projection(self, projection: str) -> None:
        if projection not in SupportedProjections:
            raise ValueError(
                f"Unsupported projection: {projection}. Projection must match "
                f"one of the following {SupportedProjections}"
            )
        self._projection = projection

    @property
    def wcs(self) -> WCS:
        """The world coordinate system corresponding to the current view of ipyaladin.

        Returns
        -------
        `~astropy.wcs.WCS`
            An astropy WCS object representing the world coordinate system.

        """
        if self._is_reduced:
            # this is the bug that https://github.com/jupyterlab/jupyterlab/issues/16630
            # will solve.
            raise WidgetReducedError(
                "Jupyter reduces the size of the widget when it is out of the view. "
                "This leads to wrong WCS. Either scroll up to the widget, and query "
                "the WCS from there, or use the right click menu 'Create New View for "
                "Cell Output' to keep the widget in the screen."
            )
        if self._wcs == {}:
            raise WidgetNotReadyError(
                "The WCS is not available. There are two reasons for that: either the "
                "widget was not ready, in this case, try running the cell again. Or "
                "the state of the widget was changed in the same cell than the "
                "calculation of the WCS. In this second case, please move the "
                "manipulations of the widget in an other cell (this can be changes of "
                "target, projection, or fov)."
            )
        return WCS(self._wcs)

    @property
    def fov_xy(self) -> tuple[Angle, Angle]:
        """The field of view of the Aladin Lite along the two axes.

        Returns
        -------
        tuple[Angle, Angle]
            A tuple of astropy.units.Angle objects representing the field of view.

        """
        if self._fov_xy == {}:
            raise WidgetNotReadyError(
                "The field of view along the two axes is not available. This often "
                "happens when the FoV is modified and read in the same cell. "
                "Please read it from a new cell."
            )
        return (
            Angle(self._fov_xy["x"], unit="deg"),
            Angle(self._fov_xy["y"], unit="deg"),
        )

    @property
    def fov(self) -> Angle:
        """The field of view of the Aladin Lite widget along the horizontal axis.

        It can be set with either a float number in degrees
        or an astropy.coordinates.Angle object.

        Returns
        -------
        astropy.coordinates.Angle
            An astropy.coordinates.Angle object representing the field of view.

        See Also
        --------
        fov_xy

        """
        return Angle(self._fov, unit="deg")

    @fov.setter
    def fov(self, fov: float | Angle | Quantity) -> None:
        if isinstance(fov, Quantity):
            fov = fov.to_value(u.deg)
        if np.isclose(fov, self._fov):
            return

        self._fov = fov

    @property
    def target(self) -> SkyCoord | tuple[float, float]:
        """The target of the Aladin Lite widget.

        The target can be provided as coordinates (either
        `~astropy.coordinates.SkyCoord` or (`~astropy.coordinates.Longitude`,
        `~astropy.coordinates.Latitude`)) or as a name (as a string).

        The conversion from a name to coordinates does call different online services
        depending on the base layer of the widget:
        - for the sky: it uses CDS's
        `Sesame <https://vizier.cds.unistra.fr/viz-bin/Sesame>`_  name resolver. This
        looks first in SIMBAD, then in VizieR, and then in NED for the object's
        coordinates.
        - for Earth: it uses `Nominatim
        <https://nominatim.openstreetmap.org/ui/search.html>`_, OpenStreetMap's
        search bar
        - for other solar system bodies: it calls the `Gazetteer of Planetary
        Nomenclature <https://planetarynames.wr.usgs.gov/Nomenclature>`_

        Returns
        -------
        `~astropy.coordinates.SkyCoord` or Tuple[Longitude, Latitude]
            If ipyaladin has a sky survey, returns a `~astropy.coordinates.SkyCoord`
            object. Otherwise, if ipyaladin is currently on a planetary body, returns
            a tuple with the Longitude and the Latitude of the current position of the
            widget.

        """
        lon, lat = self._target.split(" ")
        lon, lat = float(lon), float(lat)
        if self._survey_body == "sky":
            return SkyCoord(
                ra=lon,
                dec=lat,
                frame="icrs",
                unit="deg",
            )
        return Longitude(lon, unit="deg"), Latitude(lat, unit="deg")

    @target.setter
    def target(self, target: str | SkyCoord | tuple[float, float]) -> None:
        if isinstance(target, tuple):
            lon, lat = target[0].deg, target[1].deg
        elif isinstance(target, str):  # If the target is a string, parse it
            try:
                lon, lat = _parse_coordinate_string(target, self._survey_body)
            except NameResolveError as e:
                # If the widget is not ready, we don't know if the base survey is
                # celestial or planetary so the error can be caused by two factors
                if not self._ready:
                    raise WidgetNotReadyError(
                        f"Either '{target}' is not a valid celestial object name, "
                        f"or the survey body type is not yet defined so you "
                        f"need to wait for the widget to be fully loaded."
                    ) from e
                # If the widget is ready, the error is caused by the target name
                # that is not a valid celestial object name
                raise
        elif not isinstance(target, SkyCoord) and not isinstance(target, tuple):
            raise ValueError(  # noqa: TRY004
                "target must be a string, an astropy.coordinates.SkyCoord "
                "object or a tuple of two angle-like astropy quantities."
            )
        self._wcs = {}
        if isinstance(target, SkyCoord):
            lon, lat = target.icrs.ra.deg, target.icrs.dec.deg

        self._target = f"{lon} {lat}"

    @property
    def full_screen(self) -> Bool:
        """The boolean full screen display state of the widget.

        Returns
        -------
        Bool
            A boolean indicating if the widget is displayed fullscreen or not.
        """
        return self._full_screen

    def toggle_full_screen(self) -> None:
        """Toggle the Aladin Lite full screen display."""
        self._send_or_queue({"event_name": "toggle_full_screen"})

    @full_screen.setter
    def full_screen(self, full_screen: Bool) -> None:
        self._full_screen = full_screen

    def add_markers(
        self, markers: Marker | list[Marker], **catalog_options: any
    ) -> None:
        """Add markers to the Aladin Lite widget.

        Markers have a popup window that appear when they're clicked on.

        Parameters
        ----------
        markers : Marker or list[Marker]
            The marker(s) to add to the widget. It can be given as a single `Marker`
            object or as a list of `Marker` objects.
        catalog_options : any
            The options for the catalog. See the `Aladin Lite catalog options
            <https://cds-astro.github.io/aladin-lite/global.html#CatalogOptions>`_

        See Also
        --------
        add_table: also adds points, but without popup window.
        """
        if not isinstance(markers, list):
            markers = [markers]

        catalog_options = self._overlay_manager.common_overlay_handling(
            catalog_options, "catalog"
        )

        overlay_info = self._overlay_manager.add_overlay(
            {
                "type": "marker",
                "markers": [marker.__dict__ for marker in markers],
                "update_info": markers,
                "options": catalog_options,
            }
        )

        self._send_or_queue(
            {
                "event_name": "add_marker",
                "markers": [marker.__dict__ for marker in markers],
                "options": catalog_options,
            }
        )
        return overlay_info

    def _save_file(self, path: str, buffer: bytes) -> None:
        """Save a file from a buffer.

        Parameters
        ----------
        path : str
            The path where the file will be saved.
        buffer : bytes
            The buffer containing the file.

        """
        with Path(path).open("wb") as file:
            file.write(buffer)

    @widget_should_be_loaded
    def save_view_as_image(
        self, path: str | Path, image_format: str = "png", with_logo: bool = True
    ) -> None:
        """Save the current view of the widget as an image file.

        This should be used as quick previews, or illustrations. For scientific-quality
        pixels, use 'get_view_as_fits'.

        Parameters
        ----------
        path : Union[str, Path]
            The path where the image will be saved.
        image_format : str
            The format of the image. Can be 'png', 'jpeg' or 'webp'.
        with_logo : bool
            Whether to include the Aladin Lite logo in the image.

        See Also
        --------
        get_view_as_fits: conserves the photometry

        """
        if image_format not in {"png", "jpeg", "webp"}:
            raise ValueError("image_format must be 'png', 'jpeg' or 'webp")
        self.send(
            {
                "event_name": "save_view_as_image",
                "path": str(path),
                "format": image_format,
                "with_logo": with_logo,
            }
        )

    @widget_should_be_loaded
    def get_view_as_fits(self) -> HDUList:
        """Get the base layer of the widget as an astropy HDUList object.

        The output FITS image will have the same shape as the
        current view of the widget. This uses `astroquery.hips2fits` internally.
        This method currently only exports the bottom/base layer.

        Returns
        -------
        `~astropy.io.fits.HDUList`
            The FITS object containing the image.

        See Also
        --------
        save_view_as_image

        """
        try:
            from astroquery.hips2fits import hips2fits  # noqa: PLC0415
        except ImportError as imp:
            raise ValueError(
                "To use 'get_view_as_fits', you need astroquery. "
                "Install it with 'pip install astroquery -U --pre'."
            ) from imp
        try:
            fits = hips2fits.query_with_wcs(
                hips=self._base_layer_last_view,
                wcs=self.wcs,
            )
        # there is a JSONDecodeError when NAXIS=[1,1]. This happens when the widget is
        # reduced. See more explanation in the wcs property.
        except JSONDecodeError as e:
            raise ValueError(
                "The FITS image could not be retrieved from the view. "
                "This happens when the widget is scrolled out of the "
                "screen."
            ) from e
        return fits

    def get_JPEG_thumbnail(self) -> None:
        """Create a new tab with the current Aladin view.

        This method will only work if you are running a notebook in a browser (for
        example, it won't do anything in VSCode).

        See Also
        --------
        save_view_as_image: will save the image on disk instead

        """
        self.send({"event_name": "get_JPG_thumbnail"})

    def add_catalog_from_URL(
        self, votable_URL: str, votable_options: dict | None = None
    ) -> None:
        """Load a VOTable table from an url and load its data into the widget.

        Parameters
        ----------
        votable_URL : str
        votable_options : dict

        """
        if votable_options is None:
            votable_options = {}

        votable_options = self._overlay_manager.common_overlay_handling(
            votable_options, "catalog"
        )

        overlay_info = self._overlay_manager.add_overlay(
            {
                "type": "catalog",
                "votable_URL": votable_URL,
                "options": votable_options,
            }
        )

        self._send_or_queue(
            {
                "event_name": "add_catalog_from_URL",
                "votable_URL": votable_URL,
                "options": votable_options,
            }
        )

        return overlay_info

    @widget_should_be_loaded
    def add_fits(self, fits: str | Path | HDUList, **image_options: any) -> None:
        """Load a FITS image into the widget.

        Parameters
        ----------
        fits : Union[str, Path, HDUList]
            The FITS image to load in the widget. It can be given as a path (either a
            string or a `pathlib.Path` object), or as an `astropy.io.fits.HDUList`.
        image_options : any
            The options for the image. See the `Aladin Lite image options
            <https://cds-astro.github.io/aladin-lite/global.html#ImageOptions>`_

        """
        is_path = isinstance(fits, (Path, str))
        if is_path:
            with astropy_fits.open(fits) as fits_file:
                fits_bytes = io.BytesIO()
                fits_file.writeto(fits_bytes)
        else:
            fits_bytes = io.BytesIO()
            fits.writeto(fits_bytes)

        self._wcs = {}
        self.send(
            {"event_name": "add_fits", "options": image_options},
            buffers=[fits_bytes.getvalue()],
        )

    # MOCs

    def add_moc(self, moc: any, **moc_options: any) -> None:
        """Add a MOC to the Aladin-Lite widget.

        Parameters
        ----------
        moc : `~mocpy.MOC` or str or dict
            The MOC can be provided as a `mocpy.MOC` object, as a string containing an
            URL where the MOC can be retrieved, or as a dictionary where the keys are
            the HEALPix orders and the values are the pixel indices
            (ex: {"1":[1,2,4], "2":[12,13,14,21,23,25]}).
        moc_options :
            Keyword arguments. The possible values are documented in `Aladin Lite's MOC
            options <https://cds-astro.github.io/aladin-lite/global.html#MOCOptions>`_

        """
        moc_options = self._overlay_manager.common_overlay_handling(moc_options, "moc")

        if isinstance(moc, dict):
            overlay_info = self._overlay_manager.add_overlay(
                {
                    "type": "moc",
                    "moc": moc,
                    "options": moc_options,
                }
            )

            self._send_or_queue(
                {
                    "event_name": "add_MOC_from_dict",
                    "moc_dict": moc,
                    "options": moc_options,
                }
            )
        elif isinstance(moc, str) and "://" in moc:
            overlay_info = self._overlay_manager.add_overlay(
                {
                    "type": "moc",
                    "moc": moc,
                    "options": moc_options,
                }
            )

            self._send_or_queue(
                {
                    "event_name": "add_MOC_from_URL",
                    "moc_URL": moc,
                    "options": moc_options,
                }
            )
        else:
            try:
                from mocpy import MOC  # noqa: PLC0415

                if isinstance(moc, MOC):
                    moc_dict = moc.serialize("json")

                    overlay_info = self._overlay_manager.add_overlay(
                        {
                            "type": "moc",
                            "moc": moc_dict,
                            "options": moc_options,
                        }
                    )

                    self._send_or_queue(
                        {
                            "event_name": "add_MOC_from_dict",
                            "moc_dict": moc_dict,
                            "options": moc_options,
                        }
                    )
            except ImportError as imp:
                raise ValueError(
                    "A MOC can be given as an URL, a dictionary, or a mocpy.MOC "
                    "object. To read mocpy.MOC objects, you need to install the mocpy "
                    "library with 'pip install mocpy'."
                ) from imp

        return overlay_info

    def add_moc_from_URL(self, moc_URL: str, moc_options: dict | None = None) -> None:
        """Load a MOC from a URL and display it in Aladin Lite widget.

        Parameters
        ----------
        moc_URL: str
            An URL to retrieve the MOC from
        moc_options :
            Keyword arguments. The possible values are documented in `Aladin Lite's MOC
            options <https://cds-astro.github.io/aladin-lite/global.html#MOCOptions>`_

        """
        warnings.warn(
            "add_moc_from_URL is replaced by add_moc that detects automatically"
            "that the MOC was given as an URL. "
            "This will be removed in version 1.0.0.",
            DeprecationWarning,
            stacklevel=2,
        )
        if moc_options is None:
            moc_options = {}
        self.add_moc(moc_URL, **moc_options)

    def add_moc_from_dict(
        self, moc_dict: dict, moc_options: dict | None = None
    ) -> None:
        """Load a MOC from a dict object and display it in Aladin Lite widget.

        Parameters
        ----------
        moc_dict: dict
            It contains the MOC cells. Key are the HEALPix orders, values are the pixel
            indexes, eg: {"1":[1,2,4], "2":[12,13,14,21,23,25]}
        moc_options :
            Keyword arguments. The possible values are documented in `Aladin Lite's MOC
            options <https://cds-astro.github.io/aladin-lite/global.html#MOCOptions>`_

        """
        warnings.warn(
            "add_moc_from_dict is replaced by add_moc that detects automatically"
            "that the MOC was given as a dictionary. "
            "This will be removed in version 1.0.0.",
            DeprecationWarning,
            stacklevel=2,
        )
        if moc_options is None:
            moc_options = {}
        self.add_moc(moc_dict, **moc_options)

    def add_table(
        self,
        table: QTable | Table,
        *,
        shape: str | CircleError | EllipseError = "cross",
        selected_mask_listener: Callable | None = None,
        **table_options: any,
    ) -> None:
        """Load a table into the widget.

        The extra parameters allow to draw either circles which radii correspond to the
        error estimation, or ellipses which major axis, minor axis, and angles
        correspond to the coordinates error.

        Parameters
        ----------
        table : `~astropy.table.table.QTable` or `~astropy.table.table.Table`
            table that must contain coordinates information
        shape : str | `~ipyaladin.CircleError` | `~ipyaladin.EllipseError`
            The shape to draw for each source. It accepts the strings "square",
            "circle", "plus", "cross", "rhomb", and "triangle" as well as the two
            specific classes `ipyaladin.CircleError` and `ipyaladin.EllipseError`
            that adapt the size of the drawn shapes (circles or ellipses) to error
            columns.
            See example notebook `04_Importing_Tables`.
        selected_mask_listener: Callable
            Python function that will be called if the selected_mask changes for
            the catalog.  It should expect a list of booleans that represent the
            current selections for the layer.
        **table_options
            Keyword arguments. They mostly give control on the visual aspects of the
            table. If the coordinates cannot be detected automatically, then you can
            give the appropriate column names in the 'ra_field' and 'dec_field'
            arguments.
            The possible values are documented in `Aladin Lite's table options
            <https://cds-astro.github.io/aladin-lite/global.html#CatalogOptions>`_

        See Also
        --------
        add_markers: adds markers with a popup window when clicked
        """
        if isinstance(shape, CircleError):
            table_options["circle_error"] = {
                "radius": shape.radius,
                "conversion_radius": _error_radius_conversion_factor(
                    table[shape.radius].unit, shape.probability_threshold
                ),
            }
            table_options["shape"] = shape.default_shape
        elif isinstance(shape, EllipseError):
            table_options["ellipse_error"] = {
                "maj_axis": shape.maj_axis,
                "min_axis": shape.min_axis,
                "angle": shape.angle,
                "conversion_angle": _error_radius_conversion_factor(
                    table[shape.angle].unit
                ),
                "conversion_maj_axis": _error_radius_conversion_factor(
                    table[shape.maj_axis].unit, shape.probability_threshold
                ),
                "conversion_min_axis": _error_radius_conversion_factor(
                    table[shape.min_axis].unit, shape.probability_threshold
                ),
            }
            table_options["shape"] = shape.default_shape
        else:
            table_options["shape"] = shape
        table_bytes = io.BytesIO()
        table.write(table_bytes, format="votable")

        table_options = self._overlay_manager.common_overlay_handling(
            table_options, "catalog"
        )
        # Register selected_mask_listener under the final overlay name,
        # which common_overlay_handling may have made unique.
        # None unregisters any listener left over from a previous add of
        # the same name (e.g. when Overlay.update() re-adds it).
        overlay_name = table_options["name"]
        if selected_mask_listener is not None:
            self._selected_mask_listeners[overlay_name] = selected_mask_listener
        else:
            self._selected_mask_listeners.pop(overlay_name, None)
        listens_to_selection_mask = selected_mask_listener is not None
        overlay_info = self._overlay_manager.add_overlay(
            {
                "type": "table",
                "table": table,
                "options": table_options,
                "selected_mask_listener": selected_mask_listener,
            }
        )

        self._send_or_queue(
            {
                "event_name": "add_table",
                "listens_to_selection_mask": listens_to_selection_mask,
                "options": table_options,
            },
            buffers=[table_bytes.getvalue()],
        )

        return overlay_info

    def add_graphic_overlay_from_region(
        self,
        region: SupportedRegion,
        **graphic_options: any,
    ) -> None:
        """Add an overlay graphic layer to the Aladin Lite widget.

        Parameters
        ----------
        region: `~regions.CircleSkyRegion`, `~regions.EllipseSkyRegion`,
                `~regions.LineSkyRegion`,`~regions.PolygonSkyRegion`,
                `~regions.RectangleSkyRegion`, `~regions.Regions`, or a list of these.
            The region(s) to add in Aladin Lite. It can be given as a supported region
            or a list of regions from the
            `regions package <https://astropy-regions.readthedocs.io>`_.
        graphic_options: keyword arguments
            The options for the graphic overlay. If you use `~regions.RegionVisual` they
            will take precedence over these, see the note for the supported visuals
            parameters.
            See `Aladin Lite's graphic overlay options
            <https://cds-astro.github.io/aladin-lite/A.html>`_

        See Also
        --------
        add_graphic_overlay_from_stcs: for shapes described as STC-S strings.

        Notes
        -----
        The possible `~regions.RegionVisual` options correspond to the
        Aladin Lite / ipyaladin parameters:

        .. table:: Correspondence between options
            :widths: auto

            ============== ===================== ======================
            RegionVisual        AladinLite              ipyaladin
            ============== ===================== ======================
            edgecolor      color                 color
            facecolor      fillColor             fill_color
            color          color and fillColor   color and fill_color
            alpha          opacity               opacity
            linewidth      lineWidth             line_width
            ============== ===================== ======================

        """
        if Region is None:
            raise ModuleNotFoundError(
                "To read regions objects, you need to install the regions library with "
                "'pip install regions'."
            )

        # Check if the region is a list of regions or a single
        # Region and convert it to a list of Regions
        if isinstance(region, Regions):
            region_list = region.regions
        elif not isinstance(region, list):
            region_list = [region]
        else:
            region_list = region

        regions_infos = []
        for region_element in region_list:
            if not isinstance(region_element, Region):
                raise ValueError(  # noqa: TRY004
                    "region must a `~regions` object or a list of `~regions` objects. "
                    "See the documentation for the supported region types."
                )

            from .utils._region_converter import RegionInfos  # noqa: PLC0415

            # Define behavior for each region type
            regions_infos.append(RegionInfos(region_element).to_clean_dict())

        graphic_options = self._overlay_manager.common_overlay_handling(
            graphic_options, "region"
        )

        overlay_info = self._overlay_manager.add_overlay(
            {
                "type": "overlay_region",
                "regions_infos": regions_infos,
                "update_info": region_list,
                "options": graphic_options,
            }
        )

        self._send_or_queue(
            {
                "event_name": "add_overlay",
                "regions_infos": regions_infos,
                "graphic_options": graphic_options,
            }
        )

        return overlay_info

    def add_overlay_from_stcs(
        self, stc_string: Iterable[str] | str, **overlay_options: any
    ) -> None:
        """Add an overlay layer defined by an STC-S string.

        Parameters
        ----------
        stc_string : str, Iterable[str]
            The STC-S string or an iterable of STC-S strings.
        overlay_options : keyword arguments
            The overlay options for all the STC-S strings
            See `Aladin Lite's graphic overlay options
            <https://cds-astro.github.io/aladin-lite/A.html>`_

        """
        warnings.warn(
            "'add_overlay_from_stcs' is deprecated, "
            "use 'add_graphic_overlay_from_stcs' instead. "
            "This will be removed in version 1.0.0.",
            DeprecationWarning,
            stacklevel=2,
        )
        self.add_graphic_overlay_from_stcs(stc_string, **overlay_options)

    def add_graphic_overlay_from_stcs(
        self, stc_string: Iterable[str] | str, **overlay_options: any
    ) -> None:
        """Add an overlay layer defined by an STC-S string.

        Parameters
        ----------
        stc_string : str, Iterable[str]
            The STC-S string or an iterable of STC-S strings.
        overlay_options : keyword arguments
            The overlay options for all the STC-S strings.
            See `Aladin Lite's graphic overlay options
            <https://cds-astro.github.io/aladin-lite/A.html>`_

        See Also
        --------
        add_graphic_overlay_from_region: if the shape is in an astropy `~regions`
        object.

        """
        overlay_options = self._overlay_manager.common_overlay_handling(
            overlay_options, "stcs_region"
        )

        region_list = [stc_string] if isinstance(stc_string, str) else stc_string

        regions_infos = [
            {
                "region_type": "stcs",
                "infos": {"stcs": region_element},
                "options": overlay_options,
            }
            for region_element in region_list
        ]

        overlay_info = self._overlay_manager.add_overlay(
            {
                "type": "overlay_stcs",
                "regions_infos": regions_infos,
                "update_info": region_list,
                "options": overlay_options,
            }
        )

        self._send_or_queue(
            {
                "event_name": "add_overlay",
                "regions_infos": regions_infos,
                "graphic_options": overlay_options,
            }
        )

        return overlay_info

    def remove_overlay(
        self, overlay: Iterable[str, Overlay] | str | Overlay, update_flag: Bool = False
    ) -> None:
        """Remove an overlay layer defined by a string.

        Parameters
        ----------
        overlay : str(s) or Overlay(s)
            The overlay name (str) or Overlay object to be removed.

        Raises
        ------
        TypeError
            Overlays are not provided as Overlay or names.
        ValueError
            Overlay does not exist.
        """
        if isinstance(overlay, Overlay):
            overlay_names = [overlay.name]
        elif isinstance(overlay, str):
            overlay_names = [overlay]
        elif isinstance(overlay, (list, tuple)):
            overlay_names = [o.name if isinstance(o, Overlay) else o for o in overlay]
        else:
            raise TypeError("overlay must be a str, Overlay, or iterable of these.")

        for name in overlay_names:
            if name not in self._overlay_manager:
                raise ValueError(
                    f"Cannot remove overlay `{name}` since this layer does not exist."
                )

            self._overlay_manager.pop(name)

            if not update_flag:
                self._selected_mask_listeners.pop(name, None)

        self._send_or_queue(
            {
                "event_name": "remove_overlay",
                "overlay_names": overlay_names,
            }
        )

    @widget_should_be_loaded
    def set_color_map(self, color_map_name: str) -> None:
        """Change the color map of the Aladin Lite widget.

        Parameters
        ----------
        color_map_name: str
            The name of the color map to use.

        """
        self.send({"event_name": "change_colormap", "colormap": color_map_name})

    @staticmethod
    def _normalize_mask(mask: ArrayLike) -> list[bool]:
        """Convert a boolean array-like into a JSON-serializable list of bools.

        Parameters
        ----------
        mask : ArrayLike
            A boolean array-like: a list, numpy array, or the result of a
            comparison on an astropy Table column (which may carry a missing-data
            mask).

        Returns
        -------
        list[bool]
            Python bools, one per element. Missing (masked) elements
            become ``False``.

        """
        # Replace masked elements with False so that they are never selected or shown.
        # (Masked elements are identified in a numpy MaskedArray's .mask, e.g.
        # from a comparison on an astropy column with missing values.)
        # Plain lists and arrays have no mask and pass through unchanged.
        filled = np.ma.filled(mask, False)

        # Coerce every element to a numpy bool (np.bool_), e.g. from ints or None.
        numpy_bools = np.asarray(filled, dtype=bool)

        # Convert the numpy bools to Python bools, so that they are JSON serializable.
        return numpy_bools.tolist()

    def _warn_if_mask_length_mismatch(
        self, overlay: str | Overlay, normalized_mask: list[bool]
    ) -> None:
        """Warn when the mask length differs from the table's.

        A mask without a length (e.g. a single ``True``) always warns. The length
        comparison applies when `overlay` is an `Overlay`, or the name of an
        `Overlay` known to the overlay manager, that carries a table with a length;
        otherwise it is skipped.

        Parameters
        ----------
        overlay : str or Overlay
            The name of the catalog overlay or its `Overlay` object.
        normalized_mask : list[bool]
            The mask as returned by `_normalize_mask`.

        """
        # this method -> *_by_mask -> widget_should_be_loaded wrapper -> caller
        caller_stacklevel = 4

        try:
            mask_length = len(normalized_mask)
        except TypeError:
            warnings.warn(
                f"The mask is a single value ({normalized_mask!r}) rather than one "
                "value per source. Mask values are matched to sources by row index.",
                stacklevel=caller_stacklevel,
            )
            return

        if isinstance(overlay, str) and overlay in self._overlay_manager:
            overlay = self._overlay_manager[overlay]
        if not isinstance(overlay, Overlay):
            return
        table = overlay.get("table")
        try:
            table_length = len(table)
        except TypeError:
            return
        if mask_length != table_length:
            warnings.warn(
                f"The mask has {mask_length} values but the table of overlay "
                f"'{overlay.name}' has {table_length} rows. Mask values are "
                "matched to sources by row index.",
                stacklevel=caller_stacklevel,
            )

    @widget_should_be_loaded
    def filter_by_mask(
        self,
        overlay: str | Overlay,
        mask: ArrayLike,
    ) -> None:
        """Filter sources in a catalog overlay using a boolean mask.

        Each mask value corresponds to the source at the same row index in the
        catalog. Sources with a true value are to be shown; sources with a false
        value are to be hidden.

        Parameters
        ----------
        overlay : str or Overlay
            The name of the catalog overlay or its `Overlay` object.
        mask : ArrayLike
            Boolean array-like (list, numpy array, or astropy Table column mask)
            aligned with the catalog source row indices. The mask should contain
            one value for each source in the catalog. Missing (masked) values are
            treated as false.

        Warns
        -----
        UserWarning
            If `mask` is a single value rather than a sequence, or if `overlay`
            resolves to a known `Overlay` with a table whose length differs from
            the length of `mask`.

        """
        if isinstance(overlay, Overlay):
            overlay_name = overlay.name
        elif isinstance(overlay, str):
            overlay_name = overlay
        else:
            raise TypeError("overlay must be a str or Overlay.")

        normalized_mask = self._normalize_mask(mask)
        self._warn_if_mask_length_mismatch(overlay, normalized_mask)
        message = {
            "event_name": "filter_by_mask",
            "overlay_name": overlay_name,
            "mask": normalized_mask,
        }
        self.send(message)

    @widget_should_be_loaded
    def select_by_mask(
        self,
        overlay: str | Overlay,
        mask: ArrayLike,
    ) -> None:
        """Select sources in a catalog overlay using a boolean mask.

        Each mask value corresponds to the source at the same row index in the
        catalog. Sources with a true value are selected; sources with a false
        value are not selected.

        Parameters
        ----------
        overlay : str or Overlay
            The name of the catalog overlay or its `Overlay` object.
        mask : ArrayLike
            Boolean array-like (list, numpy array, or astropy Table column mask)
            aligned with the catalog source row indices. The mask should contain
            one value for each source in the catalog. Missing (masked) values are
            treated as false.

        Warns
        -----
        UserWarning
            If `mask` is a single value rather than a sequence, or if `overlay`
            resolves to a known `Overlay` with a table whose length differs from
            the length of `mask`.

        """
        if isinstance(overlay, Overlay):
            overlay_name = overlay.name
        elif isinstance(overlay, str):
            overlay_name = overlay
        else:
            raise TypeError("overlay must be a str or Overlay.")

        normalized_mask = self._normalize_mask(mask)
        self._warn_if_mask_length_mismatch(overlay, normalized_mask)
        message = {
            "event_name": "select_by_mask",
            "overlay_name": overlay_name,
            "mask": normalized_mask,
        }
        self.send(message)

    def selection(self, selection_type: str = "rectangle") -> None:
        """Trigger the selection tool.

        Parameters
        ----------
        selection_type: str
            The type of selection tool to trigger. Can be 'circle' or 'rectangle'.
            Default is 'rect'.

        """
        # Note: Polygon selection exists but is not supported by Aladin Lite
        if selection_type not in {"circle", "rectangle"}:
            raise ValueError("selection_type must be 'circle' or 'rectangle'")
        self.send({"event_name": "trigger_selection", "selection_type": selection_type})

    def rectangular_selection(self) -> None:
        """Trigger the rectangular selection tool.

        Notes
        -----
        This method is deprecated, use selection instead
        """
        warnings.warn(
            "rectangular_selection is deprecated, use selection('rectangle') instead "
            "This will be removed in version 1.0.0.",
            DeprecationWarning,
            stacklevel=2,
        )
        self.selection()

    # Adding a listener

    @widget_should_be_loaded
    def set_listener(self, listener_type: str, callback: Callable) -> None:
        """Set a listener for an event to the widget.

        Parameters
        ----------
        listener_type : str
            Can either be 'object_hovered', 'object_clicked', 'click', or 'select'
        callback : Callable
            A python function to be called when the event corresponding to the
            listener_type is detected

        """
        if listener_type in {"objectHovered", "object_hovered"}:
            self.listener_callback["object_hovered"] = callback
        elif listener_type in {"objectClicked", "object_clicked"}:
            self.listener_callback["object_clicked"] = callback
        elif listener_type == "click":
            self.listener_callback["click"] = callback
        elif listener_type == "select":
            self.listener_callback["select"] = callback
        else:
            raise ValueError(
                "listener_type must be 'object_hovered', "
                "'object_clicked', 'click', or 'select'"
            )

    @widget_should_be_loaded
    def add_listener(self, listener_type: str, callback: Callable) -> None:
        """Add a listener to the widget. Use set_listener instead.

        Parameters
        ----------
        listener_type: str
            Can either be 'object_hovered', 'object_clicked', 'click' or 'select'
        callback: Callable
            A python function to be called when the event corresponding to the
            listener_type is detected

        Notes
        -----
        This method is deprecated, use set_listener instead

        """
        warnings.warn(
            "add_listener is deprecated, use set_listener instead. "
            "This will be removed in version 1.0.0.",
            DeprecationWarning,
            stacklevel=2,
        )
        self.set_listener(listener_type, callback)
