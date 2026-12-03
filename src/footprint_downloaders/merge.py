"""Merge ranked footprint sets: no overlaps, gap filling and height transfer."""

from __future__ import annotations

from typing import Callable

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

from .exclusions import fraction_inside
from .schema import BASE_COLUMNS, value_columns


def _pairs(geoms):
    return shapely.STRtree(geoms)


def remove_overlaps(gdf: gpd.GeoDataFrame, tolerance: float = 0.005) -> gpd.GeoDataFrame:
    """Make footprints of one layer mutually disjoint by deleting, never cropping.

    Earlier rows win. A later footprint is deleted when its overlap with a kept earlier one
    exceeds ``tolerance`` of either footprint's area (touching edges and slivers are ignored).
    """
    if len(gdf) < 2:
        return gdf
    geoms = np.array(gdf.geometry.values, dtype=object)
    area = np.maximum(shapely.area(geoms), 1e-30)
    tree = shapely.STRtree(geoms)
    drop = np.zeros(len(geoms), bool)
    for j in range(len(geoms)):
        for i in tree.query(geoms[j], predicate="intersects"):
            if i >= j or drop[i]:
                continue
            inter = shapely.area(shapely.intersection(geoms[j], geoms[i]))
            if inter / area[j] > tolerance or inter / area[i] > tolerance:
                drop[j] = True
                break
    return gdf[~drop].reset_index(drop=True)


def _largest_polygons(g):
    """Keep only polygonal parts; None if nothing is left."""
    if g is None or shapely.is_empty(g):
        return None
    parts = [p for p in shapely.get_parts(g) if p.geom_type == "Polygon" and not p.is_empty]
    if not parts:
        return None
    return parts[0] if len(parts) == 1 else shapely.MultiPolygon(parts)


def drop_covered(
    cand: gpd.GeoDataFrame, accepted: gpd.GeoDataFrame, threshold: float = 0.005
) -> gpd.GeoDataFrame:
    """Drop candidates overlapping accepted footprints by more than ``threshold``
    of their own area or of the accepted footprint's area."""
    if cand.empty or accepted.empty:
        return cand
    a_geoms = accepted.geometry.values
    c_geoms = cand.geometry.values
    tree = shapely.STRtree(a_geoms)
    ci, ai = tree.query(c_geoms, predicate="intersects")
    if len(ci) == 0:
        return cand
    inter = shapely.area(shapely.intersection(c_geoms[ci], a_geoms[ai]))
    c_area = np.maximum(shapely.area(c_geoms[ci]), 1e-30)
    a_area = np.maximum(shapely.area(a_geoms[ai]), 1e-30)
    dup = (inter / c_area > threshold) | (inter / a_area > threshold)
    drop = np.zeros(len(cand), bool)
    drop[np.unique(ci[dup])] = True
    return cand[~drop]


def transfer_values(
    accepted: gpd.GeoDataFrame, cand: gpd.GeoDataFrame, iou: float = 0.5
) -> gpd.GeoDataFrame:
    """Copy value columns (heights...) of matching candidates onto accepted rows.

    A candidate matches an accepted footprint when their IoU exceeds ``iou``.
    Only missing (NaN) values of the accepted footprint are filled, and new
    columns are created when needed. Geometry and ``geometry_source`` are untouched.
    """
    cols = value_columns(cand)
    if accepted.empty or cand.empty or not cols:
        return accepted
    a_geoms, c_geoms = accepted.geometry.values, cand.geometry.values
    ci, ai = shapely.STRtree(a_geoms).query(c_geoms, predicate="intersects")
    if len(ci) == 0:
        return accepted
    inter = shapely.area(shapely.intersection(c_geoms[ci], a_geoms[ai]))
    union = shapely.area(c_geoms[ci]) + shapely.area(a_geoms[ai]) - inter
    ok = inter / np.maximum(union, 1e-30) > iou
    ci, ai, score = ci[ok], ai[ok], (inter / np.maximum(union, 1e-30))[ok]
    if len(ci) == 0:
        return accepted
    order = np.argsort(-score)  # best matches first
    ci, ai = ci[order], ai[order]
    accepted = accepted.copy()
    for c in cols:
        if c not in accepted:
            accepted[c] = np.nan
        vals = cand[c].to_numpy(dtype=float)[ci]
        cur = accepted[c].to_numpy(dtype=float).copy()
        for a, v in zip(ai, vals):
            if np.isnan(cur[a]) and not np.isnan(v):
                cur[a] = v
        accepted[c] = cur
    return accepted


