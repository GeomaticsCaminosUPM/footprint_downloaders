# Changelog

## Unreleased

- BREAKING: columns are camelCase: `geometry_source` is now `geometrySource` (old names are accepted with a warning). The default result only has `id`, `geometrySource`, your own columns and `geometry`. The raw per-source attribute columns (`<source>_<quantity>`, e.g. `cadaster_nFloors`) are returned only with the new `attributes=True`, which the other packages of the project use. `ATTRIBUTE_COLUMNS` lists the known ones.
- BREAKING: `user_footprints` without `sources` are used on their own (nothing is downloaded). Pass `sources=[...]` and `fill_gaps` to complete them. Priority and `fill_gaps` documented.
- Typed non-building areas: new `exclusion_areas(aoi)` returning `exclusionType` / `exclusionSource` polygons (`water`, `wetland`, `beach`, `park`, `green`, `sports`, `playground`, `parking`, `cemetery`, `farmland`, `plaza`, `airfield`, `quarry`, `rock`, `road`, `railway`), `Source.exclusion_layer`, and `exclusion_types=` to extend or switch off the tag-to-type tables (`OSM_EXCLUSION_TYPES`, `OVERTURE_EXCLUSION_TYPES`). Road, railway, waterway and runway centrelines are buffered by class, mapped `width` or `lanes` (limit 24 m). Overture rail classes (`standard_gauge`...) are now buffered too.

- BREAKING: the `source` column is now `geometrySource`. Downloaded footprints are `cadaster`, `overture`, `osm`, `vantor`, `gba` or `microsoft`. Your own layer keeps the values of its `geometry_source` (or legacy `source`) column and otherwise is `user_survey` (new `user_source=` on `load_user_footprints` / `download_footprints`). A layer passed as `vantor=` is `vantor`.

- `load_user_footprints(..., id_column=)` / `download_footprints(..., user_id_column=)`: your ids are kept, blanks become `user/<row>`, repeats get a `_2` suffix, and ids stay unique after merging. Column naming convention documented.

- Example notebook: the first code cell after the install defines `OUTPUT = Path("output")` and every file the notebook writes (cache, `footprints.gpkg`, `footprints_map.html`) goes below it, so a new project only needs that one name changed. No hard-coded output paths or city names in file names.
- Fix: Overture road-tunnel filter used the DuckDB lambda arrow (`x -> ...`), rejected by recent DuckDB, so the Overture exclusion areas silently failed. It now uses a lambda-free expression.
- Example notebook rewritten: short numbered steps and plots per source (counts, coverage, sizes), non-building areas, merge diagnostics (kept / vetoed / overlap), overlap check, user-layer demo, gpkg and 3D map with topics.
- Overlapping footprints: the worse-source footprint is deleted whole, never cropped (`overlap_threshold` default 0.005).
- Better sources veto worse footprints: land a better source maps as non-building (parks, parking, pitches, water, roads...) drops worse-source footprints that lie mostly (> `exclusion_overlap`, 0.5) inside it. New `Source.exclusion_areas` hook (Overture, OSM, cadaster plug-in), `use_exclusions` and `exclusion_overlap` arguments.
- New `user_footprints`, `vantor`, `fill_gaps` ('auto'|True|False) and `user_column_map` arguments of `download_footprints`. `fill=` removed.
- New sources: GlobalBuildingAtlas (`gba`), Vantor (user data), `cadaster` plug-in point (`CadasterSource`, `register_cadaster`).

## 0.1.0

- Initial release.
