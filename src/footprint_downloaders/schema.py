"""Common output schema shared by all sources.

Every layer has ``id, geometrySource, geometry``. Sources may also bring raw attribute columns
(``<source>_height``, ``<source>_nFloors``, ``cadaster_year``, ...); they are only returned when
``download_footprints(..., attributes=True)`` is used (other packages need them).
"""

from __future__ import annotations

import warnings

import geopandas as gpd
import numpy as np
import pandas as pd

BASE_COLUMNS = ["id", "geometrySource", "geometry"]

#: Raw attribute columns a source (or your layer) may carry. Only returned with ``attributes=True``.
ATTRIBUTE_COLUMNS = [
    "photo_height",
    "cadaster_height",
    "vantor_height",
    "cadaster_nFloors",
    "survey_height",
    "survey_nFloors",
    "overture_height",
    "overture_nFloors",
    "osm_height",
    "osm_nFloors",
    "gba_height",
    "microsoft_height",
    "cadaster_year",
    "cadaster_firstConstructionYear",
    "cadaster_lastModificationYear",
    "survey_year",
    "survey_firstConstructionYear",
    "survey_lastModificationYear",
]

KNOWN_VALUE_COLUMNS = ATTRIBUTE_COLUMNS

#: Legacy/alternative column names mapped to the normalized ones.
LEGACY_RENAMES = {
    "drone_height": "photo_height",
    "pointcloud_height": "photo_height",
    "lidar_height": "photo_height",
    "field_height": "survey_height",
    "field_n_floors": "survey_nFloors",
    "field_nFloors": "survey_nFloors",
    "geometry_source": "geometrySource",
}
for _alias in ("cadastre", "catastro", "cadastral"):
    LEGACY_RENAMES[f"{_alias}_height"] = "cadaster_height"
    LEGACY_RENAMES[f"{_alias}_n_floors"] = "cadaster_nFloors"
    LEGACY_RENAMES[f"{_alias}_nFloors"] = "cadaster_nFloors"
    LEGACY_RENAMES[f"{_alias}_year"] = "cadaster_year"
    LEGACY_RENAMES[f"{_alias}_first_construction_year"] = "cadaster_firstConstructionYear"
    LEGACY_RENAMES[f"{_alias}_last_modification_year"] = "cadaster_lastModificationYear"
for _src in ("cadaster", "survey", "overture", "osm"):
    LEGACY_RENAMES[f"{_src}_n_floors"] = f"{_src}_nFloors"
for _src in ("cadaster", "survey"):
    LEGACY_RENAMES[f"{_src}_first_construction_year"] = f"{_src}_firstConstructionYear"
    LEGACY_RENAMES[f"{_src}_last_modification_year"] = f"{_src}_lastModificationYear"


def normalize_value_columns(
    gdf: gpd.GeoDataFrame, column_map: dict[str, str] | None = None
) -> gpd.GeoDataFrame:
    """Rename legacy column names of user data to the normalized names.

    Args:
        gdf: User footprints.
        column_map: Extra ``{old_name: new_name}`` renames, applied first.

    Returns:
        A copy with renamed columns. Every rename emits a warning so the user knows.
        Other columns are kept as they are.
    """
    renames = {**LEGACY_RENAMES, **(column_map or {})}
    todo = {o: n for o, n in renames.items() if o in gdf.columns and o != n}
    for old, new in todo.items():
        warnings.warn(f"Renaming column {old!r} to {new!r}.", stacklevel=3)
    out = gdf.rename(columns=todo)
    if out.columns.duplicated().any():  # e.g. drone_height and photo_height both present
        out = out.loc[:, ~out.columns.duplicated()]
    return out


def unique_ids(ids) -> pd.Series:
    """Strings that are unique: the first occurrence of an id is kept, repeats get ``_2``, ``_3``, ...

    Missing or blank ids are not handled here (see :func:`footprint_downloaders.load_user_footprints`).
    """
    s = pd.Series(list(ids), dtype="object").astype(str)
    n = s.groupby(s).cumcount()
    out = s.where(n == 0, s + "_" + (n + 1).astype(str))
    while out.duplicated().any():  # a suffixed id collided with an existing one
        n = out.groupby(out).cumcount()
        out = out.where(n == 0, out + "_" + (n + 1).astype(str))
    return out


def standardize(
    gdf: gpd.GeoDataFrame, source: str, keep_extra: bool = False, keep_source: bool = False
) -> gpd.GeoDataFrame:
    """Force the schema: polygons only, EPSG:4326, base + known value columns.

    Args:
        gdf: Raw layer. Value columns must already carry normalized names.
        source: Source name written to ``geometrySource`` (``overture``, ``osm``, ``user_survey``...).
        keep_extra: Keep unknown columns too (used for user layers).
        keep_source: Keep the values already in ``geometrySource`` (or the legacy ``geometry_source`` / ``source``) of the layer;
            ``source`` only fills the blank ones. Used for user layers.
    """
    gdf = gdf.copy()
    if keep_source:
        given = None
        for col in ("geometrySource", "geometry_source", "source"):  # ``source`` is only a legacy input name
            if col in gdf:
                s = gdf[col].astype("object")
                s = s.where(s.notna() & (s.astype(str).str.strip() != ""))
                given = s if given is None else given.fillna(s)
        gdf["geometrySource"] = source if given is None else given.fillna(source)
        gdf = gdf.drop(columns=["source", "geometry_source"], errors="ignore")
    else:
        gdf["geometrySource"] = source
    if "id" not in gdf:
        gdf["id"] = [f"{source}/{i}" for i in range(len(gdf))]
    gdf["id"] = gdf["id"].astype(str)
    gdf = gdf.set_crs(4326, allow_override=True) if gdf.crs is None else gdf.to_crs(4326)
    gdf = gdf[
        gdf.geometry.geom_type.isin(["Polygon", "MultiPolygon"])
        & ~gdf.geometry.is_empty
    ]
    vals = [c for c in KNOWN_VALUE_COLUMNS if c in gdf.columns]
    for c in vals:
        gdf[c] = pd.to_numeric(gdf[c], errors="coerce").astype("float64")
    if keep_extra:
        other = [
            c for c in gdf.columns if c not in BASE_COLUMNS and c not in vals
        ]
        cols = ["id", "geometrySource"] + vals + other + ["geometry"]
    else:
        cols = ["id", "geometrySource"] + vals + ["geometry"]
    return gdf[cols].reset_index(drop=True)


def value_columns(gdf: gpd.GeoDataFrame) -> list[str]:
    """Known per-source attribute columns present in ``gdf``."""
    return [c for c in KNOWN_VALUE_COLUMNS if c in gdf.columns]


def empty() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame({"id": [], "geometrySource": []}, geometry=[], crs=4326)
