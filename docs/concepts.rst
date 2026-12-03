Concepts
========

Sources and ranking
-------------------

.. list-table::
   :header-rows: 1
   :widths: 15 10 75

   * - Source
     - Rank
     - How it is read
   * - ``overture``
     - 1 (best)
     - DuckDB over Overture's GeoParquet on S3 with bbox pushdown (a per-release file index is built once and cached)
   * - ``osm``
     - 2
     - Smallest `Geofabrik <https://download.geofabrik.de>`_ PBF covering the AOI, downloaded once and read locally with GDAL (no Overpass)
   * - ``microsoft``
     - 3
     - Microsoft Global ML Building Footprints, only the quadkey files touching the AOI

Usage
-----

.. code-block:: python

    from footprint_downloaders import download_footprints

    gdf = download_footprints("aoi.gpkg")                      # all sources, best first, gaps filled
    gdf = download_footprints(bbox, sources="overture")         # one source
    gdf = download_footprints(polygon, sources=["osm", "microsoft"], clip=True)

``aoi`` can be a shapely geometry (EPSG:4326), a GeoDataFrame (any CRS), a
``(minx, miny, maxx, maxy)`` bbox or a vector file path. The result is a
GeoDataFrame in EPSG:4326 with ``id, geometry_source``, per-source height columns and ``geometry``; ``gdf.attrs["source_counts"]`` tells how many
came from each source.

Command line:

.. code-block:: bash

    footprint-downloaders aoi.gpkg -o footprints.gpkg --sources overture osm

Merging
-------

Sources are processed best first. A lower-ranked footprint is dropped when
its overlap with already accepted footprints exceeds ``overlap_threshold``
(default 0.5%, i.e. any real overlap) of its own area or of the accepted
footprint's area. Overlapping footprints are deleted whole, never cropped. A source
that only covers part of the AOI, or a few scattered buildings, therefore
just fills what the better sources miss. If a source fails (network, no
coverage) a warning is issued and the others are still used.

Non-building areas of better sources
------------------------------------

A better source can also say that there is *no* building somewhere. Overture
and OSM expose the land they map as parks, grass, pitches, playgrounds,
parking lots, plazas, cemeteries, water, wetland, runways, and road and rail
corridors (centrelines buffered by class; tunnels skipped). A footprint of a
**worse** source (for example Microsoft or GBA) is dropped when more than
``exclusion_overlap`` (default 50%) of its area lies in such land mapped by any
**better** source; it is only added when no better source suggests there is
nothing there. Residential, commercial or industrial land use is not an
exclusion, a source never vetoes its own or better footprints, and user or
cadaster footprints keep the top priority. Disable it with
``use_exclusions=False``. A source that implements
:meth:`~footprint_downloaders.Source.exclusion_areas` (optional; the cadaster
plug-in too) takes part automatically; failures only produce a warning.

Being polite to servers
-----------------------

- Overture: one DuckDB query on a few files; the file index is cached per release.
- OSM: one PBF download per extract (cached in ``~/.cache/footprint_downloaders``), no API calls.
- Microsoft: at most ``workers`` (default 4) concurrent downloads, cached.
- Pass ``cache_dir=`` to choose the cache location.

Custom sources
--------------

Subclass :class:`footprint_downloaders.Source`, set ``name`` and ``quality``,
implement ``fetch(aoi, ...)`` and call
:func:`~footprint_downloaders.register_source` with an instance.

Benchmark
---------

On Mata Redonda (San José, Costa Rica; own dataset of 911 footprints):
Overture 819, OSM 737, Microsoft 515; merged 855 (Overture 819 +
Microsoft 36).

Priority, user data and heights
-------------------------------

Order: user footprints, ``cadaster`` (plug-in, none implemented), ``overture``,
``osm``, ``vantor`` (only if you pass ``vantor=``), ``gba`` (GlobalBuildingAtlas,
CC BY-NC 4.0), ``microsoft``.

::

    gdf = download_footprints(aoi, user_footprints="mine.gpkg", fill_gaps="auto")
    gdf = download_footprints(aoi, vantor="vantor.gpkg")   # adds vantor_height

- The result never contains overlapping polygons.
- A lower-ranked footprint matching a better one (IoU > 0.5) donates its height
  columns (``gba_height``, ``microsoft_height``, ...) to it instead of being added.
- ``fill_gaps=True`` adds lower-ranked footprints wherever free; ``False`` only
  completes heights; ``"auto"`` (default) behaves like ``True`` without user data
  and, with user data, only adds footprints in 250 m grid cells where downloaded
  sources have clearly more buildings than the user layer.
- ``geometry_source`` of your own footprints is the values of your ``geometry_source`` (or ``source``) column when it has one, else ``user_survey`` (``user_source=`` renames it); a layer passed as ``vantor=`` is ``vantor``.
- Output columns: ``id, geometry_source``, the per-source value columns present
  (``photo_height, cadaster_height, vantor_height, cadaster_n_floors,
  survey_height, survey_n_floors, overture_height, overture_n_floors, osm_height,
  osm_n_floors, gba_height,
  microsoft_height, cadaster_year``, ...), other user columns, ``geometry``.
  ``footprint_downloaders.HEIGHT_PRIORITY`` lists the height columns best first
  (the ``overture_*``/``osm_*`` columns sit between ``survey_n_floors`` and ``gba_height``).
- User columns with legacy names (``drone_height`` -> ``photo_height``,
  ``catastro_*`` -> ``cadaster_*``) are renamed with a warning; ambiguous ones
  (``height``, ``num_floors``) are not, pass ``user_column_map={"height": "survey_height"}``.

Implementing a cadaster
-----------------------

::

    from footprint_downloaders import CadasterSource, register_cadaster
    from footprint_downloaders.schema import standardize

    class SpainCadaster(CadasterSource):
        name = "cadaster_es"
        bounds = (-19, 27, 5, 44.5)
        def fetch(self, aoi, *, cache_dir=None, workers=4, verbose=False):
            gdf = ...  # polygons; optional cadaster_height / cadaster_n_floors / cadaster_year
            return standardize(gdf, self.name)

    register_cadaster("ES", SpainCadaster())

Registered cadasters covering the AOI are used by the ``cadaster`` source, which
ranks first.

Naming conventions
------------------

Column names, prefixes (``survey_``, ``cadaster_``, ...), priority lists and ids are described on the
:doc:`naming` page.

