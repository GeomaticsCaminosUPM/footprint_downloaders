Naming conventions
==================

How footprints and their columns are named. The same convention is used by every package of the project.

The pattern
-----------

Source columns are named ``<source>_<quantity>``.

.. list-table::
   :header-rows: 1
   :widths: 24 76

   * - Prefix (source)
     - Where the value comes from
   * - ``survey_``
     - your own **field survey**
   * - ``cadaster_``
     - the **cadaster** / land registry
   * - ``photo_``
     - photogrammetry: drone or aerial photos, DSM, point cloud, lidar (old name ``drone_``)
   * - ``vantor_``
     - Vantor; you provide the footprints or heights
   * - ``overture_``, ``osm_``, ``gba_``, ``microsoft_``
     - open datasets that are downloaded (Overture Maps, OpenStreetMap, Global Building Atlas, Microsoft)

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Suffix (quantity)
     - Meaning
   * - ``_height``
     - height in metres (values below 2 m are invalid)
   * - ``_n_floors``
     - count of floors (values below 1 are invalid)
   * - ``_year``
     - year of construction or last change
   * - ``_first_construction_year``, ``_last_modification_year``
     - first construction and last modification (cadaster)

Examples: ``survey_height``, ``survey_n_floors``, ``cadaster_n_floors``, ``cadaster_year``, ``photo_height``,
``vantor_height``. A prefix of your own works too (``lidar_height``): put it in a priority list and the package
uses it.

**Old and ambiguous names.** Old names are renamed with a warning: ``drone_height`` to ``photo_height``,
``catastro_*`` and ``cadastre_*`` to ``cadaster_*``, ``overture_num_floors`` to ``overture_n_floors``, ``osm_levels``
to ``osm_n_floors``. Ambiguous names such as ``height`` or ``num_floors`` are never guessed: map them, for example
``column_map={"height": "survey_height"}``.

Columns of the result
---------------------

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Column
     - Meaning
   * - ``id``
     - unique string id; your own ids are kept, downloaded ones are ``<source>/<number>``
   * - ``geometry_source``
     - the source that provided the footprint: ``cadaster``, ``overture``, ``osm``, ``vantor``, ``gba`` or ``microsoft``;
       for your own layer the values of its ``geometry_source`` (or ``source``) column when it has one, else
       ``user_survey`` (rename it with ``user_source=``); a layer passed as ``vantor=`` is ``vantor``
   * - ``<source>_height``, ``<source>_n_floors``
     - values the sources gave (``overture_height``, ``gba_height``, ``osm_n_floors``, ...). A footprint of a
       worse source that matches a better one donates them to it
   * - ``cadaster_year``, ``cadaster_first_construction_year``, ``cadaster_last_modification_year``
     - years from the cadaster
   * - other columns of your layer
     - kept as they are
   * - ``geometry``
     - polygons in EPSG:4326, never overlapping

``footprint_downloaders.HEIGHT_PRIORITY`` lists the height columns best first.

Source names
------------

Sources are called by name, in priority order: ``cadaster`` (plug-in), ``overture``, ``osm``, ``vantor``, ``gba``,
``microsoft``. ``"cadastre"``, ``"cadastral"`` and ``"catastro"`` are accepted spellings of ``cadaster``.

Priority lists
--------------

Footprints carry the columns; the lists that turn them into ``height`` and ``n_floors`` live in ``building_height``
(``height_priority=``, ``n_floors_priority=``). Defaults, **best source first**:

.. code-block:: text

   height_priority   = photo_height, cadaster_height, vantor_height, cadaster_n_floors, survey_height,
                       survey_n_floors, overture_height, overture_n_floors, osm_height, osm_n_floors,
                       gba_height, microsoft_height
   n_floors_priority = cadaster_n_floors, survey_n_floors, overture_n_floors, osm_n_floors

- A column in ``n_floors_priority`` **is a count of floors**; a column only in ``height_priority`` **is a height in
  metres**.
- ``height`` is the first valid column of ``height_priority``; a floor count that ranks there is multiplied by the
  floor height. ``height_source`` names the column used.
- ``n_floors`` is the first valid count of ``n_floors_priority``, else ``round(height / floor height)``
  (``n_floors_source = "height"``).
- The floor height is 2.9 m, or the median ``height / n_floors`` of at least 50 buildings with a reliable count and
  a reliable height (``good_n_floors``, ``good_heights``; never GBA, Microsoft, Overture or OSM).

Ids
---

A footprint layer you provide can have an ``id`` column (or name it with ``id_column="refcat"``; an existing
``id`` is then kept as ``id_original``). Your ids are kept as strings; blanks become ``user/<row>`` and repeated
ids get a ``_2``, ``_3`` suffix. Downloaded footprints get ``<source>/<number>``. Ids stay unique after merging.

