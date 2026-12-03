"""OpenStreetMap buildings from Geofabrik PBF extracts (no Overpass API)."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
import requests
import shapely
from shapely.geometry.base import BaseGeometry

from . import exclusions as excl
from .base import Source, register_source
from .schema import empty, standardize

_INDEX = "https://download.geofabrik.de/index-v1.json"
_HEADERS = {"User-Agent": "footprint_downloaders (python)"}
_DEFAULT_CACHE = Path.home() / ".cache" / "footprint_downloaders"
_NUM = r'"{key}"=>"(\d+(?:[.,]\d+)?)'


def _tag(series, key: str) -> np.ndarray:
    return (
        series.fillna("")
        .str.extract(_NUM.format(key=re.escape(key)))[0]
        .str.replace(",", ".")
        .astype(float)
        .to_numpy()
    )


def _load_index(cache: Path) -> gpd.GeoDataFrame:
    """Geofabrik extract index with polygons (cached for 30 days)."""
    path = cache / "geofabrik_index.json"
    if not path.exists() or time.time() - path.stat().st_mtime > 30 * 86400:
        r = requests.get(_INDEX, headers=_HEADERS, timeout=60)
        r.raise_for_status()
        path.write_bytes(r.content)
    feats = json.loads(path.read_text())["features"]
    gdf = gpd.GeoDataFrame(
        {
            "id": [f["properties"]["id"] for f in feats],
            "pbf": [f["properties"]["urls"].get("pbf") for f in feats],
        },
        geometry=[shapely.geometry.shape(f["geometry"]) for f in feats],
        crs=4326,
    )
    return gdf[gdf["pbf"].notna()]


def select_extracts(
    aoi: BaseGeometry, index: gpd.GeoDataFrame
) -> list[tuple[str, str]]:
    """Smallest Geofabrik extracts covering the AOI, as ``(id, pbf_url)``."""
    cand = index[index.intersects(aoi)].copy()
    cand["area"] = shapely.area(cand.geometry.values)
    cand = cand.sort_values("area")
    chosen, remaining = [], aoi
    for row in cand.itertuples():
        if remaining.is_empty or not row.geometry.intersects(remaining):
            continue
        chosen.append((row.id, row.pbf))
        remaining = remaining.difference(row.geometry)
        if remaining.area < 1e-9:
            break
    return chosen


def _download(url: str, dest: Path) -> Path:
    """Stream a single file (one polite request, cached)."""
    if dest.exists():
        return dest
    tmp = dest.with_suffix(".part")
    with requests.get(url, headers=_HEADERS, stream=True, timeout=60) as r:
        r.raise_for_status()
        with open(tmp, "wb") as f:
            f.writelines(r.iter_content(1 << 20))
    tmp.rename(dest)
    return dest


_TUNNEL = re.compile(r'"tunnel"=>"(?!no")')
_TAG = re.compile(r'"([^"]+)"=>"([^"]*)"')
_POLY_COLUMNS = ("aeroway", "amenity", "landuse", "leisure", "man_made", "natural")  # columns of the OSM layer


def _tags(other: str, keys=("width", "lanes", "aeroway", "tunnel")) -> dict:
    """The wanted ``key=>value`` pairs of an ``other_tags`` string."""
    return {k: v for k, v in _TAG.findall(other or "") if k in keys}


def _tag_values(df, key: str):
    """Values of OSM tag ``key``: the layer column when GDAL has one, else read from ``other_tags``."""
    if key in df.columns:
        return df[key]
    return df["other_tags"].fillna("").str.extract(rf'"{re.escape(key)}"=>"([^"]*)"')[0]


def classify_polygons(g, table: dict, keys=None) -> pd.Series:
    """Exclusion type of every row of an OSM ``multipolygons`` frame (``None`` when no tag matches).

    The first key of ``table`` that gives a type wins. Tags without a GDAL column are read from ``other_tags``.
    """
    keys = keys or list(dict.fromkeys(k.split("=", 1)[0] for k in table))
    typ = pd.Series([None] * len(g), index=g.index, dtype="object")
    for key in keys:
        vals = _tag_values(g, key)
        mapped = vals.map(lambda v, key=key: excl.resolve_type(table, key, v) if isinstance(v, str) else None)
        typ = typ.fillna(mapped)
    return typ


class OSMSource(Source):
    """OpenStreetMap buildings read from the smallest Geofabrik PBF covering the AOI.

    The PBF is downloaded once (single request) and cached in
    ``cache_dir`` (default ``~/.cache/footprint_downloaders``); the buildings
    are then read locally with GDAL's OSM driver, so there is no API rate limit.
    """

    name = "osm"
    quality = 60

    def _pbfs(self, aoi, cache: Path, verbose: bool):
        (cache / "osm").mkdir(parents=True, exist_ok=True)
        for ext_id, url in select_extracts(aoi, _load_index(cache)):
            if verbose:
                print(f"[footprint_downloaders] osm: using Geofabrik extract {ext_id}")
            yield ext_id, _download(url, cache / "osm" / f"{ext_id}.osm.pbf")

    def fetch(
        self,
        aoi: BaseGeometry,
        *,
        cache_dir=None,
        workers: int = 4,
        verbose: bool = False,
    ) -> gpd.GeoDataFrame:
        cache = Path(cache_dir) if cache_dir else _DEFAULT_CACHE
        parts = []
        for _ext_id, pbf in self._pbfs(aoi, cache, verbose):
            g = pyogrio.read_dataframe(
                pbf,
                layer="multipolygons",
                bbox=tuple(aoi.bounds),
                where="building IS NOT NULL",
                columns=["osm_id", "osm_way_id", "building", "other_tags"],
            )
            if len(g):
                g["id"] = "osm/" + g["osm_id"].fillna(g["osm_way_id"]).astype(str)
                g["osm_height"] = _tag(g["other_tags"], "height")
                g["osm_nFloors"] = _tag(g["other_tags"], "building:levels")
                parts.append(g)
        if not parts:
            return empty()
        gdf = gpd.GeoDataFrame(
            pd.concat(parts, ignore_index=True), crs=4326
        )
        gdf = gdf.drop_duplicates("id")
        return standardize(gdf, self.name)

    def exclusion_layer(self, aoi, *, cache_dir=None, workers: int = 4, verbose: bool = False, types=None):
        """Typed non-building areas: parks, pitches, parking, cemeteries, water, wetland, runways, roads...

        Polygons are classified with :data:`footprint_downloaders.exclusions.OSM_EXCLUSION_TYPES`
        (``types`` extends it); highway, railway, waterway and runway/taxiway lines are buffered to a
        corridor (tunnels skipped, see :mod:`footprint_downloaders.exclusions`). Read locally from the
        cached PBF; the result is cached per AOI.

        Returns:
            GeoDataFrame ``exclusionType, exclusionSource, geometry`` (one row per type).
        """
        cache = Path(cache_dir) if cache_dir else _DEFAULT_CACHE
        path = excl.cache_path(cache, "osm", aoi, excl.types_key(types))
        hit = excl.load_cached(path)
        if hit is not False:
            return hit
        table = excl.merged_types(excl.OSM_EXCLUSION_TYPES, types)
        keys = list(dict.fromkeys(k.split("=", 1)[0] for k in table))
        items: dict[str, list] = {}
        for _ext_id, pbf in self._pbfs(aoi, cache, verbose):
            cols = [c for c in _POLY_COLUMNS if c in keys] + ["other_tags", "osm_id"]
            has = " OR ".join(f"{k} IS NOT NULL" if k in _POLY_COLUMNS else f"other_tags LIKE '%\"{k}\"=>%'"
                              for k in keys)
            g = pyogrio.read_dataframe(pbf, layer="multipolygons", bbox=tuple(aoi.bounds),
                                       where=f"building IS NULL AND ({has})", columns=cols)
            if len(g):
                typ = classify_polygons(g, table, keys)
                for t, grp in g.groupby(typ):
                    items.setdefault(t, []).extend(grp.geometry.values)
            ln = pyogrio.read_dataframe(
                pbf, layer="lines", bbox=tuple(aoi.bounds),
                where=("highway IS NOT NULL OR railway IS NOT NULL OR waterway IS NOT NULL"
                       " OR other_tags LIKE '%\"aeroway\"=>%'"),
                columns=["highway", "railway", "waterway", "other_tags"])
            if len(ln):
                ln = ln[~ln["other_tags"].fillna("").str.contains(_TUNNEL)]
                tags = [_tags(t) for t in ln["other_tags"]]
                aero = pd.Series([t.get("aeroway") for t in tags], index=ln.index)
                for typ_name, col, widths, cap in (
                    ("road", ln["highway"], excl.ROAD_WIDTH_M, excl.MAX_WIDTH_M),
                    ("railway", ln["railway"], excl.RAIL_WIDTH_M, excl.MAX_WIDTH_M),
                    ("water", ln["waterway"], excl.WATERWAY_WIDTH_M, excl.MAX_WIDTH_M),
                    ("airfield", aero, excl.AIRFIELD_WIDTH_M, excl.MAX_AIRFIELD_WIDTH_M),
                ):
                    w = excl.class_widths(col.fillna("").tolist(), widths)
                    if (w > 0).any():
                        items.setdefault(typ_name, []).extend(
                            excl.buffer_lines(ln.geometry, w, tags=tags, cap=cap))
        layer = excl.typed_layer(items, self.name, clip=aoi.buffer(0.002))
        excl.save_cached(path, layer)
        return layer

    def exclusion_areas(self, aoi, *, cache_dir=None, workers: int = 4, verbose: bool = False, types=None):
        """Union of :meth:`exclusion_layer` (what the merge uses to veto worse footprints)."""
        return excl.union_of_layer(
            self.exclusion_layer(aoi, cache_dir=cache_dir, workers=workers, verbose=verbose, types=types))


register_source(OSMSource())
