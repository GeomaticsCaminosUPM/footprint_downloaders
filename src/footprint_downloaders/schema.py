"""Common output schema shared by all sources.

Every layer has ``id, geometry_source, geometry`` plus optional per-source value columns
(``<source>_height``, ``<source>_n_floors``, ``cadaster_year``, ...).
"""

from __future__ import annotations

import warnings

import geopandas as gpd
import numpy as np
import pandas as pd

BASE_COLUMNS = ["id", "geometry_source", "geometry"]

#: Height/n_floors source columns, best quality first. The ``overture_*`` and
#: ``osm_*`` columns are an assumption: ranked between survey data and GBA.
HEIGHT_PRIORITY = [
    "photo_height",
    "cadaster_height",
    "vantor_height",
    "cadaster_n_floors",
    "survey_height",
    "survey_n_floors",
    "overture_height",
    "overture_n_floors",
    "osm_height",
    "osm_n_floors",
    "gba_height",
    "microsoft_height",
]

#: Other value columns a source may provide.
EXTRA_VALUE_COLUMNS = [
    "cadaster_year",
    "cadaster_first_construction_year",
    "cadaster_last_modification_year",
    "survey_year",
    "survey_first_construction_year",
    "survey_last_modification_year",
]

KNOWN_VALUE_COLUMNS = HEIGHT_PRIORITY + EXTRA_VALUE_COLUMNS

#: Legacy/alternative column names mapped to the normalized ones.
LEGACY_RENAMES = {
    "drone_height": "photo_height",
    "pointcloud_height": "photo_height",
    "lidar_height": "photo_height",
    "cadastre_height": "cadaster_height",
    "cadastre_n_floors": "cadaster_n_floors",
    "cadastre_year": "cadaster_year",
    "cadastre_first_construction_year": "cadaster_first_construction_year",
    "cadastre_last_modification_year": "cadaster_last_modification_year",
    "catastro_height": "cadaster_height",
    "cadaster_height": "cadaster_height",
    "cadastral_height": "cadaster_height",
    "catastro_n_floors": "cadaster_n_floors",
    "cadaster_n_floors": "cadaster_n_floors",
    "cadastral_n_floors": "cadaster_n_floors",
    "catastro_year": "cadaster_year",
    "cadaster_year": "cadaster_year",
    "cadastral_year": "cadaster_year",
    "field_height": "survey_height",
    "field_n_floors": "survey_n_floors",
}

_AMBIGUOUS = ("height", "num_floors", "n_floors", "floors")


def normalize_value_columns(
    gdf: gpd.GeoDataFrame, column_map: dict[str, str] | None = None
) -> gpd.GeoDataFrame:
    """Rename legacy height/year columns of user data to the normalized names.

    Args:
        gdf: User footprints.
        column_map: Extra ``{old_name: new_name}`` renames, applied first.

    Returns:
        A copy with renamed columns. Every rename emits a warning so the user
        knows. Ambiguous names (``height``, ``num_floors``...) are NOT renamed
        (their origin is unknown); a warning asks for ``column_map``.
    """
    renames = {**LEGACY_RENAMES, **(column_map or {})}
    todo = {
        o: n for o, n in renames.items() if o in gdf.columns and o != n
    }
    for old, new in todo.items():
        warnings.warn(f"Renaming column {old!r} to {new!r}.", stacklevel=3)
    out = gdf.rename(columns=todo)
    if out.columns.duplicated().any():  # e.g. drone_height and photo_height both present
        out = out.loc[:, ~out.columns.duplicated()]
    amb = [c for c in _AMBIGUOUS if c in out.columns]
    if amb:
        warnings.warn(
            f"Columns {amb} have an unknown origin and are ignored for height "
            f"selection. Pass column_map={{'{amb[0]}': 'survey_height'}} (or another of "
            f"{HEIGHT_PRIORITY}) to use them.",
            stacklevel=3,
        )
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
        source: Source name written to ``geometry_source`` (``overture``, ``osm``, ``user_survey``...).
        keep_extra: Keep unknown columns too (used for user layers).
        keep_source: Keep the values already in ``geometry_source`` (or the legacy ``source``) of the layer;
            ``source`` only fills the blank ones. Used for user layers.
    """
    gdf = gdf.copy()
    if keep_source:
        given = None
        for col in ("geometry_source", "source"):  # ``source`` is only a legacy input name
            if col in gdf:
                s = gdf[col].astype("object")
                s = s.where(s.notna() & (s.astype(str).str.strip() != ""))
                given = s if given is None else given.fillna(s)
        gdf["geometry_source"] = source if given is None else given.fillna(source)
        gdf = gdf.drop(columns=["source"], errors="ignore")
    else:
        gdf["geometry_source"] = source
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
        cols = ["id", "geometry_source"] + vals + other + ["geometry"]
    else:
        cols = ["id", "geometry_source"] + vals + ["geometry"]
    return gdf[cols].reset_index(drop=True)


def value_columns(gdf: gpd.GeoDataFrame) -> list[str]:
    """Known per-source value columns present in ``gdf``."""
    return [c for c in KNOWN_VALUE_COLUMNS if c in gdf.columns]


def empty() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame({"id": [], "geometry_source": []}, geometry=[], crs=4326)
