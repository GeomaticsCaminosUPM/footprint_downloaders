# footprint_downloaders

[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/GeomaticsCaminosUPM/footprint_downloaders/blob/main/examples/san_francisco_panama.ipynb) [![Docs](https://img.shields.io/badge/docs-GitHub%20Pages-blue)](https://geomaticscaminosupm.github.io/footprint_downloaders/)

Fast building-footprint downloads for any area of interest (AOI), from several
open sources, automatically ranked by quality and merged so that better sources
win and worse ones only fill the gaps.

| Source | Default rank | How it is read |
|---|---|---|
| `cadaster` | 1 (best) | plug-in point: register your country's cadaster (none ships yet) |
| `overture` | 2 | DuckDB over Overture's GeoParquet on S3 with bbox pushdown (a per-release file index is built once and cached) |
| `osm` | 3 | Smallest [Geofabrik](https://download.geofabrik.de) PBF covering the AOI, downloaded once and read locally with GDAL (no Overpass) |
| `vantor` | 4 | only when you pass `vantor=` (your own file) |
| `gba` | 5 | GlobalBuildingAtlas LoD1 polygons (CC BY-NC 4.0), only the tiles touching the AOI |
| `microsoft` | 6 | Microsoft Global ML Building Footprints, only the quadkey files touching the AOI |

## Install

```bash
pip install git+https://github.com/GeomaticsCaminosUPM/footprint_downloaders
# or with uv
uv add git+https://github.com/GeomaticsCaminosUPM/footprint_downloaders
```

## Usage

```python
from footprint_downloaders import download_footprints

gdf = download_footprints("aoi.gpkg")                       # all sources, best first, gaps filled
gdf = download_footprints(bbox, sources="overture")          # one source
gdf = download_footprints(polygon, sources=["osm", "microsoft"], clip=True)
```

`aoi` can be a shapely geometry (EPSG:4326), a GeoDataFrame (any CRS), a
`(minx, miny, maxx, maxy)` bbox or a vector file path. The result is a
GeoDataFrame in EPSG:4326 with `id`, `geometrySource` and `geometry`.
`gdf.attrs["source_counts"]` tells how many came from each source.

CLI:

```bash
footprint-downloaders aoi.gpkg -o footprints.gpkg --sources overture osm
```

## Priority and your own footprints

**Priority, best first:** your footprints, then the sources in the order of `sources=[...]`. The default order
is `DEFAULT_ORDER = cadaster, overture, osm, vantor (only with vantor=), gba, microsoft`. Pass your own list to
change it or to leave sources out:

```python
gdf = download_footprints(aoi, sources=["osm", "overture"])      # OSM first, then Overture
gdf = download_footprints(aoi, sources=["overture", "microsoft"])  # skip OSM and GBA
```

**Your own footprints** (`user_footprints=`, a path or GeoDataFrame) rank first and are used **on their own by
default**: nothing is downloaded. To complete them with downloaded data, name the sources and choose `fill_gaps`:

```python
gdf = download_footprints(aoi, user_footprints="mine.gpkg")                                   # only yours
gdf = download_footprints(aoi, ["overture", "osm"], "mine.gpkg")                              # fill suspected gaps
gdf = download_footprints(aoi, ["overture", "osm"], "mine.gpkg", fill_gaps=True)              # fill every free spot
gdf = download_footprints(aoi, vantor="vantor.gpkg")                                          # a Vantor file you own
```

| `fill_gaps` | Without your footprints | With your footprints and `sources` |
|---|---|---|
| `"auto"` (default) | like `True` | adds downloaded footprints only in 250 m cells where the sources show clearly more buildings than your layer |
| `True` | adds lower-ranked footprints wherever they do not overlap | adds downloaded footprints wherever they do not overlap yours |
| `False` | only the best source | only your layer |

- The result never contains overlapping polygons: a worse footprint that overlaps an accepted one is deleted whole,
  never cropped (`overlap_threshold=0.005`).
- **Ids:** your `id` column (or `id_column=`/`user_id_column=`) is kept as strings. Blanks become `user/<row>`
  and repeats get a `_2`, `_3` suffix. Downloaded footprints get `<source>/<number>`.
- **`geometrySource`:** `cadaster`, `overture`, `osm`, `vantor`, `gba` or `microsoft` for downloads. For your own
  layer it is the values of its `geometrySource` (or `source`) column when it has one, else `user_survey`
  (`user_source=` renames it). A layer passed as `vantor=` is `vantor`.
- Your other columns pass through unchanged. Old names are renamed with a warning (`cadastre_*` to `cadaster_*`,
  `geometry_source` to `geometrySource`). `user_column_map={"old": "new"}` renames any other.
- `attributes=True` also returns the raw per-source attribute columns (`<source>_<quantity>`) that the other
  packages of the project read. The default result only has `id`, `geometrySource`, your columns and `geometry`.

## Non-building areas

A better source can say "there is no building here". These areas veto footprints of **worse** sources: a
footprint is dropped when more than `exclusion_overlap` (default 0.5) of its area lies inside them, so a building
that only touches a road or borders a park is kept. Turn it off with `use_exclusions=False`.

`exclusion_areas(aoi)` returns them typed (`exclusionType`, `exclusionSource`, polygons):

| `exclusionType` | What it is | Detection |
|---|---|---|
| `water` | sea, lakes, rivers, canals, pools, fountains | polygons, waterway lines buffered (river 12 m, canal 10 m, stream 3 m) |
| `wetland`, `beach`, `rock` | wetland and mangrove, sand and beach, bare rock | polygons |
| `park`, `green`, `playground` | parks and gardens, grass and meadows, playgrounds | polygons |
| `sports` | pitches, tracks, golf courses | polygons |
| `parking` | parking lots (not parking buildings) | polygons |
| `cemetery`, `farmland`, `plaza`, `quarry` | cemeteries, farmland and orchards, plazas, quarries and landfills | polygons |
| `airfield` | runways, taxiways, aprons, helipads | polygons, runway (45 m) and taxiway (20 m) lines |
| `road` | motorway to service roads | centrelines buffered to a corridor |
| `railway` | rail, light rail, tram | centrelines buffered to 7 m (light rail 6 m, tram 4.5 m) |

Road corridors use the mapped `width` when it is a number, else `lanes * 3 m` when wider than the class default,
else the class default (motorway 12 m, primary 9 m, secondary 8 m, tertiary 7 m, residential 6 m, service 3.5 m).
Never more than 24 m. Footways, paths, cycleways, tracks and tunnels are not excluded, and residential,
commercial or industrial land use is not an exclusion (buildings stand there).

The mapping is data. Extend it, or switch a default off with `None`, per source:

```python
gdf = download_footprints(aoi, exclusion_types={
    "osm": {"landuse=military": "military", "leisure=park": None},
    "overture": {"land_use=residential": None},
})
```

Keys are `"key=value"` (`"key=*"` any value). The defaults are `footprint_downloaders.exclusions.OSM_EXCLUSION_TYPES`
and `OVERTURE_EXCLUSION_TYPES`. A custom source can implement `exclusion_layer` (typed) or `exclusion_areas`.

## Naming

Output columns: `id`, `geometrySource`, `geometry`. Columns are written in camelCase. An underscore only
separates a source prefix from the quantity (`cadaster_year`). The complete convention for the whole project is in
the [exposure_database documentation](https://geomaticscaminosupm.github.io/exposure_database/naming.html).

## Implementing a cadaster

```python
from footprint_downloaders import CadasterSource, register_cadaster
from footprint_downloaders.schema import standardize

class SpainCadaster(CadasterSource):
    name = "cadaster_es"
    bounds = (-19, 27, 5, 44.5)
    def fetch(self, aoi, *, cache_dir=None, workers=4, verbose=False):
        gdf = ...  # polygons; optional cadaster_* attribute columns
        return standardize(gdf, self.name)

register_cadaster("ES", SpainCadaster())
```

Registered cadasters covering the AOI are used by the `cadaster` source, which
ranks first.

## Merging

Sources are processed best first. A lower-ranked footprint is dropped when its
overlap with already accepted footprints exceeds `overlap_threshold` (default
0.5%, i.e. any real overlap) of its own area or of the accepted footprint's area.
Overlapping footprints are deleted whole, never cropped. A source that only
covers part of the AOI, or a few scattered buildings, therefore just fills what
the better sources miss. If a source fails (network, no coverage) a warning is
issued and the others are still used.

## Being polite to servers

- Overture: one DuckDB query on a few files. The file index is cached per release.
- OSM: one PBF download per extract (cached in `~/.cache/footprint_downloaders`), no API calls.
- Microsoft: at most `workers` (default 4) concurrent downloads, cached.
- Pass `cache_dir=` to choose the cache location.

## Custom sources

Subclass `footprint_downloaders.Source`, set `name`/`quality`, implement
`fetch(aoi, ...)` and call `register_source(MySource())`.

## Development

```bash
uv sync --group docs   # plus: uv run sphinx-build -b html docs site
uv run pytest
```

Benchmarks on Mata Redonda (San José, Costa Rica, own dataset: 911 footprints):
Overture 819, OSM 737, Microsoft 515. Merged 855 (Overture 819 + Microsoft 36).

License: [EUPL-1.2](LICENSE). Full documentation: https://geomaticscaminosupm.github.io/footprint_downloaders/
