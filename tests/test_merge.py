import pytest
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
    assert out.geometry_source.tolist() == ["overture", "osm"]
    assert len(out) == 2


def test_parse_aoi_bbox_and_gdf():
    assert parse_aoi((0, 0, 1, 1)).bounds == (0, 0, 1, 1)
    g = gpd.GeoDataFrame(geometry=[shapely.box(0, 0, 1, 1)], crs=4326)
    assert parse_aoi(g).bounds == (0, 0, 1, 1)


# -- user ids -------------------------------------------------------------------------------------
def test_user_ids_are_kept_filled_and_made_unique():
    import geopandas as gpd
    from shapely.geometry import box

    from footprint_downloaders import load_user_footprints

    g = gpd.GeoDataFrame({"id": ["A1", "A1", None, "B"]}, geometry=[box(i, 0, i + 0.5, 0.5) for i in range(4)], crs=4326)
    out = load_user_footprints(g)
    assert out["id"].tolist() == ["A1", "A1_2", "user/2", "B"]  # kept, repeat suffixed, blank filled


def test_user_id_column_and_original_id_kept():
    import geopandas as gpd
    from shapely.geometry import box

    from footprint_downloaders import load_user_footprints

    g = gpd.GeoDataFrame({"id": [1, 2], "refcat": ["x", "y"], "survey_height": [5.0, 6.0]},
                         geometry=[box(0, 0, 1, 1), box(2, 0, 3, 1)], crs=4326)
    out = load_user_footprints(g, id_column="refcat")
    assert out["id"].tolist() == ["x", "y"] and out["id_original"].tolist() == [1, 2]
    assert "survey_height" in out
    with pytest.raises(ValueError):
        load_user_footprints(g, id_column="nope")
