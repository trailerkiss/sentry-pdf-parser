"""
Shared text-parsing utilities for storEDGE PDF reports.

Core problem these utilities solve: `pdftotext -layout` preserves column
alignment well, but storEDGE's PD4ML renderer wraps overflowing cell text
onto adjacent physical lines. Two distinct wrapping behaviors were observed
and confirmed against the May 23, 2026 reports:

1. A long GROUP(S) or address value wraps, but the facility NAME and its
   numeric data stay together on one line. Example:
       (blank)                         Schulman Group, Rosemurgy Properties,
       Sentry Self Storage - Deerfield Beach    9   5   3   1   2   3   -1   286
       (blank)                         Swanson District

2. A long facility NAME itself wraps across two lines, with the numeric
   data row sandwiched in between with NO name text on it at all:
       Your Storage Place - North San Antonio - San
                            Affleck Group, Turner District   6   2   2   2   5   1   4   141
       Pedro

Because of case 2, we cannot reliably reconstruct facility names from
column position alone. Instead we anchor on the known canonical store
list and slice the page text into per-store sections between consecutive
name occurrences.
"""

from __future__ import annotations

import logging
import re

from constants import (
    CANONICAL_STORE_NAMES,
    NUMERIC_TOKEN_PATTERN,
    build_trailing_numeric_pattern,
    normalize_store_name,
)

logger = logging.getLogger(__name__)


_MAX_WRAP_LOOKAHEAD_LINES = 6  # how far past a prefix line to search for the suffix


def _line_start_offsets(lines: list[str]) -> list[int]:
    """Char offset (into the joined-by-\\n text) where each line begins."""
    offsets = [0]
    for line in lines[:-1]:
        offsets.append(offsets[-1] + len(line) + 1)  # +1 for the '\n'
    return offsets


def _find_name_anchor_line(name: str, lines: list[str]) -> int:
    """
    Find the line index where `name`'s section should start.

    Two cases, checked in order:
    1. Common case -- some line, once left-stripped, STARTS WITH `name`
       (the name may be followed by more content on the same line: group
       text, address, numeric data -- all the non-wrapped-name cases).
    2. Wrapped name -- the name itself is split across two lines with
       arbitrary OTHER content (e.g. a full data row) physically between
       them. We detect this by finding a line whose stripped content is
       EXACTLY a proper prefix of `name` (i.e. that line contains nothing
       but part of the name), then searching forward up to
       `_MAX_WRAP_LOOKAHEAD_LINES` lines for a line whose stripped content
       equals the remaining suffix of `name`.

    Returns the index of the line where the name STARTS (the prefix line
    in the wrapped case), since that's the correct section boundary --
    everything from here belongs to this store, including the data row
    that sits between the two name fragments.
    """
    # Pass 1: name appears at the start of some line (most common case --
    # covers both "name alone on a line" and "name followed by group/data").
    for i, line in enumerate(lines):
        if line.lstrip().startswith(name):
            return i

    # Pass 2: wrapped match -- prefix line now, suffix line found shortly after.
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped == name:
            continue
        if not name.startswith(stripped):
            continue
        remainder = name[len(stripped):].strip()
        if not remainder:
            continue
        lookahead_end = min(i + 1 + _MAX_WRAP_LOOKAHEAD_LINES, len(lines))
        for j in range(i + 1, lookahead_end):
            if lines[j].strip() == remainder:
                logger.debug(
                    "Name %r wrapped: prefix %r at line %d, suffix %r at line %d",
                    name, stripped, i, remainder, j,
                )
                return i

    raise ValueError(
        f"Store name not found (tried exact match and wrapped-name "
        f"detection): {name!r}. The report layout or facility list may "
        f"have changed -- check the PDF manually before trusting any "
        f"extracted data."
    )