def merge_ranked(
    parts: list[gpd.GeoDataFrame],
    threshold: float = 0.005,
    *,
    add_mask: Callable[[gpd.GeoDataFrame], np.ndarray] | None = None,
    fill: bool = True,
    transfer: bool = True,
    blocked: list | None = None,
    exclusion_overlap: float = 0.5,
) -> gpd.GeoDataFrame:
    """Combine ``parts`` (best first) into a layer with NO overlapping polygons.

    Lower ranked layers (1) donate their height columns to overlapping accepted
    footprints (IoU > 0.5), (2) add footprints only where they do not overlap
    accepted ones (an overlapping worse footprint is deleted whole, never cropped), and (3) are restricted
    to ``add_mask(candidates) -> bool array`` if given, or to nothing if
    ``fill`` is False.

    ``blocked`` (one entry per part, same order) holds the geometry of areas that
    BETTER sources map as non-building land (parks, parking, roads...; ``None`` =
    nothing). A candidate with more than ``exclusion_overlap`` of its area inside
    its part's blocked area is dropped: only a worse source claims a building there.
    """
    out = remove_overlaps(parts[0], threshold)
    for k, p in enumerate(parts[1:], start=1):
        p = remove_overlaps(p, threshold)
        if transfer:
            out = transfer_values(out, p)
        if not fill or p.empty:
            continue
        if add_mask is not None:
            p = p[np.asarray(add_mask(p), bool)]
        if blocked is not None and blocked[k] is not None and not p.empty:
            p = p[fraction_inside(p, blocked[k]) <= exclusion_overlap]
        p = drop_covered(p, out, threshold)  # overlapping worse footprints are deleted, not cropped
        if p.empty:
            continue
        out = pd.concat([out, p], ignore_index=True)
    return gpd.GeoDataFrame(out, geometry="geometry", crs=4326).reset_index(drop=True)


def suspected_missing_mask(
    user: gpd.GeoDataFrame,
    downloaded: gpd.GeoDataFrame,
    cell_m: float = 250.0,
    ratio: float = 2.0,
    min_count: int = 3,
) -> Callable[[gpd.GeoDataFrame], np.ndarray]:
    """Build an ``add_mask`` selecting candidates in grid cells where the
    downloaded layer has clearly more buildings than the user layer.

    A cell qualifies when ``downloaded_count >= min_count`` and
    ``downloaded_count > ratio * user_count``. Cells are ``cell_m`` metres wide.
    """
    utm = downloaded.estimate_utm_crs() if len(downloaded) else user.estimate_utm_crs()

    def cells(g):
        c = g.geometry.to_crs(utm).centroid
        return (np.floor(c.x / cell_m).astype(int), np.floor(c.y / cell_m).astype(int))

    def counts(g):
        if g.empty:
            return {}
        x, y = cells(g)
        return pd.Series(list(zip(x, y))).value_counts().to_dict()

    cu, cd = counts(user), counts(downloaded)
    bad = {k for k, v in cd.items() if v >= min_count and v > ratio * cu.get(k, 0)}

    def mask(cand: gpd.GeoDataFrame) -> np.ndarray:
        if cand.empty:
            return np.zeros(0, bool)
        x, y = cells(cand)
        return np.array([(a, b) in bad for a, b in zip(x, y)], bool)

    return mask
