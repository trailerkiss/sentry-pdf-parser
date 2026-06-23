"""Extract ACTIVITY table data (page 1) from FacilityComparison PDF."""

from __future__ import annotations

import logging
import subprocess

from constants import CANONICAL_STORE_NAMES, parse_int
from text_utils import extract_trailing_values, find_data_line, find_store_sections

logger = logging.getLogger(__name__)

# Column order in the ACTIVITY table, left to right, after NAME/GROUP(S):
# TOTAL, OPENED, RESERVED, CANCELLED, MOVE_INS, MOVE_OUTS, NET_RENTS, INSURANCE
_NUM_TRAILING_COLUMNS = 8
_COL_LEADS_TOTAL = 0
_COL_LEADS_OPENED = 1
_COL_MOVE_INS = 4
_COL_MOVE_OUTS = 5
_COL_NET_RENTS = 6


def get_page_text(pdf_path: str, page_number: int) -> str:
    """Extract layout-preserved text from a single PDF page (1-indexed)."""
    result = subprocess.run(
        ["pdftotext", "-layout", "-f", str(page_number), "-l", str(page_number),
         pdf_path, "-"],
        capture_output=True, text=True, check=True,
    )
    if not result.stdout.strip():
        raise ValueError(
            f"pdftotext returned empty text for page {page_number} of {pdf_path}. "
            f"PDF may be scanned/image-only or page number may be out of range."
        )
    return result.stdout


def extract_activity(pdf_path: str) -> dict[str, dict[str, int]]:
    """
    Extract weekly activity metrics for every store from the ACTIVITY
    table on page 1 of the FacilityComparison PDF.

    Returns {canonical_store_name: {"move_ins": int, "move_outs": int,
             "net_rents": int, "leads_total": int, "leads_opened": int}}

    Raises ValueError if any store is missing or any value fails to parse --
    this data feeds the leaderboard, so silent gaps are not acceptable.
    """
    text = get_page_text(pdf_path, page_number=1)
    sections = find_store_sections(text)

    results: dict[str, dict[str, int]] = {}
    for name in CANONICAL_STORE_NAMES:
        section = sections[name]
        line = find_data_line(section, _NUM_TRAILING_COLUMNS)
        values = extract_trailing_values(line, _NUM_TRAILING_COLUMNS)

        try:
            results[name] = {
                "move_ins": parse_int(values[_COL_MOVE_INS]),
                "move_outs": parse_int(values[_COL_MOVE_OUTS]),
                "net_rents": parse_int(values[_COL_NET_RENTS]),
                "leads_total": parse_int(values[_COL_LEADS_TOTAL]),
                "leads_opened": parse_int(values[_COL_LEADS_OPENED]),
            }
        except ValueError as exc:
            raise ValueError(
                f"Failed to parse ACTIVITY values for {name!r} from "
                f"line {line!r}: {exc}"
            ) from exc

    _validate_against_totals(text, results)
    return results


def _validate_against_totals(page_text: str, results: dict[str, dict[str, int]]) -> None:
    """
    Cross-check extracted per-store values against the page's own TOTALS
    row. This catches column-misalignment bugs immediately rather than
    letting silently-wrong numbers reach the dashboard.
    """
    totals_lines = [
        line for line in page_text.split("\n")
        if line.strip().startswith("TOTALS")
    ]
    if len(totals_lines) != 1:
        logger.warning(
            "Expected exactly 1 TOTALS line for cross-check, found %d -- "
            "skipping validation.", len(totals_lines)
        )
        return

    values = extract_trailing_values(totals_lines[0], _NUM_TRAILING_COLUMNS)
    expected_move_ins = parse_int(values[_COL_MOVE_INS])
    expected_net_rents = parse_int(values[_COL_NET_RENTS])

    actual_move_ins = sum(r["move_ins"] for r in results.values())
    actual_net_rents = sum(r["net_rents"] for r in results.values())

    if actual_move_ins != expected_move_ins:
        raise ValueError(
            f"Move-ins cross-check failed: summed {actual_move_ins} across "
            f"{len(results)} stores, but PDF TOTALS row says {expected_move_ins}. "
            f"A store's value was likely parsed incorrectly."
        )
    if actual_net_rents != expected_net_rents:
        raise ValueError(
            f"Net-rents cross-check failed: summed {actual_net_rents} across "
            f"{len(results)} stores, but PDF TOTALS row says {expected_net_rents}. "
            f"A store's value was likely parsed incorrectly."
        )
    logger.info(
        "ACTIVITY cross-check passed: move_ins=%d, net_rents=%d match PDF TOTALS",
        actual_move_ins, actual_net_rents,
    )
