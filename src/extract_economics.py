"""Extract ECONOMICS table data (page 3) from FacilityComparison PDF."""

from __future__ import annotations

import logging

from constants import CANONICAL_STORE_NAMES, parse_money, parse_percent
from extract_activity import get_page_text
from text_utils import extract_trailing_values, find_data_line, find_store_sections

logger = logging.getLogger(__name__)

# ECONOMICS table columns after NAME, left to right:
# RENT, POTENTIAL, ECON_OCC, 11-30, 31-60, 61-90, 91+, ALL, OVER_30
_NUM_TRAILING_COLUMNS = 9
_COL_RENT = 0
_COL_ECON_OCC = 2
_COL_AR_11_30 = 3
_COL_AR_31_60 = 4
_COL_AR_61_90 = 5
_COL_AR_91_PLUS = 6
_COL_ALL_PCT = 7  # "ALL" column under DELINQUENCY -- portfolio AR % goal metric


def extract_economics(
    pdf_path: str,
    occ_sqft_by_store: dict[str, float],
) -> dict[str, dict[str, float]]:
    """
    Extract rent, dpsf (rent / occ_sqft), econ_occ, totalAR, ar91, and
    arPct for every store from the ECONOMICS table on page 3.

    `occ_sqft_by_store` comes from extract_occupancy() -- dpsf requires
    dividing this page's RENT by page 2's OCC (sqft) value, per spec.

    Returns {canonical_store_name: {"rent": float, "dpsf": float,
             "econ_occ": float, "total_ar": float, "ar91": float,
             "ar_pct": float}}
    """
    text = get_page_text(pdf_path, page_number=3)
    sections = find_store_sections(text)

    results: dict[str, dict[str, float]] = {}
    for name in CANONICAL_STORE_NAMES:
        section = sections[name]
        line = find_data_line(section, _NUM_TRAILING_COLUMNS)
        values = extract_trailing_values(line, _NUM_TRAILING_COLUMNS)

        try:
            rent = parse_money(values[_COL_RENT])
            econ_occ = parse_percent(values[_COL_ECON_OCC])
            ar_11_30 = parse_money(values[_COL_AR_11_30])
            ar_31_60 = parse_money(values[_COL_AR_31_60])
            ar_61_90 = parse_money(values[_COL_AR_61_90])
            ar_91_plus = parse_money(values[_COL_AR_91_PLUS])
            ar_pct = parse_percent(values[_COL_ALL_PCT])
        except ValueError as exc:
            raise ValueError(
                f"Failed to parse ECONOMICS values for {name!r} from "
                f"line {line!r}: {exc}"
            ) from exc

        if name not in occ_sqft_by_store:
            raise ValueError(
                f"{name!r} missing from occ_sqft_by_store -- "
                f"extract_occupancy() must run before extract_economics()."
            )
        occ_sqft = occ_sqft_by_store[name]
        if occ_sqft == 0:
            raise ValueError(
                f"occ_sqft is zero for {name!r} -- cannot compute dpsf "
                f"(division by zero). Check page 2 extraction."
            )
        dpsf = round(rent / occ_sqft, 4)

        total_ar = round(ar_11_30 + ar_31_60 + ar_61_90 + ar_91_plus, 2)

        results[name] = {
            "rent": rent,
            "dpsf": dpsf,
            "econ_occ": econ_occ,
            "total_ar": total_ar,
            "ar91": ar_91_plus,
            "ar_pct": ar_pct,
        }

    _validate_against_totals(text, results)
    return results


def _validate_against_totals(text: str, results: dict[str, dict[str, float]]) -> None:
    """Cross-check summed rent and AR91 against the page's own TOTALS row."""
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
    expected_rent = parse_money(values[_COL_RENT])
    expected_ar91 = parse_money(values[_COL_AR_91_PLUS])

    actual_rent = round(sum(r["rent"] for r in results.values()), 2)
    actual_ar91 = round(sum(r["ar91"] for r in results.values()), 2)

    # Allow a small tolerance for floating point rounding across 26 stores.
    if abs(actual_rent - expected_rent) > 0.50:
        raise ValueError(
            f"Rent cross-check failed: summed {actual_rent} across "
            f"{len(results)} stores, but PDF TOTALS row says {expected_rent}."
        )
    if abs(actual_ar91 - expected_ar91) > 0.50:
        raise ValueError(
            f"AR91 cross-check failed: summed {actual_ar91} across "
            f"{len(results)} stores, but PDF TOTALS row says {expected_ar91}."
        )
    logger.info(
        "ECONOMICS cross-check passed: rent=$%.2f, ar91=$%.2f match PDF TOTALS",
        actual_rent, actual_ar91,
    )