def find_store_sections(full_text: str) -> dict[str, str]:
    """
    Split `full_text` into one chunk per canonical store name.

    Returns dict of {canonical_name: text_chunk}, where text_chunk spans
    from the start of that store's name occurrence to the start of the
    next store's name occurrence (or end of text for the last store).
    Handles facility names that wrap across two physical lines with a
    data row sandwiched between them (see module docstring).

    Raises ValueError if any canonical store name cannot be located, or
    if the resulting section count doesn't match the canonical list --
    both are signals that the report layout changed and this parser
    needs to be reviewed before trusting its output.
    """
    lines = full_text.split("\n")
    offsets = _line_start_offsets(lines)

    anchors: list[tuple[str, int]] = []  # (name, char_offset)
    for name in CANONICAL_STORE_NAMES:
        line_idx = _find_name_anchor_line(name, lines)
        anchors.append((name, offsets[line_idx]))

    anchors.sort(key=lambda a: a[1])

    sections: dict[str, str] = {}
    for i, (name, start) in enumerate(anchors):
        end = anchors[i + 1][1] if i + 1 < len(anchors) else len(full_text)
        sections[name] = full_text[start:end]

    if len(sections) != len(CANONICAL_STORE_NAMES):
        raise ValueError(
            f"Expected {len(CANONICAL_STORE_NAMES)} store sections, "
            f"got {len(sections)}. Some names may have collided onto the "
            f"same anchor line -- check for duplicate or near-duplicate "
            f"names in CANONICAL_STORE_NAMES."
        )

    return sections


# Every storEDGE report page ends with summary rows that match the same
# trailing-numeric-value pattern as real data rows. These must be excluded
# explicitly -- the last store's section on each page runs to end-of-text
# and would otherwise pick these up as false data-line candidates.
_SUMMARY_ROW_PREFIXES = ("AVERAGES", "TOTALS")


def find_data_line(section_text: str, num_trailing_values: int) -> str:
    """
    Within a single store's text section, find the one line that ends in
    exactly `num_trailing_values` numeric tokens (the actual data row).

    This is the line containing the store's metrics -- it may or may not
    also contain the store's name (see module docstring, case 1 vs case 2).
    Summary rows (AVERAGES, TOTALS) are excluded since the last store's
    section on a page runs to end-of-text and would otherwise include them.

    Raises ValueError if zero or more than one such line is found, since
    either case means our assumptions about the report layout are wrong
    and silently guessing would produce incorrect data.
    """
    pattern = build_trailing_numeric_pattern(num_trailing_values)
    candidate_lines = [
        line for line in section_text.split("\n")
        if pattern.search(line)
        and not line.strip().startswith(_SUMMARY_ROW_PREFIXES)
    ]

    if not candidate_lines:
        raise ValueError(
            f"No data line found with {num_trailing_values} trailing "
            f"numeric values in section:\n{section_text[:300]!r}"
        )
    if len(candidate_lines) > 1:
        raise ValueError(
            f"Found {len(candidate_lines)} candidate data lines "
            f"(expected exactly 1) with {num_trailing_values} trailing "
            f"values. Lines: {candidate_lines!r}"
        )

    return candidate_lines[0]


def extract_trailing_values(line: str, num_values: int) -> list[str]:
    """
    Extract the last `num_values` whitespace-separated numeric tokens
    from `line`, as raw strings (caller parses them with the appropriate
    parse_money / parse_percent / parse_int helper from constants.py).
    """
    pattern = build_trailing_numeric_pattern(num_values)
    match = pattern.search(line)
    if not match:
        raise ValueError(
            f"Could not extract {num_values} trailing values from line: {line!r}"
        )
    tokens = match.group(1).split()
    if len(tokens) != num_values:
        raise ValueError(
            f"Expected {num_values} tokens, parsed {len(tokens)} from "
            f"matched text {match.group(1)!r} in line: {line!r}"
        )
    return tokens


def find_numeric_token_spans(line: str) -> list[tuple[int, int, str]]:
    """
    Find every whitespace-bounded numeric token in `line`, with positions.

    Returns list of (start_index, end_index, token_text) tuples in
    left-to-right order. Used for lines containing two side-by-side
    tables (e.g. ManagementSummary's RENTAL ACTIVITY / TOP LEAD SOURCES
    layout), where simple "last N tokens" logic isn't enough -- we need
    to know exactly where one table's numbers end and the label text for
    the next table begins.
    """
    return [(m.start(), m.end(), m.group()) for m in NUMERIC_TOKEN_PATTERN.finditer(line)]
