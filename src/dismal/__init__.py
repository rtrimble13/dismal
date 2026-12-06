"""dismal - one command-line client and Python library for U.S. economic data APIs.

``dismal`` bundles three sources behind one command and one package:

- :mod:`dismal.bls` - the U.S. Bureau of Labor Statistics Public Data API
- :mod:`dismal.bea` - the U.S. Bureau of Economic Analysis Data API
- :mod:`dismal.fred` - FRED, the Federal Reserve Bank of St. Louis database

Each source keeps its own typed client (``dismal.bls.BLSClient``,
``dismal.bea.BEAClient``, ``dismal.fred.FREDClient``) and its own CLI subcommand
(``dismal bls ...``, ``dismal bea ...``, ``dismal fred ...``). Code shared by all
sources lives in :mod:`dismal.core`.
"""

from __future__ import annotations

#: The version of this package, and the only place it is written (ADR 0021).
#: ``pyproject.toml`` reads this line (hatch's ``path`` version source); a pull
#: request that changes what ships raises it with ``make bump``.
__version__ = "0.2.1"

SOURCES: tuple[str, ...] = ("bls", "bea", "fred")
"""The data sources bundled in this package, in the order the CLI lists them."""

__all__ = ["SOURCES", "__version__"]
