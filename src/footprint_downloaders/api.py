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
from .exclusions import union_of_layer
from .schema import BASE_COLUMNS, empty, normalize_value_columns, standardize, unique_ids

#: Priority order of the built-in sources (cadaster first).
DEFAULT_ORDER = ["cadaster", "overture", "osm", "vantor", "gba", "microsoft"]


def _exclusion_layer(src, geom, exclusion_types, cache_dir, workers, verbose):
    """Typed exclusion areas of one source, or ``None`` (a failure only warns)."""
    kw = {"types": exclusion_types[src.name]} if exclusion_types and exclusion_types.get(src.name) else {}
    try:
        return src.exclusion_layer(geom, cache_dir=cache_dir, workers=workers, verbose=verbose, **kw)
    except Exception as exc:  # noqa: BLE001  (exclusions are optional)
        warnings.warn(f"Exclusion areas of {src.name!r} failed: {exc}", stacklevel=3)
        return None


def _exclusion_union(src, geom, exclusion_types, cache_dir, workers, verbose):
    return union_of_layer(_exclusion_layer(src, geom, exclusion_types, cache_dir, workers, verbose))


def exclusion_areas(
    aoi,
    sources: str | list[str] | None = None,
    *,
    exclusion_types: dict[str, dict[str, str | None]] | None = None,
    cache_dir: str | Path | None = None,
    workers: int = 4,
    verbose: bool = False,
) -> gpd.GeoDataFrame:
    """Typed non-building areas that sources map inside the AOI (what vetoes worse footprints).

    Args:
        aoi: Same forms as :func:`download_footprints`.
        sources: Sources to ask (default: those of :data:`DEFAULT_ORDER` that map such areas).
        exclusion_types: Per-source extension of the tag-to-type tables (see :func:`download_footprints`).
        cache_dir: Download/cache directory (results are cached per AOI).
        workers: Max parallel connections.
        verbose: Print progress.

    Returns:
        GeoDataFrame (EPSG:4326) with ``exclusionType`` (``water``, ``park``, ``parking``, ``road``,
        ``railway``, ``airfield``... see :data:`footprint_downloaders.exclusions.EXCLUSION_COLORS`),
        ``exclusionSource`` and one multipolygon per source and type. Empty when no source maps any.
    """
    geom = parse_aoi(aoi)
    names = ([n for n in DEFAULT_ORDER if n != "vantor"] if sources is None
             else [sources] if isinstance(sources, str) else list(sources))
    layers = []
    for name in names:
        layer = _exclusion_layer(get_source(name), geom, exclusion_types, cache_dir, workers, verbose)
        if layer is not None and len(layer):
            layers.append(layer)
    if not layers:
        return gpd.GeoDataFrame({"exclusionType": [], "exclusionSource": []}, geometry=[], crs=4326)
    return gpd.GeoDataFrame(pd.concat(layers, ignore_index=True), geometry="geometry", crs=4326)


