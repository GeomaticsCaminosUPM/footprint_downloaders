"""Areas a source maps as NOT being a building (parks, parking lots, roads, water...).

A better source that delineates such an area where a worse source has a footprint
overrides it: see :func:`footprint_downloaders.merge.merge_ranked`.

Every area has an ``exclusionType`` (see :data:`EXCLUSION_COLORS` for the vocabulary). The map from
source tags to types is data (:data:`OSM_EXCLUSION_TYPES`, :data:`OVERTURE_EXCLUSION_TYPES`) and can
be extended or reduced with ``download_footprints(..., exclusion_types={...})``.

Detection rules
---------------
- **Polygons** (parks, pitches, parking, cemeteries, water, wetland, farmland, runways, quarries...):
  taken as they are from the tags/classes in the type tables. Residential, commercial and industrial
  land use are deliberately not exclusions, because buildings stand there.
- **Lines** (roads, railways, taxiways, rivers): centrelines buffered to a corridor. The width is the
  mapped ``width`` tag when numeric, else ``lanes * 3 m`` when that is wider than the class default,
  else the class default (:data:`ROAD_WIDTH_M`, :data:`RAIL_WIDTH_M`, :data:`WATERWAY_WIDTH_M`,
  :data:`AIRFIELD_WIDTH_M`); always limited to :data:`MAX_WIDTH_M`. Footways, paths, cycleways and
  tracks are narrow and run between buildings: they are not excluded. Tunnels are skipped.
- A footprint is only vetoed when more than ``exclusion_overlap`` (default 50%) of its area is
  inside such land, so a building that merely touches a road corridor or sits next to a park is kept.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import geopandas as gpd
import numpy as np
import shapely
from shapely.geometry.base import BaseGeometry

#: Types that can appear in ``exclusionType`` and a colourblind-safe colour for each.
EXCLUSION_COLORS = {
    "water": "#0072B2", "wetland": "#56B4E9", "beach": "#F0E442", "park": "#009E73",
    "green": "#8FD19E", "sports": "#117733", "playground": "#88CCEE", "parking": "#999999",
    "cemetery": "#AA4499", "farmland": "#DDCC77", "plaza": "#CC79A7", "airfield": "#332288",
    "quarry": "#8C6D31", "rock": "#6E5B4B", "road": "#D55E00", "railway": "#000000",
}  # fmt: skip

#: Full corridor width in metres per road class (OSM ``highway`` / Overture road ``class``).
#: Footway-like classes (footway, path, cycleway, steps, pedestrian, track) are absent on purpose.
ROAD_WIDTH_M = {
    "motorway": 12.0, "trunk": 12.0, "primary": 9.0, "secondary": 8.0, "tertiary": 7.0,
    "motorway_link": 8.0, "trunk_link": 8.0, "primary_link": 6.5, "secondary_link": 6.0,
    "tertiary_link": 5.5, "residential": 6.0, "unclassified": 6.0, "living_street": 5.0,
    "service": 3.5,
}  # fmt: skip
#: Full corridor width per railway class (a single track with ballast ~ 7 m). Abandoned, disused,
#: platform and subway lines are not excluded.
RAIL_WIDTH_M = {
    "rail": 7.0, "standard_gauge": 7.0, "narrow_gauge": 6.0, "light_rail": 6.0, "tram": 4.5,
    "funicular": 4.0, "monorail": 4.0,
}  # fmt: skip
#: Full corridor width per waterway line (rivers/canals mapped only as a centreline).
WATERWAY_WIDTH_M = {"river": 12.0, "canal": 10.0, "stream": 3.0, "drain": 3.0, "ditch": 2.0}
#: Full width of airfield lines (OSM ``aeroway``).
AIRFIELD_WIDTH_M = {"runway": 45.0, "taxiway": 20.0}
#: Hard upper limit for any corridor, to stay conservative with wrongly tagged widths.
MAX_WIDTH_M = 24.0
#: Width limit for airfield lines (runways are wider than roads).
MAX_AIRFIELD_WIDTH_M = 60.0

#: OSM polygon tags -> exclusion type. Keys are ``"key=value"`` (``"key=*"`` matches any value).
#: Use ``None`` as a value to switch a default off.
OSM_EXCLUSION_TYPES: dict[str, str | None] = {
    "leisure=park": "park", "leisure=garden": "park", "leisure=common": "park",
    "leisure=dog_park": "park", "leisure=recreation_ground": "park", "leisure=nature_reserve": "park",
    "leisure=playground": "playground", "leisure=pitch": "sports", "leisure=track": "sports",
    "leisure=golf_course": "sports", "leisure=swimming_pool": "water",
    "landuse=grass": "green", "landuse=meadow": "green", "landuse=village_green": "green",
    "landuse=flowerbed": "green", "landuse=greenfield": "green",
    "landuse=recreation_ground": "park", "landuse=cemetery": "cemetery",
    "landuse=basin": "water", "landuse=reservoir": "water",
    "landuse=farmland": "farmland", "landuse=orchard": "farmland", "landuse=vineyard": "farmland",
    "landuse=quarry": "quarry", "landuse=landfill": "quarry",
    "amenity=parking": "parking", "amenity=parking_space": "parking", "amenity=grave_yard": "cemetery",
    "amenity=fountain": "water",
    "natural=water": "water", "natural=bay": "water", "natural=wetland": "wetland",
    "natural=beach": "beach", "natural=sand": "beach", "natural=grassland": "green",
    "natural=scrub": "green", "natural=bare_rock": "rock",
    "aeroway=runway": "airfield", "aeroway=taxiway": "airfield", "aeroway=apron": "airfield",
    "aeroway=helipad": "airfield",
}  # fmt: skip

#: Overture ``base`` classes -> exclusion type. Keys are ``"<type>=<class>"`` with the Overture type
#: ``land_use``, ``land``, ``water`` or ``infrastructure`` (``"water=*"`` any class).
OVERTURE_EXCLUSION_TYPES: dict[str, str | None] = {
    "land_use=park": "park", "land_use=garden": "park", "land_use=dog_park": "park",
    "land_use=recreation_ground": "park", "land_use=grass": "green", "land_use=village_green": "green",
    "land_use=pitch": "sports", "land_use=golf_course": "sports", "land_use=track": "sports",
    "land_use=playground": "playground", "land_use=pedestrian": "plaza", "land_use=plaza": "plaza",
    "land_use=cemetery": "cemetery", "land_use=parking": "parking",
    "land=grass": "green", "land=grassland": "green", "land=wetland": "wetland",
    "land=mangrove": "wetland", "land=marsh": "wetland", "land=swamp": "wetland",
    "land=sand": "beach", "land=beach": "beach", "land=bare_rock": "rock", "land=rock": "rock",
    "land=reef": "rock", "land=glacier": "rock",
    "water=*": "water", "water=swimming_pool": None,
    "infrastructure=parking": "parking", "infrastructure=runway": "airfield",
    "infrastructure=taxiway": "airfield", "infrastructure=apron": "airfield",
    "infrastructure=helipad": "airfield",
}  # fmt: skip


def resolve_type(table: dict[str, str | None], key: str, value) -> str | None:
    """Exclusion type of ``key=value`` in ``table`` (exact entry first, then ``key=*``), or None."""
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return None
    hit = table.get(f"{key}={value}", table.get(f"{key}=*"))
    return hit or None


def merged_types(defaults: dict, user: dict | None) -> dict:
    """``defaults`` updated with the user's ``{"key=value": type | None}`` entries."""
    out = dict(defaults)
    out.update(user or {})
    return out


