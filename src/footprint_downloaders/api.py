"""Main entry point."""

from __future__ import annotations

import warnings
from pathlib import Path

import geopandas as gpd
import pandas as pd
import shapely

from . import cadaster, gba, microsoft, osm, overture, vantor  # noqa: F401  (register sources)
from ._aoi import parse_aoi
from .base import get_source, list_sources
from .merge import merge_ranked, remove_overlaps, suspected_missing_mask
from .schema import empty, normalize_value_columns, standardize, unique_ids

#: Priority order of the built-in sources (cadaster first).
DEFAULT_ORDER = ["cadaster", "overture", "osm", "vantor", "gba", "microsoft"]


def load_user_footprints(
    footprints,
    column_map: dict[str, str] | None = None,
    id_column: str = "id",
    user_source: str = "user_survey",
):
    """Read and normalize a user footprint layer.

    Column names follow ``<source>_<quantity>``: ``survey_height`` / ``survey_n_floors`` come from a
    field survey, ``cadaster_height`` / ``cadaster_n_floors`` / ``cadaster_year`` from the cadaster,
    ``photo_height`` from photogrammetry or lidar, ``vantor_height`` from Vantor. Other columns are kept as
    they are (so they can be used in your own height priority lists).

    The building id is kept: the layer's ``id`` column (or the column named ``id_column``) becomes ``id``
    as a string. Missing ids are filled with ``user/<row>`` and repeated ids get a ``_2``, ``_3`` suffix, so
    ids are unique and your own ids stay recognisable.

    Args:
        footprints: Path or GeoDataFrame with polygons.
        column_map: Extra ``{old: new}`` column renames (see
            :func:`footprint_downloaders.schema.normalize_value_columns`).
        id_column: Column holding your building id when it is not called ``id`` (an existing ``id``
            column is then kept as ``id_original``).
        user_source: Value of ``geometry_source`` for your footprints. A ``geometry_source`` column (or the
            legacy name ``source``) in your layer is kept as it is; ``user_source`` only fills the blank
            cells and the layers that have no such column.

    Returns:
        GeoDataFrame in EPSG:4326 with ``id, geometry_source``, normalized
        height/year columns and all other user columns kept.
    """
    gdf = gpd.read_file(footprints) if not isinstance(footprints, gpd.GeoDataFrame) else footprints
    gdf = normalize_value_columns(gdf, column_map)
    if id_column != "id":
        if id_column not in gdf:
            raise ValueError(f"id_column {id_column!r} not found; columns: {list(gdf.columns)}")
        if "id" in gdf:
            gdf = gdf.rename(columns={"id": "id_original"})
        gdf = gdf.assign(id=gdf[id_column])
    ids = gdf["id"] if "id" in gdf else pd.Series([None] * len(gdf), index=gdf.index)
    blank = ids.isna() | ids.astype(str).str.strip().isin(["", "nan", "None", "<NA>"])
    gdf = gdf.assign(id=[f"user/{i}" if b else str(v) for i, (v, b) in enumerate(zip(ids, blank))])
    gdf["id"] = unique_ids(gdf["id"]).to_numpy()
    return standardize(gdf, user_source, keep_extra=True, keep_source=True)


