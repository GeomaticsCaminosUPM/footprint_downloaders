"""OpenStreetMap buildings from Geofabrik PBF extracts (no Overpass API)."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

import geopandas as gpd
import numpy as np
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


_LEISURE = ("park", "pitch", "garden", "playground", "golf_course", "track", "common", "dog_park",
            "recreation_ground", "nature_reserve")  # fmt: skip
_LANDUSE = ("grass", "recreation_ground", "cemetery", "village_green", "meadow", "flowerbed",
            "basin", "reservoir", "greenfield", "orchard", "vineyard", "farmland")  # fmt: skip
_AMENITY = ("parking", "grave_yard", "parking_space", "fountain")
_NATURAL = ("water", "wetland", "bay", "beach", "sand", "bare_rock", "grassland", "scrub")
_TUNNEL = re.compile(r'"tunnel"=>"(?!no")')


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
                g["osm_n_floors"] = _tag(g["other_tags"], "building:levels")
                parts.append(g)
        if not parts:
            return empty()
        gdf = gpd.GeoDataFrame(
            __import__("pandas").concat(parts, ignore_index=True), crs=4326
        )
        gdf = gdf.drop_duplicates("id")
        return standardize(gdf, self.name)

    def exclusion_areas(self, aoi, *, cache_dir=None, workers: int = 4, verbose: bool = False):
        """Parks, pitches, grass, parking lots, water, wetland and roads/rail.

        Non-building polygons (leisure, landuse, amenity, natural tags) and highway/railway
        lines buffered by class (tunnels skipped), read locally from the cached PBF.
        """
        cache = Path(cache_dir) if cache_dir else _DEFAULT_CACHE
        path = excl.cache_path(cache, "osm", aoi)
        hit = excl.load_cached(path)
        if hit is not False:
            return hit
        q = lambda names: ", ".join(f"'{n}'" for n in names)  # noqa: E731
        where = (f"building IS NULL AND (leisure IN ({q(_LEISURE)}) OR landuse IN ({q(_LANDUSE)})"
                 f" OR amenity IN ({q(_AMENITY)}) OR \"natural\" IN ({q(_NATURAL)}))")
        polys = []
        for _ext_id, pbf in self._pbfs(aoi, cache, verbose):
            g = pyogrio.read_dataframe(pbf, layer="multipolygons", bbox=tuple(aoi.bounds),
                                       where=where, columns=["osm_id"])
            polys += list(g.geometry.values)
            ln = pyogrio.read_dataframe(
                pbf, layer="lines", bbox=tuple(aoi.bounds),
                where="highway IS NOT NULL OR railway IS NOT NULL",
                columns=["highway", "railway", "other_tags"])
            if len(ln):
                tags = ln["other_tags"].fillna("")
                ln = ln[~tags.str.contains(_TUNNEL)]
                cls = ln["highway"].fillna(ln["railway"])
                polys += excl.buffer_lines(ln.geometry, cls.tolist())
        geom = excl.union(polys, clip=aoi.buffer(0.002))
        excl.save_cached(path, geom)
        return geom


register_source(OSMSource())
