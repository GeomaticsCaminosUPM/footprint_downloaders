"""GlobalBuildingAtlas LoD1 polygons with heights (5x5 degree GeoParquet tiles).

Tiles are read through DuckDB with an AOI bbox filter and the clipped result is
cached per tile and bbox, so each AOI hits the server at most once. The tile
URL template is configurable because the hosting layout may change
(``GBA_TILE_URL`` environment variable or ``GBASource(url_template=...)``).
Dataset licence: CC BY-NC 4.0.
"""

from __future__ import annotations

import hashlib
import math
import os
import warnings
from pathlib import Path

import geopandas as gpd
import pandas as pd
import shapely
from shapely.geometry.base import BaseGeometry

from .base import Source, register_source
from .schema import empty, standardize

DEFAULT_URL = (
    "https://data.source.coop/tge-labs/globalbuildingatlas-lod1/{tile}.parquet"
)
_CACHE = Path.home() / ".cache" / "footprint_downloaders"


def tile_name(lon_min: int, lat_max: int) -> str:
    """Name of the 5x5 degree tile with NW corner ``(lon_min, lat_max)``."""

    def lon(v):
        return f"{'e' if v >= 0 else 'w'}{abs(v):03d}"

    def lat(v):
        return f"{'n' if v >= 0 else 's'}{abs(v):02d}"

    return f"{lon(lon_min)}_{lat(lat_max)}_{lon(lon_min + 5)}_{lat(lat_max - 5)}"


def tiles_for_bounds(minx: float, miny: float, maxx: float, maxy: float) -> list[str]:
    """Names of the 5x5 degree tiles intersecting a bbox."""
    lons = range(math.floor(minx / 5) * 5, math.floor(maxx / 5) * 5 + 1, 5)
    lats = range(math.floor(miny / 5) * 5 + 5, max(math.ceil(maxy / 5), math.floor(miny / 5) + 1) * 5 + 1, 5)
    return sorted(tile_name(lo, la) for lo in lons for la in lats)


class GBASource(Source):
    """GlobalBuildingAtlas LoD1 buildings (polygon + ``gba_height``)."""

    name = "gba"
    quality = 50

    def __init__(self, url_template: str | None = None):
        self.url_template = url_template

    def _read_tile(self, url: str, bounds, cache: Path) -> gpd.GeoDataFrame:
        import duckdb

        key = hashlib.md5(f"{url}{bounds}".encode()).hexdigest()[:16]
        f = cache / "gba" / f"{key}.parquet"
        if f.exists():
            return gpd.read_parquet(f)
        minx, miny, maxx, maxy = bounds
        con = duckdb.connect()
        try:
            con.execute("INSTALL httpfs; LOAD httpfs; INSTALL spatial; LOAD spatial")
            env = f"ST_MakeEnvelope({minx}, {miny}, {maxx}, {maxy})"
            q = (
                "SELECT height AS gba_height, {geom} AS wkb FROM read_parquet('{u}') "
                "WHERE ST_Intersects(geometry, {env})"
            )
            try:
                df = con.sql(q.format(geom="ST_AsWKB(geometry)", u=url, env=env)).df()
            except duckdb.Error:  # geometry stored as plain WKB blob
                q = q.replace("ST_Intersects(geometry,", "ST_Intersects(ST_GeomFromWKB(geometry),")
                df = con.sql(q.format(geom="geometry", u=url, env=env)).df()
        finally:
            con.close()
        geoms = shapely.from_wkb(df.pop("wkb").map(bytes).values) if len(df) else []
        gdf = gpd.GeoDataFrame(df, geometry=geoms, crs=4326)
        f.parent.mkdir(parents=True, exist_ok=True)
        gdf.to_parquet(f)
        return gdf

    def fetch(
        self, aoi: BaseGeometry, *, cache_dir=None, workers: int = 4, verbose: bool = False
    ) -> gpd.GeoDataFrame:
        template = self.url_template or os.environ.get("GBA_TILE_URL", DEFAULT_URL)
        cache = Path(cache_dir) if cache_dir else _CACHE
        parts = []
        for tile in tiles_for_bounds(*aoi.bounds):  # sequential: be polite
            try:
                parts.append(
                    self._read_tile(template.format(tile=tile), aoi.bounds, cache)
                )
            except Exception as exc:  # noqa: BLE001  (missing/ocean tiles)
                if verbose:
                    warnings.warn(f"GBA tile {tile} unavailable: {exc}", stacklevel=2)
        parts = [p for p in parts if len(p)]
        if not parts:
            return empty()
        gdf = gpd.GeoDataFrame(pd.concat(parts, ignore_index=True), crs=4326)
        gdf["gba_height"] = gdf["gba_height"].where(gdf["gba_height"] > 0)
        gdf["id"] = [f"gba/{i}" for i in range(len(gdf))]
        return standardize(gdf, self.name)


register_source(GBASource())
