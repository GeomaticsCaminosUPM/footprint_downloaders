"""Overture Maps buildings via DuckDB over the public GeoParquet on S3."""

from __future__ import annotations

import json
from pathlib import Path

import geopandas as gpd
import requests
import shapely
from shapely.geometry.base import BaseGeometry

from .base import Source, register_source
from . import exclusions as excl
from .schema import empty, standardize

_STAC = "https://stac.overturemaps.org/catalog.json"
_S3 = "s3://overturemaps-us-west-2/release/{release}/theme={theme}/type={type}/*"
_release_cache: str | None = None


def latest_release() -> str:
    """Most recent Overture release id (from the public STAC catalog)."""
    global _release_cache
    if _release_cache is None:
        links = requests.get(_STAC, timeout=30).json()["links"]
        _release_cache = max(
            l["href"].split("/")[-2] for l in links if l["rel"] == "child"
        )
    return _release_cache


_CACHE = Path.home() / ".cache" / "footprint_downloaders"


def _file_index(con, release: str, cache: Path, theme: str = "buildings", type_: str = "building"):
    """Per-file bbox of a release, built once from parquet footers and cached.

    Querying every file's footer costs ~2 minutes; with this index only the
    files overlapping the AOI are opened afterwards.
    """
    tag = "" if theme == "buildings" else f"{theme}_{type_}_"
    path = cache / f"overture_{release}_{tag}files.json"
    if path.exists():
        return json.loads(path.read_text())
    rows = con.execute(
        f"""
        SELECT file_name, path_in_schema, min(stats_min::DOUBLE), max(stats_max::DOUBLE)
        FROM parquet_metadata('{_S3.format(release=release, theme=theme, type=type_)}')
        WHERE path_in_schema IN ('bbox, xmin','bbox, ymin','bbox, xmax','bbox, ymax')
        GROUP BY file_name, path_in_schema
        """
    ).fetchall()
    files: dict[str, dict] = {}
    for name, col, lo, hi in rows:
        d = files.setdefault(name, {"file": name})
        d[col.split(", ")[1]] = lo if col.endswith(("xmin", "ymin")) else hi
    index = list(files.values())
    cache.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(index))
    return index


def _connect(workers: int):
    """DuckDB connection with S3 + spatial ready (quiet progress bar)."""
    import duckdb

    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs; INSTALL spatial; SET s3_region='us-west-2'")
    try:
        con.execute("SET enable_progress_bar=false")
    except duckdb.Error:  # Jupyter without ipywidgets cannot change this setting
        pass
    con.execute(f"SET threads TO {max(int(workers), 1)}")
    con.execute("LOAD spatial")
    return con


def _query(con, release, cache, theme, type_, select, where, bounds):
    """Run ``select ... where`` over the files of a theme/type overlapping ``bounds``."""
    minx, miny, maxx, maxy = bounds
    files = [
        f["file"]
        for f in _file_index(con, release, cache, theme, type_)
        if f["xmin"] <= maxx and f["xmax"] >= minx and f["ymin"] <= maxy and f["ymax"] >= miny
    ]
    if not files:
        return None
    rel = con.sql(f"""
        SELECT {select} FROM read_parquet({files!r})
        WHERE bbox.xmin <= {maxx} AND bbox.xmax >= {minx}
          AND bbox.ymin <= {maxy} AND bbox.ymax >= {miny} AND ({where})
    """)
    return (rel.to_arrow_table() if hasattr(rel, "to_arrow_table") else rel.arrow()).to_pandas()


