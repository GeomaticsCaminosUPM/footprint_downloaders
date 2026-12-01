"""Plug-in point for official cadasters (none implemented yet).

To add one (e.g. the Spanish Catastro), subclass :class:`CadasterSource`,
implement ``fetch`` and register it::

    class SpainCadaster(CadasterSource):
        name = "cadaster_es"
        bounds = (-19.0, 27.0, 5.0, 44.5)  # optional quick coverage test

        def fetch(self, aoi, *, cache_dir=None, workers=4, verbose=False):
            gdf = ...  # polygons in EPSG:4326
            gdf["cadaster_height"] = ...      # optional, metres
            gdf["cadaster_n_floors"] = ...    # optional
            gdf["cadaster_year"] = ...        # optional, construction year
            return standardize(gdf, self.name)

        # optional: parks / roads / plots without buildings; worse sources cannot add
        # footprints there
        def exclusion_areas(self, aoi, *, cache_dir=None, workers=4, verbose=False):
            return ...  # shapely (multi)polygon in EPSG:4326, or None

    register_cadaster("ES", SpainCadaster())

The standard ``cadaster`` source then queries every registered cadaster that
covers the AOI, and it ranks first in :func:`download_footprints`.
"""

from __future__ import annotations

import warnings
from abc import abstractmethod
from typing import Callable

import geopandas as gpd
import pandas as pd
from shapely.geometry import box
from shapely.geometry.base import BaseGeometry

from .base import Source, register_source
from .merge import remove_overlaps
from .schema import empty

_CADASTERS: list[tuple[object, "CadasterSource"]] = []


class CadasterSource(Source):
    """Base class of cadaster implementations.

    ``fetch`` must return the standard schema (``id, source, geometry``) and
    may add ``cadaster_height``, ``cadaster_n_floors`` and ``cadaster_year``
    (or the first-construction / last-modification variants).
    """

    #: Optional ``(minx, miny, maxx, maxy)`` in EPSG:4326 for coverage tests.
    bounds: tuple[float, float, float, float] | None = None
    default = False  # reached through the aggregate 'cadaster' source

    @abstractmethod
    def fetch(self, aoi, *, cache_dir=None, workers=4, verbose=False):
        """Return cadaster footprints intersecting ``aoi`` (EPSG:4326)."""

    def covers(self, aoi: BaseGeometry) -> bool:
        """Whether this cadaster covers the AOI (default: bounds test, else True)."""
        return True if self.bounds is None else box(*self.bounds).intersects(aoi)


def register_cadaster(
    country_or_predicate: str | Callable[[BaseGeometry], bool] | None,
    source: CadasterSource,
) -> CadasterSource:
    """Register a cadaster.

    Args:
        country_or_predicate: Label (e.g. ISO code, informational; coverage then
            comes from ``source.covers``) or a ``predicate(aoi) -> bool``.
        source: The :class:`CadasterSource` instance.
    """
    _CADASTERS.append((country_or_predicate, source))
    return source


def registered_cadasters(aoi: BaseGeometry | None = None) -> list[CadasterSource]:
    """Registered cadasters covering ``aoi`` (all when ``aoi`` is None)."""
    out = []
    for key, src in _CADASTERS:
        ok = True
        if aoi is not None:
            ok = key(aoi) if callable(key) else src.covers(aoi)
        if ok:
            out.append(src)
    return out


class CadasterAggregate(Source):
    """The ``cadaster`` source: all registered cadasters that cover the AOI."""

    name = "cadaster"
    quality = 200

    def fetch(self, aoi, *, cache_dir=None, workers=4, verbose=False):
        parts = []
        for src in registered_cadasters(aoi):
            try:
                parts.append(
                    src.fetch(aoi, cache_dir=cache_dir, workers=workers, verbose=verbose)
                )
            except Exception as exc:  # noqa: BLE001
                warnings.warn(f"Cadaster {src.name!r} failed: {exc}", stacklevel=2)
        parts = [p for p in parts if len(p)]
        if not parts:
            return empty()
        gdf = gpd.GeoDataFrame(pd.concat(parts, ignore_index=True), crs=4326)
        return remove_overlaps(gdf)

    def exclusion_areas(self, aoi, *, cache_dir=None, workers=4, verbose=False):
        """Union of the non-building areas (parcels without buildings, roads...) of the
        registered cadasters; each overrides :meth:`Source.exclusion_areas` (optional)."""
        from .exclusions import union

        geoms = []
        for src in registered_cadasters(aoi):
            try:
                g = src.exclusion_areas(aoi, cache_dir=cache_dir, workers=workers, verbose=verbose)
            except Exception as exc:  # noqa: BLE001
                warnings.warn(f"Cadaster {src.name!r} exclusion areas failed: {exc}", stacklevel=2)
                continue
            if g is not None:
                geoms.append(g)
        return union(geoms)


register_source(CadasterAggregate())
