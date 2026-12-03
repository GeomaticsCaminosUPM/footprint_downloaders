"""Vantor footprints: supplied by the user (file or GeoDataFrame)."""

from __future__ import annotations

import geopandas as gpd

from .base import Source, register_source
from .schema import empty, standardize


class VantorSource(Source):
    """Vantor footprints. Data must be provided by the user.

    Call :meth:`set_data` (or pass ``vantor=`` to ``download_footprints``). Attribute columns are
    only returned with ``attributes=True`` (a plain ``height`` column is read as ``vantor_height``).
    """

    name = "vantor"
    quality = 70
    default = False  # only used when data was provided

    def __init__(self, data=None):
        self.data = None
        if data is not None:
            self.set_data(data)

    def set_data(self, data) -> None:
        """Set a vector file path or a GeoDataFrame."""
        gdf = gpd.read_file(data) if not isinstance(data, gpd.GeoDataFrame) else data
        gdf = gdf.copy()
        if "vantor_height" not in gdf and "height" in gdf:
            gdf = gdf.rename(columns={"height": "vantor_height"})
        self.data = gdf

    def fetch(self, aoi, *, cache_dir=None, workers=4, verbose=False):
        if self.data is None:
            raise ValueError("vantor needs user data: pass vantor=<file or GeoDataFrame>")
        gdf = standardize(self.data, self.name)
        return gdf[gdf.intersects(aoi)] if len(gdf) else empty()


register_source(VantorSource())
