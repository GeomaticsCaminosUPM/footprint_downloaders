Naming
======

Columns of the result
---------------------

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Column
     - Meaning
   * - ``id``
     - unique string id. Your own ids are kept, downloaded ones are ``<source>/<number>``
   * - ``geometrySource``
     - the source that provided the footprint: ``cadaster``, ``overture``, ``osm``, ``vantor``, ``gba`` or
       ``microsoft``. For your own layer the values of its ``geometrySource`` (or ``source``) column when it has
       one, else ``user_survey`` (rename it with ``user_source=``). A layer passed as ``vantor=`` is ``vantor``
   * - other columns of your layer
     - kept as they are
   * - ``geometry``
     - polygons in EPSG:4326, never overlapping
   * - ``exclusionType``, ``exclusionSource``
     - only in :func:`~footprint_downloaders.exclusion_areas`: the type of non-building area (``water``, ``park``,
       ``parking``, ``road``, ``railway``...) and the source that mapped it

Words are joined in camelCase and an underscore only separates a source prefix from the quantity
(``cadaster_year``). Old names are renamed with a warning: ``cadastre_*`` and ``catastro_*`` to ``cadaster_*``,
``geometry_source`` to ``geometrySource``.

The complete convention for the whole project (prefixes, remote-sensing columns, priority lists) lives in the
`exposure_database documentation <https://geomaticscaminosupm.github.io/exposure_database/naming.html>`_.

Source names
------------

Sources are called by name, in priority order: ``cadaster`` (plug-in), ``overture``, ``osm``, ``vantor``, ``gba``,
``microsoft``. ``"cadastre"``, ``"cadastral"`` and ``"catastro"`` are accepted spellings of ``cadaster``.

Ids
---

A footprint layer you provide can have an ``id`` column (or name it with ``id_column="refcat"``, an existing
``id`` is then kept as ``id_original``). Your ids are kept as strings. Blanks become ``user/<row>`` and repeated
ids get a ``_2``, ``_3`` suffix. Downloaded footprints get ``<source>/<number>``. Ids stay unique after merging.
