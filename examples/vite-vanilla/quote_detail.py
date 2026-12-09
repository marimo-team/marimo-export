from __future__ import annotations

from pathlib import Path

import anywidget
import traitlets


class QuoteDetail(anywidget.AnyWidget):
    """Display one selectable quote series from synchronized price rows."""

    _esm = Path(__file__).parent / "src" / "quote-detail.js"
    _css = Path(__file__).parent / "src" / "quote-detail.css"

    rows = traitlets.List(traitlets.Dict(), default_value=[]).tag(sync=True)
    symbol = traitlets.Unicode("").tag(sync=True)


__all__ = ["QuoteDetail"]