def _width(cls_width: float, tags: dict | None, cap: float = MAX_WIDTH_M) -> float:
    """Corridor width: mapped ``width``, else wider of class default and ``lanes * 3``, limited to ``cap``."""
    tags = tags or {}
    try:
        w = float(str(tags.get("width", "")).replace(",", ".").split()[0])
        if w > 0:
            return min(w, cap)
    except (ValueError, IndexError):
        pass
    try:
        lanes = float(tags.get("lanes", "nan"))
        if lanes > 0:
            cls_width = max(cls_width, 3.0 * lanes)
    except ValueError:
        pass
    return min(cls_width, cap)


def buffer_lines(
    lines: gpd.GeoSeries,
    widths,
    *,
    tags: list | None = None,
    cap: float = MAX_WIDTH_M,
) -> list[BaseGeometry]:
    """Buffer EPSG:4326 centrelines by a corridor of full width ``widths`` (metres, one per line).

    Args:
        lines: Centrelines (EPSG:4326).
        widths: Class default full width per line; ``0``/NaN skips the line.
        tags: Optional per-line tag dicts; a numeric ``width`` or ``lanes`` overrides the default.
        cap: Upper limit of the corridor width (m).

    Returns:
        Corridor polygons in EPSG:4326.
    """
    widths = np.asarray(widths, dtype=float)
    keep = np.nan_to_num(widths) > 0
    if not keep.any() or len(lines) == 0:
        return []
    w = np.array([_width(widths[i], tags[i] if tags is not None else None, cap) for i in np.flatnonzero(keep)])
    lines = lines[keep]
    utm = lines.estimate_utm_crs()
    buf = lines.to_crs(utm).buffer(w / 2.0, cap_style="flat")
    return list(gpd.GeoSeries(buf, crs=utm).to_crs(4326).values)


