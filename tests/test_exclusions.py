import geopandas as gpd
import pytest
import shapely

import footprint_downloaders as fd
from footprint_downloaders.base import Source, register_source
from footprint_downloaders.exclusions import buffer_lines, fraction_inside, union
from footprint_downloaders.merge import merge_ranked
from footprint_downloaders.schema import empty, standardize


def _gdf(boxes, src):
    return standardize(gpd.GeoDataFrame(geometry=[shapely.box(*b) for b in boxes], crs=4326), src)


def test_fraction_inside():
    cand = _gdf([(0, 0, 1, 1), (0.5, 0, 1.5, 1), (5, 5, 6, 6)], "osm")
    f = fraction_inside(cand, shapely.box(0, 0, 1, 1))
    assert f.round(2).tolist() == [1.0, 0.5, 0.0]


def test_worse_footprint_in_better_sources_parking_is_dropped():
    best = _gdf([(10, 10, 11, 11)], "overture")
    worse = _gdf([(0.1, 0.1, 0.4, 0.4), (3, 3, 4, 4)], "microsoft")
    parking = shapely.box(0, 0, 1, 1)
    out = merge_ranked([best, worse], blocked=[None, parking])
    assert out.geometrySource.tolist() == ["overture", "microsoft"]
    assert out.geometry.iloc[1].bounds == (3, 3, 4, 4)
    # without the veto the footprint inside the parking lot is added
    assert len(merge_ranked([best, worse])) == 3


def test_veto_needs_half_the_area_and_never_hits_better_sources():
    best = _gdf([(0.2, 0.2, 0.8, 0.8)], "overture")  # inside its own parking: kept
    worse = _gdf([(0.9, 0, 1.9, 1)], "osm")  # only 10% in the parking lot: kept
    out = merge_ranked([best, worse], blocked=[shapely.box(0, 0, 1, 1), shapely.box(0, 0, 1, 1)])
    assert len(out) == 2


def _metres(geoms):
    return gpd.GeoSeries(geoms, crs=4326).to_crs(32630)


def test_corridor_widths_per_class_and_skipped_classes():
    from footprint_downloaders.exclusions import ROAD_WIDTH_M, class_widths

    line = shapely.LineString([(-1.0, 0.0), (-0.999, 0.0)])  # ~111 m long, near the equator
    lines = gpd.GeoSeries([line] * 3, crs=4326)
    w = class_widths(["primary", "footway", "residential"], ROAD_WIDTH_M)
    assert w.tolist() == [9.0, 0.0, 6.0]  # footways and paths are not excluded
    out = buffer_lines(lines, w)
    assert len(out) == 2
    m = _metres(out)
    length = float(_metres([line]).length.iloc[0])
    assert m.area.iloc[0] / length == pytest.approx(9.0, rel=0.02)
    assert m.area.iloc[1] / length == pytest.approx(6.0, rel=0.02)
    assert union(out).geom_type in ("Polygon", "MultiPolygon")


def test_mapped_width_and_lanes_override_class_default_with_a_cap():
    line = shapely.LineString([(-1.0, 0.0), (-0.999, 0.0)])
    lines = gpd.GeoSeries([line] * 4, crs=4326)
    tags = [{"width": "10"}, {"lanes": "4"}, {"width": "80"}, {}]
    out = buffer_lines(lines, [6.0] * 4, tags=tags)
    length = float(_metres([line]).length.iloc[0])
    widths = [a / length for a in _metres(out).area]
    assert widths == pytest.approx([10.0, 12.0, 24.0, 6.0], rel=0.02)  # width, 4 lanes x 3 m, capped, default


def test_footprint_touching_a_road_corridor_is_kept_but_one_inside_is_dropped():
    best = _gdf([(10, 10, 11, 11)], "overture")
    worse = _gdf([(0, 0.0005, 0.0002, 0.0007), (0, -0.00001, 0.0002, 0.00019)], "microsoft")
    road = shapely.box(-0.001, -0.00001, 0.001, 0.00019)  # the second footprint lies inside it
    # first footprint sits beside the corridor and only touches it at y = 0.00019..0.0005 gap: no overlap
    out = merge_ranked([best, worse], blocked=[None, road])
    assert out.geometry.bounds.miny.round(5).tolist() == [10.0, 0.0005]


