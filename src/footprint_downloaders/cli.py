"""Command line: ``footprint-downloaders AOI -o out.gpkg``."""

from __future__ import annotations

import argparse

from .api import download_footprints


def main(argv=None) -> None:
    p = argparse.ArgumentParser(
        prog="footprint-downloaders",
        description="Download building footprints for an AOI.",
    )
    p.add_argument(
        "aoi",
        help="Vector file with the AOI polygon, or 'minx,miny,maxx,maxy' (EPSG:4326)",
    )
    p.add_argument(
        "-o", "--output", required=True, help="Output file (.gpkg, .parquet, .geojson)"
    )
    p.add_argument(
        "-s",
        "--sources",
        nargs="+",
        help="Sources in priority order (default: all, by quality)",
    )
    p.add_argument("--user-footprints", help="Vector file ranking above all sources")
    p.add_argument("--vantor", help="Vantor footprints file you own")
    p.add_argument(
        "--fill-gaps", choices=["auto", "true", "false"], default="auto",
        help="Add lower-ranked footprints in free areas (default: auto)",
    )
    p.add_argument("--attributes", action="store_true", help="Also write the raw per-source attribute columns")
    p.add_argument("--clip", action="store_true", help="Clip footprints to the AOI")
    p.add_argument("--cache-dir")
    a = p.parse_args(argv)
    aoi = tuple(float(v) for v in a.aoi.split(",")) if a.aoi.count(",") == 3 else a.aoi
    gdf = download_footprints(
        aoi,
        a.sources,
        a.user_footprints,
        vantor=a.vantor,
        fill_gaps={"auto": "auto", "true": True, "false": False}[a.fill_gaps],
        attributes=a.attributes,
        clip=a.clip,
        cache_dir=a.cache_dir,
    )
    gdf.to_parquet(a.output) if a.output.endswith(".parquet") else gdf.to_file(a.output)
    print(f"wrote {len(gdf)} footprints to {a.output}")


if __name__ == "__main__":
    main()