class OvertureSource(Source):
    """Overture Maps buildings (best quality; merges OSM, Microsoft, Google, LiDAR...).

    Uses DuckDB with bbox pushdown on the GeoParquet files, so only the
    row groups touching the AOI are read.
    """

    name = "overture"
    quality = 100

    def __init__(self, release: str | None = None):
        self.release = release

    def fetch(
        self,
        aoi: BaseGeometry,
        *,
        cache_dir=None,
        workers: int = 4,
        verbose: bool = False,
    ) -> gpd.GeoDataFrame:
        minx, miny, maxx, maxy = aoi.bounds
        release = self.release or latest_release()
        con = _connect(workers)
        files = [
            f["file"]
            for f in _file_index(con, release, Path(cache_dir) if cache_dir else _CACHE)
            if f["xmin"] <= maxx
            and f["xmax"] >= minx
            and f["ymin"] <= maxy
            and f["ymax"] >= miny
        ]
        if not files:
            return empty()
        query = f"""
            SELECT id, height AS overture_height, num_floors AS overture_nFloors, ST_AsWKB(geometry) AS wkb
            FROM read_parquet({files!r})
            WHERE bbox.xmin <= {maxx} AND bbox.xmax >= {minx}
              AND bbox.ymin <= {maxy} AND bbox.ymax >= {miny}
        """
        try:
            rel = con.sql(query)
            table = rel.to_arrow_table() if hasattr(rel, "to_arrow_table") else rel.arrow()
            df = table.to_pandas()
        finally:
            con.close()
        if df.empty:
            return empty()
        geoms = shapely.from_wkb(df.pop("wkb").map(bytes).values)
        gdf = gpd.GeoDataFrame(df, geometry=geoms, crs=4326)
        gdf["id"] = "overture/" + gdf["id"].astype(str)
        return standardize(gdf, self.name)

    def exclusion_layer(self, aoi, *, cache_dir=None, workers: int = 4, verbose: bool = False, types=None):
        """Typed non-building areas: parks, grass, pitches, parking, plazas, water, wetland, runways, roads, rail.

        Read from the Overture ``base`` (land_use, land, water, infrastructure) and ``transportation``
        (segments, buffered to a corridor by class; tunnels skipped) themes with the same bbox pushdown
        as the buildings. Classes are mapped with
        :data:`footprint_downloaders.exclusions.OVERTURE_EXCLUSION_TYPES` (``types`` extends it).
        The result is cached per AOI.

        Returns:
            GeoDataFrame ``exclusionType, exclusionSource, geometry`` (one row per type).
        """
        cache = Path(cache_dir) if cache_dir else _CACHE
        release = self.release or latest_release()
        path = excl.cache_path(cache, f"overture_{release}", aoi, excl.types_key(types))
        hit = excl.load_cached(path)
        if hit is not False:
            return hit
        table = excl.merged_types(excl.OVERTURE_EXCLUSION_TYPES, types)
        con = _connect(workers)
        items: dict[str, list] = {}
        bounds = aoi.bounds
        poly = "ST_GeometryType(geometry) IN ('POLYGON','MULTIPOLYGON')"
        try:
            for type_ in ("land_use", "land", "water", "infrastructure"):
                df = _query(con, release, cache, "base", type_,
                            "coalesce(class, 'unknown') AS cls, ST_AsWKB(geometry) AS wkb", poly, bounds)
                if df is None or df.empty:
                    continue
                typ = df["cls"].map(lambda c, type_=type_: excl.resolve_type(table, type_, c))
                geoms = shapely.from_wkb(df["wkb"].map(bytes).values)
                for t in typ.dropna().unique():
                    items.setdefault(t, []).extend(geoms[(typ == t).to_numpy()])
            tunnel = "coalesce(CAST(road_flags AS VARCHAR) LIKE '%is_tunnel%', false)"  # no lambda: works on every DuckDB
            seg = _query(con, release, cache, "transportation", "segment",
                         "subtype, coalesce(class, 'unknown') AS cls, ST_AsWKB(geometry) AS wkb",
                         f"subtype IN ('road','rail') AND class IS DISTINCT FROM 'subway' AND NOT {tunnel}",
                         bounds)
        finally:
            con.close()
        if seg is not None and len(seg):
            lines = gpd.GeoSeries(shapely.from_wkb(seg["wkb"].map(bytes).values), crs=4326)
            for sub, typ_name, widths in (("road", "road", excl.ROAD_WIDTH_M), ("rail", "railway", excl.RAIL_WIDTH_M)):
                sel = (seg["subtype"] == sub).to_numpy()
                w = excl.class_widths(seg.loc[sel, "cls"].tolist(), widths)
                if (w > 0).any():
                    items.setdefault(typ_name, []).extend(excl.buffer_lines(lines[sel], w))
        layer = excl.typed_layer(items, self.name, clip=aoi.buffer(0.002))
        excl.save_cached(path, layer)
        return layer

    def exclusion_areas(self, aoi, *, cache_dir=None, workers: int = 4, verbose: bool = False, types=None):
        """Union of :meth:`exclusion_layer` (what the merge uses to veto worse footprints)."""
        return excl.union_of_layer(
            self.exclusion_layer(aoi, cache_dir=cache_dir, workers=workers, verbose=verbose, types=types))


register_source(OvertureSource())