def download_footprints(
    aoi,
    sources: str | list[str] | None = None,
    user_footprints=None,
    *,
    vantor=None,
    fill_gaps: bool | str = "auto",
    user_column_map: dict[str, str] | None = None,
    user_id_column: str = "id",
    user_source: str = "user_survey",
    clip: bool = False,
    min_area_m2: float = 1.0,
    overlap_threshold: float = 0.005,
    use_exclusions: bool = True,
    exclusion_overlap: float = 0.5,
    cache_dir: str | Path | None = None,
    workers: int = 4,
    verbose: bool = True,
) -> gpd.GeoDataFrame:
    """Build a non-overlapping footprint layer from user data and/or sources.

    Priority: user footprints, then ``sources`` in order (default: cadaster,
    overture, osm, vantor if provided, gba, microsoft). Footprints never
    overlap. Lower-ranked footprints matching a better one (IoU > 0.5) donate
    their height columns to it; they are added as new footprints only where
    they do not overlap accepted ones.

    Args:
        aoi: Shapely geometry (EPSG:4326), GeoDataFrame (any CRS), bbox
            ``(minx, miny, maxx, maxy)`` in EPSG:4326, or vector file path.
        sources: Source name or list in priority order; ``None`` = defaults.
            Use ``[]`` with ``user_footprints`` to only normalize user data.
        user_footprints: Path or GeoDataFrame ranking above every source.
        vantor: Vantor file/GeoDataFrame (height column ``vantor_height``);
            enables the ``vantor`` source.
        fill_gaps: ``True`` adds lower-ranked footprints wherever free;
            ``False`` only completes heights of existing ones; ``'auto'``
            behaves as True without user footprints, and with them only adds
            footprints in grid cells where downloaded sources show clearly more
            buildings than the user layer (suspected missing).
        user_column_map: Extra ``{old: new}`` renames for user columns.
        user_id_column: Column of your layer holding the building id when it is not called ``id``.
        user_source: ``geometry_source`` of your footprints when your layer has no ``geometry_source`` /
            ``source`` column naming it (default ``"user_survey"``). A layer passed as ``vantor=`` is ``vantor``.
        clip: Clip footprints to the AOI instead of keeping those intersecting.
        min_area_m2: Drop footprints smaller than this (approximate, m2).
        overlap_threshold: Overlap fraction above which a lower-ranked
            footprint counts as a duplicate.
        use_exclusions: Let better sources veto worse footprints: a footprint of a worse
            source is dropped when more than ``exclusion_overlap`` of its area lies in
            land that a better source maps as non-building (park, parking lot, pitch,
            water, road...). A failing source is skipped with a warning.
        exclusion_overlap: Fraction of a footprint inside such areas that vetoes it.
        cache_dir: Optional directory to cache raw downloads.
        workers: Max parallel connections (kept low to be polite).
        verbose: Print per-source progress.

    Returns:
        GeoDataFrame in EPSG:4326 with ``id, geometry_source``, the per-source value
        columns present (``photo_height``, ``cadaster_height``,
        ``cadaster_n_floors``, ``cadaster_year``, ``survey_*``,
        ``overture_height``, ``osm_height``, ``vantor_height``, ``gba_height``,
        ``microsoft_height``...), any other user columns, and ``geometry``.
    """
    geom = parse_aoi(aoi)
    if vantor is not None:
        get_source("vantor").set_data(vantor)
    if sources is None:
        names = [n for n in DEFAULT_ORDER if n != "vantor" or vantor is not None]
    else:
        names = [sources] if isinstance(sources, str) else list(sources)
    user = None
    if user_footprints is not None:
        user = load_user_footprints(user_footprints, user_column_map, user_id_column, user_source)
        user = user[user.intersects(geom)]
        if verbose:
            print(f"[footprint_downloaders] user: {len(user)} footprints")
    parts, blocked, mapped = [], [], []  # mapped: non-building areas of the better sources
    if user is not None and len(user):
        parts.append(user)
        blocked.append(None)
    for name in names:
        src = get_source(name)
        veto = shapely.union_all(mapped) if mapped else None
        try:
            part = src.fetch(geom, cache_dir=cache_dir, workers=workers, verbose=verbose)
        except Exception as exc:  # noqa: BLE001  (one source failing must not kill the others)
            warnings.warn(f"Source {name!r} failed: {exc}", stacklevel=2)
            continue
        if len(part):
            part = part[part.intersects(geom)]
        if verbose:
            print(f"[footprint_downloaders] {name}: {len(part)} footprints")
        if len(part):
            parts.append(part)
            blocked.append(veto)
        if use_exclusions:
            try:
                area = src.exclusion_areas(geom, cache_dir=cache_dir, workers=workers, verbose=verbose)
            except Exception as exc:  # noqa: BLE001  (exclusions are optional)
                warnings.warn(f"Exclusion areas of {name!r} failed: {exc}", stacklevel=2)
                area = None
            if area is not None and not area.is_empty:
                mapped.append(area)
                if verbose:
                    print(f"[footprint_downloaders] {name}: non-building areas mapped")
    fill, add_mask = fill_gaps is not False, None
    has_user = user is not None and len(user)
    if not use_exclusions:
        blocked = None
    if has_user and fill_gaps == "auto" and len(parts) > 1:
        add_mask = suspected_missing_mask(
            user, merge_ranked(parts[1:], overlap_threshold, blocked=blocked and blocked[1:],
                               exclusion_overlap=exclusion_overlap))
    if not parts:
        return empty()
    gdf = merge_ranked(parts, overlap_threshold, add_mask=add_mask, fill=fill, blocked=blocked,
                       exclusion_overlap=exclusion_overlap)
    if min_area_m2 > 0:
        utm = gdf.estimate_utm_crs()
        gdf = gdf[gdf.geometry.to_crs(utm).area >= min_area_m2]
    if clip:
        gdf = gdf.copy()
        gdf["geometry"] = gdf.geometry.intersection(geom)
        gdf = gdf[~gdf.is_empty]
    gdf = gdf.reset_index(drop=True)
    gdf["id"] = unique_ids(gdf["id"]).to_numpy()  # your ids stay; a clash with a downloaded id gets a suffix
    gdf.attrs["source_counts"] = gdf["geometry_source"].value_counts().to_dict()
    return gdf


def footprints_cover(gdf: gpd.GeoDataFrame, aoi) -> bool:
    """True if ``gdf`` is non-empty and intersects the AOI."""
    return len(gdf) > 0 and shapely.intersects(
        shapely.union_all(gdf.geometry.values), parse_aoi(aoi)
    )
