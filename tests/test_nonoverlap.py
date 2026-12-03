import warnings

import geopandas as gpd
import numpy as np
import pytest
import shapely

from footprint_downloaders import (
    CadasterSource,
    ATTRIBUTE_COLUMNS,
    download_footprints,
    register_cadaster,
)
from footprint_downloaders.base import Source, register_source
from footprint_downloaders.cadaster import _CADASTERS
from footprint_downloaders.gba import tile_name, tiles_for_bounds
from footprint_downloaders.merge import merge_ranked, remove_overlaps, suspected_missing_mask
from footprint_downloaders.schema import normalize_value_columns, standardize


def _gdf(boxes, src, **cols):
    g = gpd.GeoDataFrame(geometry=[shapely.box(*b) for b in boxes], crs=4326)
    for k, v in cols.items():
        g[k] = v
    return standardize(g, src)


def _assert_disjoint(g):
    geoms = g.geometry.values
    ci, ai = shapely.STRtree(geoms).query(geoms, predicate="intersects")
    for c, a in zip(ci, ai):
        if c < a:
            assert shapely.area(shapely.intersection(geoms[c], geoms[a])) < 1e-12


def test_remove_overlaps_internal():
    g = _gdf([(0, 0, 1, 1), (0.8, 0, 1.8, 1), (0.1, 0.1, 0.9, 0.9)], "osm")
    out = remove_overlaps(g)
    _assert_disjoint(out)
    # the second overlaps the first by 20% and the third lies inside it: both are deleted whole
    assert len(out) == 1
    assert out.geometry.iloc[0].equals(g.geometry.iloc[0])  # the survivor is never cropped


def test_merge_never_overlaps_and_transfers_attributes():
    ov = _gdf([(0, 0, 1, 1)], "overture", overture_height=[np.nan])
    gba = _gdf([(0.02, 0, 1.02, 1), (3, 3, 4, 4)], "gba", gba_height=[12.0, 7.0])
    out = merge_ranked([ov, gba])
    _assert_disjoint(out)
    assert len(out) == 2
    assert out.loc[out.geometrySource == "overture", "gba_height"].iloc[0] == 12.0


def test_no_fill_only_completes_attributes():
    ov = _gdf([(0, 0, 1, 1)], "overture")
    gba = _gdf([(0, 0, 1, 1), (3, 3, 4, 4)], "gba", gba_height=[9.0, 7.0])
    out = merge_ranked([ov, gba], fill=False)
    assert len(out) == 1 and out.gba_height.iloc[0] == 9.0


def test_suspected_missing_mask_only_dense_cells():
    user = _gdf([(0, 0, 0.0001, 0.0001)], "user")
    dense = [(i * 0.0001, 0, i * 0.0001 + 0.00005, 0.00005) for i in range(10)]
    far = [(1, 1, 1.0001, 1.0001)]
    dl = _gdf(dense + far, "overture")
    mask = suspected_missing_mask(user, dl)(dl)
    assert mask[:10].all() and not mask[10]


def test_normalize_renames_legacy_names_and_warns():
    g = gpd.GeoDataFrame({"drone_height": [3.0], "catastro_n_floors": [2], "geometry_source": ["x"], "mine": [1]},
                         geometry=[shapely.box(0, 0, 1, 1)], crs=4326)
    with pytest.warns(UserWarning):
        out = normalize_value_columns(g)
    assert {"photo_height", "cadaster_nFloors", "geometrySource", "mine"} <= set(out.columns)
    assert "drone_height" not in out
    assert "photo_height" in ATTRIBUTE_COLUMNS and "cadaster_nFloors" in ATTRIBUTE_COLUMNS


def test_download_with_user_and_fake_cadaster():
    class Fake(CadasterSource):
        name = "cadaster_fake"

        def fetch(self, aoi, **kw):
            g = gpd.GeoDataFrame({"cadaster_height": [10.0]}, geometry=[shapely.box(0.5, 0.5, 0.6, 0.6)], crs=4326)
            return standardize(g, self.name)

    user = gpd.GeoDataFrame({"drone_height": [4.0]}, geometry=[shapely.box(0, 0, 0.1, 0.1)], crs=4326)
    register_cadaster("XX", Fake())
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            out = download_footprints((0, 0, 1, 1), ["cadaster"], user, fill_gaps=True, verbose=False, min_area_m2=0,
                                      attributes=True)
    finally:
        _CADASTERS.clear()
    assert set(out.geometrySource) == {"user_survey", "cadaster_fake"}
    assert "photo_height" in out and "cadaster_height" in out  # attribute columns of user layer and sources
    _assert_disjoint(out)


