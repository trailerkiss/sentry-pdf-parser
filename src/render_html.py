"""Inject the data payload into template.html at the // %%INJECT_DATA%% marker."""

from __future__ import annotations

import json
import logging

logger = logging.getLogger(__name__)

_INJECTION_MARKER = "// %%INJECT_DATA%%"


def render_html(template_path: str, payload: dict) -> str:
    """
    Read the HTML template and replace the injection marker with JS
    const declarations for every top-level key in `payload`.

    Raises ValueError if the marker (as a standalone line, not the
    mention of it inside a comment elsewhere in the template) cannot be
    found exactly once -- a silent no-op injection would ship a blank
    dashboard.
    """
    with open(template_path, "r", encoding="utf-8") as f:
        template = f.read()

    bounded_marker = f"\n{_INJECTION_MARKER}\n"
    occurrences = template.count(bounded_marker)
    if occurrences != 1:
        raise ValueError(
            f"Expected exactly 1 standalone occurrence of {_INJECTION_MARKER!r} "
            f"(bounded by newlines), found {occurrences}. The template may "
            f"have changed, or the marker is embedded in a comment that "
            f"would falsely match a naive (unbounded) search."
        )

    const_block = "\n".join(
        f"const {key} = {json.dumps(value, separators=(',', ':'))};"
        for key, value in payload.items()
        if key != "PORT_ANN"  # template derives this itself from PORT_DP
    )

    html = template.replace(bounded_marker, f"\n{const_block}\n")

    logger.info("Rendered HTML: %d bytes", len(html))
    return html
