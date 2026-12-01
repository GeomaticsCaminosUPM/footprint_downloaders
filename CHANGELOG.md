# Changelog

## Unreleased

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
