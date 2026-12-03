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
    assert out.geometry_source.tolist() == ["overture", "microsoft"]
    assert out.geometry.iloc[1].bounds == (3, 3, 4, 4)
    # without the veto the footprint inside the parking lot is added
    assert len(merge_ranked([best, worse])) == 3


def test_veto_needs_half_the_area_and_never_hits_better_sources():
    best = _gdf([(0.2, 0.2, 0.8, 0.8)], "overture")  # inside its own parking: kept
    worse = _gdf([(0.9, 0, 1.9, 1)], "osm")  # only 10% in the parking lot: kept
    out = merge_ranked([best, worse], blocked=[shapely.box(0, 0, 1, 1), shapely.box(0, 0, 1, 1)])
    assert len(out) == 2


def test_buffer_lines_widths_and_skips_footways():
    lines = gpd.GeoSeries(
        [shapely.LineString([(0, 0), (0.001, 0)])] * 2, crs=4326
    )
    out = buffer_lines(lines, ["primary", "footway"])
    assert len(out) == 1  # footway skipped
    metres = gpd.GeoSeries(out, crs=4326).to_crs(32630).area.iloc[0]
    assert metres > 0
    assert union(out).geom_type in ("Polygon", "MultiPolygon")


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


def test_download_footprints_applies_exclusions_and_survives_failures():
    register_source(_Fake("fake_good", 90, [(10, 10, 11, 11)], area=shapely.box(0, 0, 2, 2)))
    register_source(_Fake("fake_bad", 80, [(100, 100, 101, 101)], fail=True))
    register_source(_Fake("fake_worse", 10, [(0.5, 0.5, 1, 1), (4, 4, 5, 5)]))
    names = ["fake_good", "fake_bad", "fake_worse"]
    box = (-1, -1, 200, 200)
    with pytest.warns(UserWarning, match="Exclusion areas of 'fake_bad' failed"):
        out = fd.download_footprints(box, sources=names, verbose=False, min_area_m2=0)
    assert sorted(out.geometry_source) == ["fake_bad", "fake_good", "fake_worse"]
    assert (out.geometry.bounds.minx == 4).sum() == 1  # the (4,4,5,5) one only
    assert not any(b == (0.5, 0.5, 1, 1) for b in out.geometry.bounds.itertuples(index=False))
    off = fd.download_footprints(box, sources=names, use_exclusions=False, verbose=False, min_area_m2=0)
    assert len(off) == len(out) + 1
