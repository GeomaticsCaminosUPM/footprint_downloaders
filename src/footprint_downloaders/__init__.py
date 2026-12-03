"""Building-footprint downloaders (cadaster plug-in, Overture, OSM, Vantor, GBA, Microsoft) with ranked, non-overlapping merge."""

from .api import DEFAULT_ORDER, download_footprints, exclusion_areas, load_user_footprints
from .cadaster import CadasterSource, register_cadaster

CadastreSource = CadasterSource  # accepted alias
register_cadastre = register_cadaster  # accepted alias
from .schema import ATTRIBUTE_COLUMNS, normalize_value_columns
from .base import Source, get_source, list_sources, register_source

__all__ = [
    "CadasterSource",
    "DEFAULT_ORDER",
    "ATTRIBUTE_COLUMNS",
    "exclusion_areas",
    "load_user_footprints",
    "normalize_value_columns",
    "register_cadaster",
    "Source",
    "download_footprints",
    "get_source",
    "list_sources",
    "register_source",
]
__version__ = "0.1.0"
