import geopandas as gpd
import shapely

from footprint_downloaders._aoi import parse_aoi
from footprint_downloaders.merge import merge_ranked
from footprint_downloaders.schema import standardize


def _gdf(boxes, src):
    return standardize(
        gpd.GeoDataFrame(geometry=[shapely.box(*b) for b in boxes], crs=4326), src
    )


def test_lower_ranked_only_fills_gaps():
    best = _gdf([(0, 0, 1, 1)], "overture")
    other = _gdf([(0.05, 0.05, 1.05, 1.05), (2, 2, 3, 3)], "osm")
    out = merge_ranked([best, other])
    assert out.source.tolist() == ["overture", "osm"]
    assert len(out) == 2


def test_parse_aoi_bbox_and_gdf():
    assert parse_aoi((0, 0, 1, 1)).bounds == (0, 0, 1, 1)
    g = gpd.GeoDataFrame(geometry=[shapely.box(0, 0, 1, 1)], crs=4326)
    assert parse_aoi(g).bounds == (0, 0, 1, 1)
