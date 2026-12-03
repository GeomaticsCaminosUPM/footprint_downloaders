footprint_downloaders
=====================

**Fast building-footprint downloads (Overture, OSM, GBA, Microsoft...) with ranked
gap filling for any area of interest.**

``footprint_downloaders`` downloads building footprints for an AOI from
several open sources, ranks them by quality and merges them so that better
sources win and worse ones only fill the gaps. Developed by the `Advanced
Geomatics group (AGA) <https://blogs.upm.es/aga/en/>`_ at the Universidad
Politécnica de Madrid. Source code:
`github.com/GeomaticsCaminosUPM/footprint_downloaders
<https://github.com/GeomaticsCaminosUPM/footprint_downloaders>`_.

.. image:: https://colab.research.google.com/assets/colab-badge.svg
   :target: https://colab.research.google.com/github/GeomaticsCaminosUPM/footprint_downloaders/blob/main/examples/san_francisco_panama.ipynb
   :alt: Open in Colab

Quick start
-----------

.. code-block:: bash

   pip install git+https://github.com/GeomaticsCaminosUPM/footprint_downloaders

.. code-block:: python

   from footprint_downloaders import download_footprints

   gdf = download_footprints("aoi.gpkg")   # best sources first, gaps filled

See :doc:`installation`, :doc:`concepts`, :doc:`examples` and
:doc:`api/index`.

.. toctree::
   :maxdepth: 2
   :caption: Contents

   installation
   concepts
   naming
   api/index
   examples
   citation
   license

Indices
-------

* :ref:`genindex`
* :ref:`modindex`
