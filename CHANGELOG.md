# Changelog

## Unreleased

- BREAKING: the `source` column is now `geometry_source`. Downloaded footprints are `cadaster`, `overture`, `osm`, `vantor`, `gba` or `microsoft`; your own layer keeps the values of its `geometry_source` (or legacy `source`) column and otherwise is `user_survey` (new `user_source=` on `load_user_footprints` / `download_footprints`); a layer passed as `vantor=` is `vantor`.

- `survey_year`, `survey_first_construction_year` and `survey_last_modification_year` are normalized like the cadaster years.

- New docs page **Naming conventions** (`docs/naming.rst`, top-level in the sidebar) and a `## Naming conventions` cell in the example notebook: source prefixes (`survey_`, `cadaster_`, `photo_`, `vantor_`, `overture_`, `osm_`, `gba_`, `microsoft_`), quantities (`_height`, `_n_floors`, `_year`), result columns, priority lists and ids.

- `load_user_footprints(..., id_column=)` / `download_footprints(..., user_id_column=)`: your ids are kept, blanks become `user/<row>`, repeats get a `_2` suffix, and ids stay unique after merging. Column naming convention documented.

- Example notebook: the first code cell after the install defines `OUTPUT = Path("output")` and every file the notebook writes (cache, `footprints.gpkg`, `footprints_map.html`) goes below it, so a new project only needs that one name changed. No hard-coded output paths or city names in file names.
- Fix: Overture road-tunnel filter used the DuckDB lambda arrow (`x -> ...`), rejected by recent DuckDB, so the Overture exclusion areas silently failed; it now uses a lambda-free expression.
- Example notebook rewritten: short numbered steps and plots per source (counts, coverage, sizes), non-building areas, merge diagnostics (kept / vetoed / overlap), overlap check, user-layer demo, gpkg and 3D map with topics.
- Overlapping footprints: the worse-source footprint is deleted whole, never cropped (`overlap_threshold` default 0.005).
- Better sources veto worse footprints: land a better source maps as non-building (parks, parking, pitches, water, roads...) drops worse-source footprints that lie mostly (> `exclusion_overlap`, 0.5) inside it. New `Source.exclusion_areas` hook (Overture, OSM, cadaster plug-in), `use_exclusions` and `exclusion_overlap` arguments.
- New `user_footprints`, `vantor`, `fill_gaps` ('auto'|True|False) and `user_column_map` arguments of `download_footprints`; `fill=` removed.
- New sources: GlobalBuildingAtlas (`gba`), Vantor (user data), `cadaster` plug-in point (`CadasterSource`, `register_cadaster`).
- Output never overlaps; lower-ranked heights are transferred onto matching footprints (IoU > 0.5).
- Breaking: columns `height`, `num_floors`, `building_class` replaced by `<source>_height` / `<source>_n_floors`; legacy user column names normalized (`drone_height` -> `photo_height`).

## 0.1.0

- Initial release.
