"""Source interface and registry."""

from __future__ import annotations

from abc import ABC, abstractmethod

import geopandas as gpd
from shapely.geometry.base import BaseGeometry


class Source(ABC):
    """A footprint source. Subclass, set ``name``/``quality`` and implement ``fetch``."""

    #: Registry key.
    name: str = ""
    #: Default quality rank; higher wins when sources overlap.
    quality: int = 0
    #: Whether this source is attempted automatically.
    default: bool = True

    @abstractmethod
    def fetch(
        self,
        aoi: BaseGeometry,
        *,
        cache_dir=None,
        workers: int = 4,
        verbose: bool = False,
    ) -> gpd.GeoDataFrame:
        """Download footprints intersecting ``aoi`` (EPSG:4326), standard schema."""

    def exclusion_areas(
        self,
        aoi: BaseGeometry,
        *,
        cache_dir=None,
        workers: int = 4,
        verbose: bool = False,
    ) -> BaseGeometry | None:
        """Areas this source maps as NOT being a building (optional).

        Return a (multi)polygon in EPSG:4326 of parks, parking lots, roads, water, ...
        or ``None`` (default). Footprints from worse sources that fall mostly inside
        these areas are dropped by :func:`footprint_downloaders.merge.merge_ranked`.
        """
        return None


_REGISTRY: dict[str, Source] = {}


def register_source(source: Source) -> Source:
    """Register a custom :class:`Source` so it can be used by name."""
    _REGISTRY[source.name] = source
    return source


def get_source(name: str) -> Source:
    name = name.lower()
    if name in ("cadastre", "cadastral", "catastro"):  # accepted spellings
        name = "cadaster"
    try:
        return _REGISTRY[name]
    except KeyError:
        raise ValueError(
            f"Unknown source {name!r}. Available: {sorted(_REGISTRY)}"
        ) from None


def list_sources(include_optional: bool = False) -> list[str]:
    """Source names ordered best quality first.

    Args:
        include_optional: Also list sources with ``default=False`` (e.g. vantor,
            which needs user data).
    """
    srcs = [s for s in _REGISTRY.values() if include_optional or s.default]
    return [s.name for s in sorted(srcs, key=lambda s: -s.quality)]
