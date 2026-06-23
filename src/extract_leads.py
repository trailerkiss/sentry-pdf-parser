"""
Extract MTD lead totals from the TOP LEAD SOURCES table in the
ManagementSummary PDF.

This document has a quirk not present in FacilityComparison: each store's
"TOP LEAD SOURCES" table sits side-by-side with a "RENTAL ACTIVITY" table
on the SAME physical lines (two tables sharing one line of text). Example:

    Move Ins      0   11   55    Walk In                              0   10   50
    Move Outs     0   12   78    Referral                             0   1    6
    Reservations  0   1    3     Google                               0   0    0
    Transfers     0   1    13    Online Marketing Service - ... Google 0   0    0
              NET RENTALS  0  -1  -23   Online Marketing Service - ... Walk In 0  0  0
                                                                       Other     0   0   0

The left table (RENTAL ACTIVITY) always has exactly 5 known row labels.
The right table (TOP LEAD SOURCES) has a variable number of rows (5-8
seen in practice) depending on which lead sources that store used.

Strategy: for each line in the TOP LEAD SOURCES block, find all numeric
tokens with their positions. The LAST 3 numeric tokens are always the
right table's (today, MTD, YTD) values for that source row. If there are
6 numeric tokens total, the first 3 belong to the left table and the
SOURCE NAME is the text strictly between token #3 and token #4. If there
are only 3 numeric tokens, the left table has no row on this line, and
the SOURCE NAME is everything before the first token.
"""

from __future__ import annotations

import logging
import re

from constants import CANONICAL_STORE_NAMES, parse_int
from extract_activity import get_page_text
from text_utils import find_numeric_token_spans, find_store_sections

logger = logging.getLogger(__name__)

_SECTION_START_MARKER = "TOP LEAD SOURCES"
_SECTION_END_MARKER = "AMOUNT DUE BY OLDEST CHARGE"
_RIGHT_TABLE_TRAILING_VALUES = 3  # today, MTD, YTD

# The RENTAL ACTIVITY table (left side) always has exactly these 5 row
# labels. When that table's row count and the TOP LEAD SOURCES table's
# row count diverge (which happens whenever a source name wraps onto an
# extra line -- see module docstring), a left-table row can end up alone
# on a line with no right-table counterpart. Such a line still has 3
# trailing numeric tokens and would otherwise be misread as a phantom
# lead source named e.g. "NET RENTALS". These must be excluded.
_LEFT_TABLE_ROW_LABELS = frozenset({
    "MOVE INS", "MOVE OUTS", "RESERVATIONS", "TRANSFERS", "NET RENTALS",
})


# Each store's page header includes a "LEADS SUMMARY" box with its own
# independently-rendered MTD total, on a line shaped like:
#   "                11                       90.91% MTD"
# This gives us a free, independent cross-check against the TOP LEAD
# SOURCES column sum -- if they disagree, something is parsed wrong.
_LEADS_SUMMARY_TOTAL_PATTERN = re.compile(r"^\s*(\d+)\s+[\d,]+\.\d+%\s+MTD\s*$")


def _find_leads_summary_total(section_text: str) -> int | None:
    """
    Find the independent MTD leads TOTAL from the LEADS SUMMARY box.
    Returns None if not found (logged as a warning, not a hard failure,
    since this is a supplementary cross-check, not the primary source).
    """
    # Only search the header area, before the RENTAL ACTIVITY table --
    # the YTD line has the same shape but ends in "YTD" not "MTD" so it
    # won't match, but scoping narrowly avoids any other accidental match.
    header_end = section_text.find(_SECTION_START_MARKER)
    header = section_text[:header_end] if header_end != -1 else section_text

    for line in header.split("\n"):
        match = _LEADS_SUMMARY_TOTAL_PATTERN.match(line)
        if match:
            return int(match.group(1))
    return None


def get_full_document_text(pdf_path: str) -> str:
    """Extract layout-preserved text for the entire ManagementSummary PDF."""
    import subprocess
    result = subprocess.run(
        ["pdftotext", "-layout", pdf_path, "-"],
        capture_output=True, text=True, check=True,
    )
    if not result.stdout.strip():
        raise ValueError(f"pdftotext returned empty text for {pdf_path}")
    return result.stdout