def class_widths(classes, table: dict[str, float]) -> np.ndarray:
    """Default width per class from ``table`` (0 for classes that are not excluded)."""
    return np.array([table.get(c, 0.0) for c in classes], dtype=float)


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


def typed_layer(items: dict[str, list], source: str, clip: BaseGeometry | None = None) -> gpd.GeoDataFrame:
    """One row per type with the union of its polygons: ``exclusionType, exclusionSource, geometry``."""
    rows, geoms = [], []
    for typ, polys in items.items():
        u = union(polys, clip)
        if u is not None:
            rows.append({"exclusionType": typ, "exclusionSource": source})
            geoms.append(u)
    return gpd.GeoDataFrame(rows or {"exclusionType": [], "exclusionSource": []}, geometry=geoms, crs=4326)


def union_of_layer(layer: gpd.GeoDataFrame | None) -> BaseGeometry | None:
    """Union of all areas of an exclusion layer (``None`` when empty)."""
    if layer is None or len(layer) == 0:
        return None
    u = shapely.union_all(layer.geometry.values)
    return None if u.is_empty else u


def cache_path(cache_dir, name: str, aoi: BaseGeometry, extra: str = "") -> Path:
    """Cache file stem for the exclusion layer of ``aoi`` (keyed by rounded bounds and ``extra``)."""
    key = hashlib.md5(f"{[round(b, 4) for b in aoi.bounds]}{extra}".encode()).hexdigest()[:12]
    d = Path(cache_dir) / "exclusions"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{name}_{key}.gpkg"


def types_key(types: dict | None) -> str:
    """Stable string of a user type table, to key the cache."""
    return json.dumps(types or {}, sort_keys=True)


def load_cached(path: Path):
    """Read a cached exclusion layer (``False`` if absent, empty GeoDataFrame if cached as empty)."""
    if path.with_suffix(".empty").exists():
        return typed_layer({}, "")
    if not path.exists():
        return False
    return gpd.read_file(path)


def save_cached(path: Path, layer: gpd.GeoDataFrame) -> None:
    """Write an exclusion layer (an empty marker file when it has no rows)."""
    if len(layer) == 0:
        path.with_suffix(".empty").write_bytes(b"")
        return
    layer.to_file(path, driver="GPKG")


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


def rasterize_layer(layer: gpd.GeoDataFrame, path, res_m: float = 2.0, order: list[str] | None = None):
    """Paint an exclusion layer to a categorical GeoTIFF (UTM) for map overlays.

    Pixel value = 1 + index of the type in ``order`` (default: the keys of :data:`EXCLUSION_COLORS`);
    0 is nodata. Later types in ``order`` are painted on top (roads and railways last).

    Returns:
        ``(path, order)`` or ``(None, order)`` when the layer is empty.
    """
    import rasterio
    from rasterio import features
    from rasterio.transform import from_origin

    order = list(order or EXCLUSION_COLORS)
    if layer is None or len(layer) == 0:
        return None, order
    utm = layer.estimate_utm_crs()
    g = layer.to_crs(utm)
    minx, miny, maxx, maxy = g.total_bounds
    w, h = int((maxx - minx) / res_m) + 2, int((maxy - miny) / res_m) + 2
    tr = from_origin(minx - res_m, maxy + res_m, res_m, res_m)
    shapes = []
    for typ in order:
        sel = g[g["exclusionType"] == typ]
        shapes += [(geom, order.index(typ) + 1) for geom in sel.geometry]
    arr = features.rasterize(shapes, out_shape=(h, w), transform=tr, fill=0, dtype="uint8")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(path, "w", driver="GTiff", dtype="uint8", count=1, width=w, height=h, crs=utm,
                       transform=tr, nodata=0, compress="deflate") as dst:
        dst.write(arr, 1)
    return path, order


__all__ = [
    "EXCLUSION_COLORS", "ROAD_WIDTH_M", "RAIL_WIDTH_M", "WATERWAY_WIDTH_M", "AIRFIELD_WIDTH_M", "MAX_WIDTH_M",
    "OSM_EXCLUSION_TYPES", "OVERTURE_EXCLUSION_TYPES", "buffer_lines", "class_widths", "fraction_inside",
    "merged_types", "rasterize_layer", "resolve_type", "typed_layer", "union", "union_of_layer",
]
