# footprint_downloaders

[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/GeomaticsCaminosUPM/footprint_downloaders/blob/main/examples/san_francisco_panama.ipynb) [![Docs](https://img.shields.io/badge/docs-GitHub%20Pages-blue)](https://geomaticscaminosupm.github.io/footprint_downloaders/)

Fast building-footprint downloads for any area of interest (AOI), from several
open sources, automatically ranked by quality and merged so that better sources
win and worse ones only fill the gaps.

| Source | Rank | How it is read |
|---|---|---|
| `overture` | 1 (best) | DuckDB over Overture's GeoParquet on S3 with bbox pushdown (a per-release file index is built once and cached) |
| `osm` | 2 | Smallest [Geofabrik](https://download.geofabrik.de) PBF covering the AOI, downloaded once and read locally with GDAL (no Overpass) |
| `microsoft` | 3 | Microsoft Global ML Building Footprints, only the quadkey files touching the AOI |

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
GeoDataFrame in EPSG:4326 with `id, source`, per-source height columns and `geometry` (see below); `gdf.attrs["source_counts"]` tells how many came from each source.

CLI:

```bash
footprint-downloaders aoi.gpkg -o footprints.gpkg --sources overture osm
```

## Priority, user data and heights

Order: user footprints, `cadaster` (plug-in, none implemented), `overture`,
`osm`, `vantor` (only if you pass `vantor=`), `gba` (GlobalBuildingAtlas,
CC BY-NC 4.0), `microsoft`.

```python
gdf = download_footprints(aoi, user_footprints="mine.gpkg", fill_gaps="auto")
gdf = download_footprints(aoi, vantor="vantor.gpkg")   # adds vantor_height
```

- The result never contains overlapping polygons.
- A worse source never adds a footprint where a better source maps a non-building area
  (park, parking lot, pitch, water, road...): `use_exclusions=True` (default),
  `exclusion_overlap=0.5`.
- A lower-ranked footprint matching a better one (IoU > 0.5) donates its height
  columns (`gba_height`, `microsoft_height`, ...) to it instead of being added.
- `fill_gaps=True` adds lower-ranked footprints wherever free; `False` only
  completes heights; `"auto"` (default) behaves like `True` without user data
  and, with user data, only adds footprints in 250 m grid cells where downloaded
  sources have clearly more buildings than the user layer.
- Output columns: `id, source`, the per-source value columns present
  (`photo_height, cadaster_height, vantor_height, cadaster_n_floors,
  survey_height, survey_n_floors, overture_height, overture_n_floors, osm_height,
  osm_n_floors, gba_height,
  microsoft_height, cadaster_year`, ...), other user columns, `geometry`.
  `footprint_downloaders.HEIGHT_PRIORITY` lists the height columns best first
  (the `overture_*`/`osm_*` columns sit between `survey_n_floors` and `gba_height`).
- User columns with legacy names (`drone_height` -> `photo_height`,
  `catastro_*` -> `cadaster_*`) are renamed with a warning; ambiguous ones
  (`height`, `num_floors`) are not, pass `user_column_map={"height": "survey_height"}`.

## Implementing a cadaster

```python
from footprint_downloaders import CadasterSource, register_cadaster
from footprint_downloaders.schema import standardize

class SpainCadaster(CadasterSource):
    name = "cadaster_es"
    bounds = (-19, 27, 5, 44.5)
    def fetch(self, aoi, *, cache_dir=None, workers=4, verbose=False):
        gdf = ...  # polygons; optional cadaster_height / cadaster_n_floors / cadaster_year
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

- Overture: one DuckDB query on a few files; the file index is cached per release.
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

Benchmarks on Mata Redonda (San José, Costa Rica; own dataset: 911 footprints):
Overture 819, OSM 737, Microsoft 515; merged 855 (Overture 819 + Microsoft 36).

License: [EUPL-1.2](LICENSE). Full documentation: https://geomaticscaminosupm.github.io/footprint_downloaders/
