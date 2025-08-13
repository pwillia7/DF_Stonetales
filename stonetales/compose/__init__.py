"""Document composition utilities for StoneTales.

The ``compose`` subpackage contains functions for turning structured
story content into richly formatted documents.  Currently it focuses
on HTML output using Jinja2 templates.  Future versions may add
Markdown and PDF generation.
"""

from .html import compose_html  # noqa: F401