def test_gba_tiles():
    assert tile_name(-70, 20) == "w070_n20_w065_n15"
    assert tiles_for_bounds(-69.9, 18.4, -69.8, 18.5) == ["w070_n20_w065_n15"]


def _user(**cols):
    n = len(next(iter(cols.values()))) if cols else 2
    boxes = [shapely.box(i * 0.01, 0, i * 0.01 + 0.005, 0.005) for i in range(n)]
    return gpd.GeoDataFrame({"id": [f"u{i}" for i in range(n)], **cols}, geometry=boxes, crs=4326)


def test_user_layer_without_source_is_user_survey():
    from footprint_downloaders import load_user_footprints

    out = load_user_footprints(_user(survey_height=[3.0, 4.0]))
    assert out.geometrySource.tolist() == ["user_survey"] * 2 and "source" not in out
    assert load_user_footprints(_user(survey_height=[3.0, 4.0]), user_source="field").geometrySource.tolist() == ["field"] * 2
    assert out.id.tolist() == ["u0", "u1"]  # ids unaffected


def test_user_layer_with_source_column_keeps_it_and_fills_blanks():
    from footprint_downloaders import load_user_footprints

    out = load_user_footprints(_user(source=["vantor", None], survey_height=[3.0, 4.0]))
    assert out.geometrySource.tolist() == ["vantor", "user_survey"] and "source" not in out
    out = load_user_footprints(_user(geometrySource=["osm", ""], source=["x", "y"]))
    assert out.geometrySource.tolist() == ["osm", "y"]


def test_vantor_layer_is_vantor_and_user_ranks_first():
    user = _user(survey_height=[3.0, 4.0])
    vantor = gpd.GeoDataFrame({"height": [9.0]}, geometry=[shapely.box(0.5, 0.5, 0.51, 0.51)], crs=4326)
    out = download_footprints((0, 0, 1, 1), ["vantor"], user, vantor=vantor, fill_gaps=True, verbose=False, min_area_m2=0)
    assert out.geometrySource.tolist() == ["user_survey", "user_survey", "vantor"]
    assert out.attrs["source_counts"] == {"user_survey": 2, "vantor": 1}


# -- attributes opt-in and user-only default --------------------------------------------------------
class _Raw(Source):
    def __init__(self, name, quality, boxes, **cols):
        self.name, self.quality, self.default = name, quality, False
        self._boxes, self._cols, self.calls = boxes, cols, 0

    def fetch(self, aoi, *, cache_dir=None, workers=4, verbose=False):
        self.calls += 1
        return _gdf(self._boxes, self.name, **self._cols)


def test_attribute_columns_only_with_attributes_true():
    register_source(_Raw("raw_a", 90, [(0, 0, 1, 1)], overture_height=[10.0]))
    register_source(_Raw("raw_b", 80, [(0.01, 0, 1.01, 1), (3, 3, 4, 4)], gba_height=[12.0, 7.0]))
    box = (-1, -1, 10, 10)
    plain = download_footprints(box, ["raw_a", "raw_b"], verbose=False, min_area_m2=0, use_exclusions=False)
    assert list(plain.columns) == ["id", "geometrySource", "geometry"]
    rich = download_footprints(box, ["raw_a", "raw_b"], verbose=False, min_area_m2=0, use_exclusions=False,
                               attributes=True)
    assert {"overture_height", "gba_height"} <= set(rich.columns)
    assert rich.loc[rich.geometrySource == "raw_a", "gba_height"].iloc[0] == 12.0  # donated by the worse match
    assert len(plain) == len(rich) == 2


def test_user_footprints_are_used_alone_unless_sources_are_given():
    src = _Raw("raw_c", 90, [(5, 5, 6, 6)])
    register_source(src)
    user = _user(survey_height=[3.0, 4.0])
    only = download_footprints((0, 0, 10, 10), None, user, verbose=False, min_area_m2=0)
    assert src.calls == 0 and only.geometrySource.unique().tolist() == ["user_survey"]
    assert "survey_height" in only  # your own columns pass through unchanged
    done = download_footprints((0, 0, 10, 10), ["raw_c"], user, fill_gaps=True, verbose=False, min_area_m2=0)
    assert src.calls == 1 and set(done.geometrySource) == {"user_survey", "raw_c"}
    kept = download_footprints((0, 0, 10, 10), ["raw_c"], user, fill_gaps=False, verbose=False, min_area_m2=0)
    assert set(kept.geometrySource) == {"user_survey"}