def _parse_lead_source_line(line: str) -> tuple[str, int] | None:
    """
    Parse one line from the TOP LEAD SOURCES block.

    Returns (source_name, mtd_value) or None if the line has no
    right-table data on it (e.g. blank lines, section headers).
    """
    spans = find_numeric_token_spans(line)
    if len(spans) < _RIGHT_TABLE_TRAILING_VALUES:
        return None

    # Last 3 numeric tokens are always this row's (today, MTD, YTD).
    right_tokens = spans[-_RIGHT_TABLE_TRAILING_VALUES:]
    mtd_token = right_tokens[1][2]  # (start, end, text) -- middle of the 3

    # Text strictly between the end of whatever comes before the right
    # table's first value, and the start of that first value, is the name.
    name_end = right_tokens[0][0]

    if len(spans) >= _RIGHT_TABLE_TRAILING_VALUES * 2:
        # Left table also has a row on this line -- name starts after
        # the left table's 3rd (last) value.
        left_tokens = spans[: _RIGHT_TABLE_TRAILING_VALUES]
        name_start = left_tokens[-1][1]
    else:
        # No left-table row on this line -- name is everything from the
        # start of the line.
        name_start = 0

    source_name = line[name_start:name_end].strip()
    if not source_name:
        return None

    # Guard against a left-table-only row (no right-side counterpart on
    # this line) being misread as a phantom lead source -- see the
    # _LEFT_TABLE_ROW_LABELS docstring above for why this happens.
    if len(spans) == _RIGHT_TABLE_TRAILING_VALUES and source_name.upper() in _LEFT_TABLE_ROW_LABELS:
        return None

    try:
        mtd_value = parse_int(mtd_token)
    except ValueError:
        return None

    return source_name, mtd_value


def extract_leads(pdf_path: str) -> dict[str, int]:
    """
    Extract MTD lead totals (sum of all sources) for every store.

    Returns {canonical_store_name: mtd_leads_total}

    Raises ValueError if any store's TOP LEAD SOURCES block cannot be
    found, or if the summed total doesn't match the report's own
    "LEADS SUMMARY ... TOTAL" MTD figure for that store (cross-check).
    """
    full_text = get_full_document_text(pdf_path)
    sections = find_store_sections(full_text)

    results: dict[str, int] = {}
    for name in CANONICAL_STORE_NAMES:
        section = sections[name]
        mtd_total = _extract_mtd_total_for_section(name, section)
        results[name] = mtd_total

    logger.info(
        "Extracted MTD leads for %d stores, portfolio total: %d",
        len(results), sum(results.values()),
    )
    return results


def _extract_mtd_total_for_section(store_name: str, section: str) -> int:
    """Find and sum the TOP LEAD SOURCES MTD column within one store's section."""
    start_idx = section.find(_SECTION_START_MARKER)
    if start_idx == -1:
        raise ValueError(
            f"'{_SECTION_START_MARKER}' not found in section for {store_name!r}. "
            f"Report layout may have changed."
        )

    end_idx = section.find(_SECTION_END_MARKER, start_idx)
    if end_idx == -1:
        # Last store in the document may not have a clean end marker if
        # the section runs to end-of-file; fall back to a generous slice.
        logger.warning(
            "'%s' not found after TOP LEAD SOURCES for %r -- using "
            "remainder of section.", _SECTION_END_MARKER, store_name,
        )
        end_idx = len(section)

    block = section[start_idx:end_idx]

    total = 0
    rows_found = 0
    for line in block.split("\n"):
        parsed = _parse_lead_source_line(line)
        if parsed is None:
            continue
        source_name, mtd_value = parsed
        # Skip the header row itself ("SOURCE ... 05/23/2026 MTD YTD")
        if source_name.upper() == "SOURCE":
            continue
        total += mtd_value
        rows_found += 1

    if rows_found == 0:
        raise ValueError(
            f"No lead source rows parsed for {store_name!r} -- "
            f"TOP LEAD SOURCES table may be empty or layout changed."
        )

    expected_total = _find_leads_summary_total(section)
    if expected_total is None:
        logger.warning(
            "%s: could not find LEADS SUMMARY cross-check value -- "
            "proceeding with unverified total=%d", store_name, total,
        )
    elif total != expected_total:
        raise ValueError(
            f"Leads cross-check failed for {store_name!r}: summed "
            f"{total} from TOP LEAD SOURCES rows, but the LEADS SUMMARY "
            f"box on the same page says {expected_total}. A row was "
            f"likely misparsed (e.g. a wrapped source name swallowing "
            f"or duplicating a value)."
        )
    else:
        logger.debug(
            "%s: leads cross-check passed (%d matches LEADS SUMMARY box)",
            store_name, total,
        )

    logger.debug("%s: %d lead source rows, MTD total=%d", store_name, rows_found, total)
    return total
