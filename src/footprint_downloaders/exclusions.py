"""Areas a source maps as NOT being a building (parks, parking lots, roads, water...).

A better source that delineates such an area where a worse source has a footprint
overrides it: see :func:`footprint_downloaders.merge.merge_ranked`.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import geopandas as gpd
import numpy as np
import shapely
from shapely.geometry.base import BaseGeometry

#: Half-width in metres of the road/rail corridor drawn around a centreline, by class.
HALF_WIDTH_M = {
    "motorway": 8.0, "trunk": 8.0, "primary": 6.0, "secondary": 5.0, "tertiary": 4.0,
    "motorway_link": 5.0, "trunk_link": 5.0, "primary_link": 4.0, "secondary_link": 4.0,
    "tertiary_link": 3.5, "residential": 3.0, "unclassified": 3.0, "living_street": 3.0,
    "service": 2.5, "rail": 2.5, "light_rail": 2.5, "tram": 2.0,
}  # fmt: skip
#: Footway-like classes are not excluded: they are narrow and run between buildings.


def buffer_lines(lines: gpd.GeoSeries, classes, default: float = 0.0) -> list[BaseGeometry]:
    """Buffer EPSG:4326 centrelines by a half-width per class; classes absent from
    :data:`HALF_WIDTH_M` use ``default`` (0 skips them)."""
    widths = np.array([HALF_WIDTH_M.get(c, default) for c in classes], dtype=float)
    keep = widths > 0
    if not keep.any() or lines.empty:
        return []
    lines = lines[keep]
    utm = lines.estimate_utm_crs()
    buf = lines.to_crs(utm).buffer(widths[keep], cap_style="flat")
    return list(gpd.GeoSeries(buf, crs=utm).to_crs(4326).values)


def union(geoms, clip: BaseGeometry | None = None) -> BaseGeometry | None:
    """Union of polygonal geometries (invalid ones repaired, optionally clipped to ``clip``);
    None when empty."""
    arr = np.asarray([g for g in geoms if g is not None], dtype=object)
    if len(arr) == 0:
        return None
    arr = shapely.make_valid(arr)
    if clip is not None:  # huge polygons (ocean, landcover) are cut to the area of interest
        arr = shapely.intersection(arr, clip)
    arr = np.array(
        [p for g in arr for p in shapely.get_parts(g) if p.geom_type == "Polygon"], dtype=object
    )
    if len(arr) == 0:
        return None
    u = shapely.union_all(arr)
    return None if u.is_empty else u


def cache_path(cache_dir, name: str, aoi: BaseGeometry, extra: str = "") -> Path:
    """Cache file for the exclusion geometry of ``aoi`` (keyed by rounded bounds)."""
    key = hashlib.md5(f"{[round(b, 4) for b in aoi.bounds]}{extra}".encode()).hexdigest()[:12]
    d = Path(cache_dir) / "exclusions"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{name}_{key}.wkb"


def load_cached(path: Path):
    """Read a cached exclusion geometry (``None`` if absent); empty marker -> empty polygon."""
    if not path.exists():
        return False
    data = path.read_bytes()
    return shapely.from_wkb(data) if data else None


def save_cached(path: Path, geom: BaseGeometry | None) -> None:
    """Write ``geom`` (or an empty marker for None) to the cache."""
    path.write_bytes(shapely.to_wkb(geom) if geom is not None else b"")


def fraction_inside(cand: gpd.GeoDataFrame, excl: BaseGeometry) -> np.ndarray:
    """Fraction (0-1) of each candidate's area lying inside ``excl``."""
    out = np.zeros(len(cand))
    if cand.empty or excl is None or excl.is_empty:
        return out
    geoms = cand.geometry.values
    parts = shapely.get_parts(excl)  # disjoint components of a union
    ci, pi = shapely.STRtree(parts).query(geoms, predicate="intersects")
    if len(ci) == 0:
        return out
    inter = shapely.area(shapely.intersection(geoms[ci], parts[pi]))
    np.add.at(out, ci, inter)
    return np.minimum(out / np.maximum(shapely.area(geoms), 1e-30), 1.0)