def load_user_footprints(
    footprints,
    column_map: dict[str, str] | None = None,
    id_column: str = "id",
    user_source: str = "user_survey",
):
    """Read and normalize a user footprint layer.

    The building id is kept: the layer's ``id`` column (or the column named ``id_column``) becomes ``id``
    as a string. Missing ids are filled with ``user/<row>`` and repeated ids get a ``_2``, ``_3`` suffix, so
    ids are unique and your own ids stay recognisable. All other columns are kept as they are; legacy
    column names are renamed with a warning (``cadastre_*`` to ``cadaster_*``, ``geometry_source`` to
    ``geometrySource``...).

    Args:
        footprints: Path or GeoDataFrame with polygons.
        column_map: Extra ``{old: new}`` column renames (see
            :func:`footprint_downloaders.schema.normalize_value_columns`).
        id_column: Column holding your building id when it is not called ``id`` (an existing ``id``
            column is then kept as ``id_original``).
        user_source: Value of ``geometrySource`` for your footprints. A ``geometrySource`` column (or the
            legacy names ``geometry_source`` / ``source``) in your layer is kept as it is; ``user_source``
            only fills the blank cells and the layers that have no such column.

    Returns:
        GeoDataFrame in EPSG:4326 with ``id, geometrySource``, your other columns and ``geometry``.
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
    attributes: bool = False,
    clip: bool = False,
    min_area_m2: float = 1.0,
    overlap_threshold: float = 0.005,
    use_exclusions: bool = True,
    exclusion_overlap: float = 0.5,
    exclusion_types: dict[str, dict[str, str | None]] | None = None,
    cache_dir: str | Path | None = None,
    workers: int = 4,
    verbose: bool = True,
) -> gpd.GeoDataFrame:
    """Build a non-overlapping footprint layer from your own footprints and/or downloaded sources.

    **Priority** (best first): your footprints, then ``sources`` in the order given. The default order of
    the built-in sources is ``cadaster`` (plug-in), ``overture``, ``osm``, ``vantor`` (only if you pass
    ``vantor=``), ``gba``, ``microsoft`` (:data:`DEFAULT_ORDER`); change it with ``sources=[...]``.
    Footprints never overlap: a worse footprint that overlaps an accepted one is deleted whole, never cropped.

    **Your own footprints** (``user_footprints``) are used on their own by default: no source is downloaded
    unless you pass ``sources=[...]``. With ``sources`` the downloads complete your layer according to
    ``fill_gaps``:

    - ``fill_gaps="auto"`` (default): without your footprints it behaves like ``True``; with them it adds
      downloaded footprints only in 250 m grid cells where the sources show clearly more buildings than
      your layer (suspected missing).
    - ``fill_gaps=True``: adds lower-ranked footprints wherever they do not overlap accepted ones.
    - ``fill_gaps=False``: only the best layer is kept (yours, or the first source); the others add nothing.

    Better sources can also **veto** worse footprints: a footprint is dropped when more than
    ``exclusion_overlap`` of its area lies in land a better source maps as non-building (park, parking,
    pitch, water, road, railway...). See :func:`exclusion_areas` for the typed areas.

    Args:
        aoi: Shapely geometry (EPSG:4326), GeoDataFrame (any CRS), bbox
            ``(minx, miny, maxx, maxy)`` in EPSG:4326, or vector file path.
        sources: Source name or list in priority order. ``None`` = :data:`DEFAULT_ORDER` without
            ``user_footprints`` and no download with them (except a ``vantor`` file you pass). ``[]`` never downloads.
        user_footprints: Path or GeoDataFrame ranking above every source.
        vantor: Vantor footprints file/GeoDataFrame you provide; enables the ``vantor`` source.
        fill_gaps: ``"auto"``, ``True`` or ``False``, see the table above.
        user_column_map: Extra ``{old: new}`` renames for your columns.
        user_id_column: Column of your layer holding the building id when it is not called ``id``.
        user_source: ``geometrySource`` of your footprints when your layer has no ``geometrySource`` /
            ``source`` column naming it (default ``"user_survey"``). A layer passed as ``vantor=`` is ``vantor``.
        attributes: Also return the raw attribute columns the sources bring (``<source>_height``,
            ``<source>_nFloors``) and let lower-ranked footprints donate them to matching better ones.
            Default ``False``: the result has ``id``, ``geometrySource``, your own columns and ``geometry``.
            Other packages of the project call it with ``attributes=True``.
        clip: Clip footprints to the AOI instead of keeping those intersecting.
        min_area_m2: Drop footprints smaller than this (approximate, m2).
        overlap_threshold: Overlap fraction above which a lower-ranked footprint counts as a duplicate.
        use_exclusions: Let better sources veto worse footprints (see above). A failing source is
            skipped with a warning.
        exclusion_overlap: Fraction of a footprint inside such areas that vetoes it.
        exclusion_types: Extend or switch off the tag-to-type tables, per source:
            ``{"osm": {"landuse=military": "military", "leisure=park": None}, "overture": {...}}``
            (keys ``"key=value"`` or ``"key=*"``; ``None`` removes a default). See
            :data:`footprint_downloaders.exclusions.OSM_EXCLUSION_TYPES`.
        cache_dir: Optional directory to cache raw downloads.
        workers: Max parallel connections (kept low to be polite).
        verbose: Print per-source progress.

    Returns:
        GeoDataFrame in EPSG:4326 with ``id``, ``geometrySource``, your other columns (and the source
        attribute columns with ``attributes=True``) and ``geometry``.
    """
    geom = parse_aoi(aoi)
    if vantor is not None:
        get_source("vantor").set_data(vantor)
    if sources is None:
        if user_footprints is not None:  # your footprints are used on their own (plus a vantor file you pass)
            names = ["vantor"] if vantor is not None else []
        else:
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
            if not attributes:
                part = part[BASE_COLUMNS]
        if verbose:
            print(f"[footprint_downloaders] {name}: {len(part)} footprints")
        if len(part):
            parts.append(part)
            blocked.append(veto)
        if use_exclusions:
            area = _exclusion_union(src, geom, exclusion_types, cache_dir, workers, verbose)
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
    gdf.attrs["source_counts"] = gdf["geometrySource"].value_counts().to_dict()
    return gdf


def footprints_cover(gdf: gpd.GeoDataFrame, aoi) -> bool:
    """True if ``gdf`` is non-empty and intersects the AOI."""
    return len(gdf) > 0 and shapely.intersects(
        shapely.union_all(gdf.geometry.values), parse_aoi(aoi)
    )
