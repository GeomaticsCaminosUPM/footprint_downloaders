Installation
============

.. code-block:: bash

    pip install git+https://github.com/GeomaticsCaminosUPM/footprint_downloaders
    # or with uv
    uv add git+https://github.com/GeomaticsCaminosUPM/footprint_downloaders

Dependencies: ``duckdb``, ``geopandas``, ``numpy``, ``pandas``, ``pyarrow``,
``pyogrio``, ``requests``, ``shapely``.

Optional, for the example notebook: ``fancymaps`` and ``ipykernel``
(``pip install "footprint-downloaders[examples]"``).

Development
-----------

.. code-block:: bash

    uv sync
    uv run pytest

Build these docs (needs `pandoc <https://pandoc.org>`_ for the notebook):

.. code-block:: bash

    uv sync --group docs
    uv run sphinx-build -b html docs site
