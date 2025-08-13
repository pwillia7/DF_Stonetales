"""
StoneTales package
===================

StoneTales is a modular toolkit for generating richly formatted stories from
Dwarf Fortress legends data.  The project is structured as a Python package
with several submodules that handle API communication, data preparation,
large–language–model (LLM) interactions and document composition.  This
``__init__`` file exposes a minimal public surface so that callers can
import the high‑level client and compose utilities directly from the top
package.

See the individual modules for detailed documentation and examples.
"""

from .dfst_client import DFStorytellerClient  # noqa: F401
from .data_prep import build_timeline, group_arcs, score_event  # noqa: F401