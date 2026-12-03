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
   * - ``cadaster``
     - 1 (best)
     - plug-in point: register your country's cadaster (none ships yet)
   * - ``overture``
     - 2
     - DuckDB over Overture's GeoParquet on S3 with bbox pushdown (a per-release file index is built once and cached)
   * - ``osm``
     - 3
     - Smallest `Geofabrik <https://download.geofabrik.de>`_ PBF covering the AOI, downloaded once and read locally with GDAL (no Overpass)
   * - ``vantor``
     - 4
     - only when you pass ``vantor=`` (your own file)
   * - ``gba``
     - 5
     - GlobalBuildingAtlas LoD1 polygons (CC BY-NC 4.0), only the tiles touching the AOI
   * - ``microsoft``
     - 6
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
GeoDataFrame in EPSG:4326 with ``id``, ``geometrySource`` and ``geometry``. ``gdf.attrs["source_counts"]`` tells how many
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

A better source can also say that there is *no* building somewhere. These areas veto footprints of **worse**
sources: a footprint is dropped when more than ``exclusion_overlap`` (default 50%) of its area lies inside them,
so a building that only touches a road corridor or borders a park is kept. A source never vetoes its own or better
footprints, and your own or cadaster footprints keep the top priority. Disable it with ``use_exclusions=False``.
A failing source only produces a warning.

:func:`~footprint_downloaders.exclusion_areas` returns the areas typed (``exclusionType``, ``exclusionSource``,
polygons):

.. list-table::
   :header-rows: 1
   :widths: 22 38 40

   * - ``exclusionType``
     - What it is
     - Detection
   * - ``water``
     - sea, lakes, rivers, canals, pools, fountains
     - polygons. Waterway lines buffered (river 12 m, canal 10 m, stream 3 m)
   * - ``wetland``, ``beach``, ``rock``
     - wetland and mangrove, sand and beach, bare rock
     - polygons
   * - ``park``, ``green``, ``playground``
     - parks and gardens, grass and meadows, playgrounds
     - polygons
   * - ``sports``
     - pitches, tracks, golf courses
     - polygons
   * - ``parking``
     - parking lots (not parking buildings)
     - polygons
   * - ``cemetery``, ``farmland``, ``plaza``, ``quarry``
     - cemeteries, farmland and orchards, plazas, quarries and landfills
     - polygons
   * - ``airfield``
     - runways, taxiways, aprons, helipads
     - polygons. Runway (45 m) and taxiway (20 m) lines
   * - ``road``
     - motorway to service roads
     - centrelines buffered to a corridor
   * - ``railway``
     - rail, light rail, tram
     - centrelines buffered to 7 m (light rail 6 m, tram 4.5 m)

Road corridors use the mapped ``width`` when it is a number, else ``lanes * 3 m`` when that is wider than the class
default, else the class default (motorway 12 m, primary 9 m, secondary 8 m, tertiary 7 m, residential 6 m,
service 3.5 m). Never more than 24 m. Footways, paths, cycleways, tracks and tunnels are not excluded, and
residential, commercial or industrial land use is not an exclusion (buildings stand there).

The tag-to-type mapping is data, in :data:`footprint_downloaders.exclusions.OSM_EXCLUSION_TYPES` and
:data:`~footprint_downloaders.exclusions.OVERTURE_EXCLUSION_TYPES`. Extend it, or switch a default off with
``None``, per source:

.. code-block:: python

    gdf = download_footprints(aoi, exclusion_types={
        "osm": {"landuse=military": "military", "leisure=park": None},
        "overture": {"land_use=residential": None},
    })

Keys are ``"key=value"`` (``"key=*"`` any value). A custom source implements
:meth:`~footprint_downloaders.Source.exclusion_layer` (typed) or
:meth:`~footprint_downloaders.Source.exclusion_areas` (a plain polygon, typed ``other``).

Being polite to servers
-----------------------

- Overture: one DuckDB query on a few files. The file index is cached per release.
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

On Mata Redonda (San José, Costa Rica, own dataset of 911 footprints):
Overture 819, OSM 737, Microsoft 515. Merged 855 (Overture 819 +
Microsoft 36).

Priority and your own footprints
--------------------------------

**Priority, best first:** your footprints, then the sources in the order of ``sources=[...]``. The default order is
``DEFAULT_ORDER``: ``cadaster``, ``overture``, ``osm``, ``vantor`` (only with ``vantor=``), ``gba``, ``microsoft``.
Pass your own list to change it or to leave sources out:

.. code-block:: python

    gdf = download_footprints(aoi, sources=["osm", "overture"])        # OSM first, then Overture
    gdf = download_footprints(aoi, sources=["overture", "microsoft"])  # skip OSM and GBA

**Your own footprints** (``user_footprints=``, a path or GeoDataFrame) rank first and are used **on their own by
default**: nothing is downloaded. To complete them with downloaded data, name the sources and choose ``fill_gaps``:

.. code-block:: python

    gdf = download_footprints(aoi, user_footprints="mine.gpkg")                       # only yours
    gdf = download_footprints(aoi, ["overture", "osm"], "mine.gpkg")                  # fill suspected gaps
    gdf = download_footprints(aoi, ["overture", "osm"], "mine.gpkg", fill_gaps=True)  # fill every free spot
    gdf = download_footprints(aoi, vantor="vantor.gpkg")                              # a Vantor file you own

.. list-table::
   :header-rows: 1
   :widths: 18 38 44

   * - ``fill_gaps``
     - Without your footprints
     - With your footprints and ``sources``
   * - ``"auto"`` (default)
     - like ``True``
     - adds downloaded footprints only in 250 m cells where the sources show clearly more buildings than your layer
   * - ``True``
     - adds lower-ranked footprints wherever they do not overlap
     - adds downloaded footprints wherever they do not overlap yours
   * - ``False``
     - only the best source
     - only your layer

- The result never contains overlapping polygons.
- **Ids:** your ``id`` column (or ``id_column=`` / ``user_id_column=``) is kept as strings. Blanks become
  ``user/<row>`` and repeats get a ``_2``, ``_3`` suffix. Downloaded footprints get ``<source>/<number>``.
- ``geometrySource`` of your own footprints is the values of your ``geometrySource`` (or ``source``) column when it
  has one, else ``user_survey`` (``user_source=`` renames it). A layer passed as ``vantor=`` is ``vantor``.
- Your other columns pass through unchanged. Old names are renamed with a warning (``cadastre_*`` to
  ``cadaster_*``, ``geometry_source`` to ``geometrySource``). ``user_column_map={"old": "new"}`` renames any other.
- ``attributes=True`` also returns the raw per-source attribute columns (``<source>_<quantity>``) that the other
  packages of the project read. The default result has only ``id``, ``geometrySource``, your columns and ``geometry``.

Implementing a cadaster
-----------------------

::

    from footprint_downloaders import CadasterSource, register_cadaster
    from footprint_downloaders.schema import standardize

    class SpainCadaster(CadasterSource):
        name = "cadaster_es"
        bounds = (-19, 27, 5, 44.5)
        def fetch(self, aoi, *, cache_dir=None, workers=4, verbose=False):
            gdf = ...  # polygons; optional cadaster_* attribute columns
            return standardize(gdf, self.name)

    register_cadaster("ES", SpainCadaster())

Registered cadasters covering the AOI are used by the ``cadaster`` source, which
ranks first.

Naming conventions
------------------

Column names, prefixes (``survey_``, ``cadaster_``, ...), priority lists and ids are described on the
:doc:`naming` page.

