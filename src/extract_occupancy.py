"""Extract OCCUPANCY table data (page 2) from FacilityComparison PDF."""

from __future__ import annotations

import logging

from constants import CANONICAL_STORE_NAMES, parse_int, parse_money, parse_percent
from extract_activity import get_page_text
from text_utils import extract_trailing_values, find_data_line, find_store_sections

logger = logging.getLogger(__name__)

# OCCUPANCY table columns after NAME, left to right:
# UNRENT, COMP, RESERVED, VACANT, OCCUPIED, TOTAL(units), %OCC(units),
# OCC(sqft), TOTAL(sqft), %OCC(sqft), OCC(PME), CHANGE
_NUM_TRAILING_COLUMNS = 12
_COL_UNRENT = 0
_COL_VACANT = 3
_COL_OCCUPIED = 4
_COL_TOTAL_UNITS = 5
_COL_UNIT_PCT_OCC = 6
_COL_OCC_SQFT = 7        # "OCC" under SQUARE FEET
_COL_TOTAL_SQFT = 8
_COL_SQFT_PCT_OCC = 9    # "% OCC" under SQUARE FEET (the 2nd %OCC column)


def extract_occupancy(pdf_path: str) -> dict[str, dict[str, float]]:
    """
    Extract occupancy metrics for every store from the OCCUPANCY table
    on page 2 of the FacilityComparison PDF.

    Returns {canonical_store_name: {"unrent": int, "vacant_units": int,
             "occupied_units": int, "total_units": int, "unit_pct_occ": float,
             "occ_sqft": float, "total_sqft": float, "sqft_pct_occ": float}}
    """
    text = get_page_text(pdf_path, page_number=2)
    sections = find_store_sections(text)

    results: dict[str, dict[str, float]] = {}
    for name in CANONICAL_STORE_NAMES:
        section = sections[name]
        line = find_data_line(section, _NUM_TRAILING_COLUMNS)
        values = extract_trailing_values(line, _NUM_TRAILING_COLUMNS)

        try:
            unrent = parse_int(values[_COL_UNRENT])
            vacant_units = parse_int(values[_COL_VACANT])
            occupied_units = parse_int(values[_COL_OCCUPIED])
            total_units = parse_int(values[_COL_TOTAL_UNITS])
            unit_pct_occ = parse_percent(values[_COL_UNIT_PCT_OCC])
            occ_sqft = parse_money(values[_COL_OCC_SQFT].lstrip("$"))
            total_sqft = parse_money(values[_COL_TOTAL_SQFT].lstrip("$"))
            sqft_pct_occ = parse_percent(values[_COL_SQFT_PCT_OCC])
        except ValueError as exc:
            raise ValueError(
                f"Failed to parse OCCUPANCY values for {name!r} from "
                f"line {line!r}: {exc}"
            ) from exc

        if not (0 <= sqft_pct_occ <= 100):
            raise ValueError(
                f"sqft_pct_occ for {name!r} is {sqft_pct_occ}, outside "
                f"valid 0-100 range. Column alignment may be wrong."
            )
        if total_units < occupied_units:
            raise ValueError(
                f"{name!r}: occupied_units ({occupied_units}) exceeds "
                f"total_units ({total_units}). Column alignment may be wrong."
            )

        results[name] = {
            "unrent": unrent,
            "vacant_units": vacant_units,
            "occupied_units": occupied_units,
            "total_units": total_units,
            "unit_pct_occ": unit_pct_occ,
            "occ_sqft": occ_sqft,
            "total_sqft": total_sqft,
            "sqft_pct_occ": sqft_pct_occ,
        }

    _validate_unrent_against_totals(text, results)
    return results


def _validate_unrent_against_totals(text: str, results: dict[str, dict[str, float]]) -> None:
    """Cross-check summed unrent against the page's own TOTALS row."""
    totals_lines = [
        line for line in text.split("\n")
        if line.strip().startswith("TOTALS")
    ]
    if len(totals_lines) != 1:
        logger.warning(
            "Expected exactly 1 TOTALS line for cross-check, found %d -- "
            "skipping validation.", len(totals_lines)
        )
        return

    values = extract_trailing_values(totals_lines[0], _NUM_TRAILING_COLUMNS)
    expected_unrent = parse_int(values[_COL_UNRENT])
    actual_unrent = sum(r["unrent"] for r in results.values())

    if actual_unrent != expected_unrent:
        raise ValueError(
            f"Unrent cross-check failed: summed {actual_unrent} across "
            f"{len(results)} stores, but PDF TOTALS row says {expected_unrent}."
        )
    logger.info("OCCUPANCY cross-check passed: unrent=%d matches PDF TOTALS", actual_unrent)
