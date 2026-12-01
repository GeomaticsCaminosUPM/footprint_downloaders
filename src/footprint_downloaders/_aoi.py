"""AOI parsing helpers."""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import shapely
from shapely.geometry.base import BaseGeometry


def parse_aoi(aoi) -> BaseGeometry:
    """Return the AOI as a single shapely geometry in EPSG:4326.

    Args:
        aoi: A shapely geometry (assumed EPSG:4326), a GeoDataFrame/GeoSeries
            (any CRS), a ``(minx, miny, maxx, maxy)`` bbox in EPSG:4326, or a
            path to any vector file readable by geopandas.
    """
    if isinstance(aoi, (str, Path)):
        aoi = gpd.read_file(aoi)
    if isinstance(aoi, (gpd.GeoDataFrame, gpd.GeoSeries)):
        if aoi.crs is not None and aoi.crs.to_epsg() != 4326:
            aoi = aoi.to_crs(4326)
        geom = shapely.union_all(
            aoi.geometry.values if hasattr(aoi, "geometry") else aoi.values
        )
    elif isinstance(aoi, BaseGeometry):
        geom = aoi
    elif isinstance(aoi, (tuple, list)) and len(aoi) == 4:
        geom = shapely.box(*aoi)
    else:
        raise TypeError(f"Unsupported AOI type: {type(aoi)!r}")
    if geom.is_empty:
        raise ValueError("AOI is empty")
    if not geom.is_valid:
        geom = shapely.make_valid(geom)
    return geom