def test_osm_polygon_types_and_user_extension():
    import pandas as pd

    from footprint_downloaders.exclusions import OSM_EXCLUSION_TYPES, merged_types
    from footprint_downloaders.osm import classify_polygons

    g = pd.DataFrame({
        "leisure": ["park", None, None, None, "swimming_pool"],
        "landuse": [None, "residential", None, "military", None],
        "amenity": [None, None, "parking", None, None],
        "natural": [None, None, None, None, None],
        "other_tags": [None, None, None, None, '"water"=>"pond"'],
    })
    types = classify_polygons(g, OSM_EXCLUSION_TYPES)
    assert types.tolist() == ["park", None, "parking", None, "water"]  # residential is never an exclusion
    custom = merged_types(OSM_EXCLUSION_TYPES, {"landuse=military": "military", "leisure=park": None})
    types = classify_polygons(g, custom)
    assert types.tolist() == [None, None, "parking", "military", "water"]


def test_typed_layer_and_rasterize(tmp_path):
    from footprint_downloaders.exclusions import EXCLUSION_COLORS, rasterize_layer, typed_layer, union_of_layer

    layer = typed_layer({"park": [shapely.box(0, 0, 0.001, 0.001)], "road": [shapely.box(0, 0, 0.002, 0.0003)]}, "osm")
    assert sorted(layer.exclusionType) == ["park", "road"] and set(layer.exclusionSource) == {"osm"}
    assert union_of_layer(layer).bounds == (0, 0, 0.002, 0.001)
    path, order = rasterize_layer(layer, tmp_path / "x.tif", res_m=20)
    import rasterio

    with rasterio.open(path) as src:
        vals = set(src.read(1).ravel().tolist()) - {0}
    assert vals == {order.index("park") + 1, order.index("road") + 1} and set(order) == set(EXCLUSION_COLORS)


class _Fake(Source):
    def __init__(self, name, quality, boxes, area=None, fail=False):
        self.name, self.quality, self.default = name, quality, False
        self._boxes, self._area, self._fail = boxes, area, fail

    def fetch(self, aoi, *, cache_dir=None, workers=4, verbose=False):
        if not self._boxes:
            return empty()
        return _gdf(self._boxes, self.name)

    def exclusion_areas(self, aoi, *, cache_dir=None, workers=4, verbose=False):
        if self._fail:
            raise RuntimeError("boom")
        return self._area


def test_exclusion_areas_function_returns_typed_layer_and_wraps_untyped_sources():
    register_source(_Fake("fake_zone", 50, [], area=shapely.box(0, 0, 2, 2)))
    layer = fd.exclusion_areas((-1, -1, 5, 5), ["fake_zone"])
    assert layer.exclusionType.tolist() == ["other"] and layer.exclusionSource.tolist() == ["fake_zone"]
    assert fd.exclusion_areas((-1, -1, 5, 5), []).empty


def test_download_footprints_applies_exclusions_and_survives_failures():
    register_source(_Fake("fake_good", 90, [(10, 10, 11, 11)], area=shapely.box(0, 0, 2, 2)))
    register_source(_Fake("fake_bad", 80, [(100, 100, 101, 101)], fail=True))
    register_source(_Fake("fake_worse", 10, [(0.5, 0.5, 1, 1), (4, 4, 5, 5)]))
    names = ["fake_good", "fake_bad", "fake_worse"]
    box = (-1, -1, 200, 200)
    with pytest.warns(UserWarning, match="Exclusion areas of 'fake_bad' failed"):
        out = fd.download_footprints(box, sources=names, verbose=False, min_area_m2=0)
    assert sorted(out.geometrySource) == ["fake_bad", "fake_good", "fake_worse"]
    assert (out.geometry.bounds.minx == 4).sum() == 1  # the (4,4,5,5) one only
    assert not any(b == (0.5, 0.5, 1, 1) for b in out.geometry.bounds.itertuples(index=False))
    off = fd.download_footprints(box, sources=names, use_exclusions=False, verbose=False, min_area_m2=0)
    assert len(off) == len(out) + 1
