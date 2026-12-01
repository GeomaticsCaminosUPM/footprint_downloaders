"""Microsoft Global ML Building Footprints (quadkey-partitioned GeoJSONL)."""

from __future__ import annotations

import gzip
import io
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import geopandas as gpd
import pandas as pd
import requests
import shapely
from shapely.geometry.base import BaseGeometry

from .base import Source, register_source
from .schema import empty, standardize

_LINKS = (
    "https://minedbuildings.z5.web.core.windows.net/global-buildings/dataset-links.csv"
)
_LEVEL = 9  # quadkey level used by the dataset


def _quadkeys(bounds: tuple, aoi: BaseGeometry, level: int = _LEVEL) -> set[str]:
    """Quadkeys of tiles at ``level`` intersecting the AOI."""
    import math

    def tile(lon, lat):
        n = 2**level
        x = int((lon + 180) / 360 * n)
        lat_r = math.radians(max(min(lat, 85.05), -85.05))
        y = int((1 - math.asinh(math.tan(lat_r)) / math.pi) / 2 * n)
        return min(max(x, 0), n - 1), min(max(y, 0), n - 1)

    def key(x, y):
        return "".join(
            str(((y >> i) & 1) * 2 + ((x >> i) & 1)) for i in range(level - 1, -1, -1)
        )

    def tile_box(x, y):
        n = 2**level
        lon0, lon1 = x / n * 360 - 180, (x + 1) / n * 360 - 180
        lat = lambda yy: math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * yy / n))))
        return shapely.box(lon0, lat(y + 1), lon1, lat(y))

    x0, y1 = tile(bounds[0], bounds[1])
    x1, y0 = tile(bounds[2], bounds[3])
    return {
        key(x, y)
        for x in range(x0, x1 + 1)
        for y in range(y0, y1 + 1)
        if tile_box(x, y).intersects(aoi)
    }


class MicrosoftSource(Source):
    """Microsoft ML building footprints (global coverage, no tags besides height)."""

    name = "microsoft"
    quality = 40

    def fetch(
        self,
        aoi: BaseGeometry,
        *,
        cache_dir=None,
        workers: int = 4,
        verbose: bool = False,
    ) -> gpd.GeoDataFrame:
        links = pd.read_csv(_LINKS, dtype={"QuadKey": str})
        keys = _quadkeys(aoi.bounds, aoi)
        urls = links.loc[links["QuadKey"].isin(keys), "Url"].tolist()
        if not urls:
            return empty()
        cache = (
            Path(cache_dir)
            if cache_dir
            else Path.home() / ".cache" / "footprint_downloaders"
        ) / "microsoft"
        cache.mkdir(parents=True, exist_ok=True)
        bbox = shapely.box(*aoi.bounds)

        def load(url: str) -> gpd.GeoDataFrame:
            f = cache / url.split("/quadkey=")[1].replace("/", "_") if cache else None
            if f is not None and f.exists():
                raw = f.read_bytes()
            else:
                r = requests.get(url, timeout=300)
                r.raise_for_status()
                raw = r.content
                if f is not None:
                    f.write_bytes(raw)
            feats = [
                json.loads(line)
                for line in io.TextIOWrapper(
                    io.BytesIO(gzip.decompress(raw)), encoding="utf-8"
                )
                if line.strip()
            ]
            if not feats:
                return empty()
            geoms = shapely.from_geojson([json.dumps(x["geometry"]) for x in feats])
            keep = shapely.intersects(geoms, bbox)
            h = [x.get("properties", {}).get("height", -1) for x in feats]
            g = gpd.GeoDataFrame(
                {"microsoft_height": [v if v and v > 0 else None for v in h]},
                geometry=geoms,
                crs=4326,
            )
            return g[keep]

        with ThreadPoolExecutor(min(workers, len(urls))) as ex:
            parts = [p for p in ex.map(load, urls) if len(p)]
        if not parts:
            return empty()
        gdf = pd.concat(parts, ignore_index=True)
        gdf = gpd.GeoDataFrame(gdf, geometry="geometry", crs=4326)
        gdf["id"] = [f"microsoft/{i}" for i in range(len(gdf))]
        return standardize(gdf, self.name)


register_source(MicrosoftSource())
