"""
Extract PORTFOLIO-LEVEL historical trend data from Company_Leaderboard_2026.xlsx.

IMPORTANT STRUCTURAL NOTE: each sheet in this workbook is NOT a flat
per-store table. It contains several INDEPENDENT leaderboards side by
side, each with its own "Property" name column, sorted by a different
metric. Proof: in any given row, the column-0 "leads" leaderboard and
the column-10 "sq.ft. occupancy" leaderboard name completely different
stores -- the row position is a RANK within that metric's own sort
order, not a shared store identity across column groups.

Because of this, **per-store** historical values (e.g. "this store's
occupancy 12 weeks ago") cannot be reliably reconstructed from this
file without risking pairing one store's name with a different store's
metric value.

What CAN be safely extracted: portfolio-wide aggregates (sums/averages
across an entire column). Order doesn't matter for a sum or an average,
so these are correct regardless of the per-row name misalignment. Most
of these are even pre-computed by the spreadsheet itself in row 32
("Total ..." / "Total Average ..." labels), which we use directly in
preference to re-deriving them.

SECOND IMPORTANT NOTE: the AR aging threshold changed mid-year. Sheets
from Jan 5 - Feb 28, 2026 report "120+ AR $"; sheets from Mar 9, 2026
onward report "91+ AR $" (matching the FacilityComparison PDF's current
column). Mixing these into one trend line would misrepresent the data,
so only the "91+" sheets are included in the returned series.
"""

from __future__ import annotations

import logging
import re

import openpyxl

logger = logging.getLogger(__name__)

# Column positions confirmed by direct inspection of multiple sheets
# (earliest, middle, latest) -- see module docstring for why these are
# the ONLY columns safe to read in aggregate.
_COL_SQFT_OCC = 11       # fraction, e.g. 0.9753 -> 97.53%
_COL_DPSF = 12           # $ per sq ft, no pre-computed total available
_COL_AR_PCT = 22         # fraction, e.g. 0.0204 -> 2.04%
_COL_AR_91_PLUS = 23     # dollars -- header text varies, see below
_COL_TOTAL_AR = 24       # dollars

_DATA_ROW_FIRST = 4
_DATA_ROW_LAST = 29      # inclusive; 26 stores
_TOTALS_ROW = 32

_EXPECTED_DATA_ROW_COUNT = _DATA_ROW_LAST - _DATA_ROW_FIRST + 1
assert _EXPECTED_DATA_ROW_COUNT == 26

_AR91_HEADER_TEXT = "91+ AR $"
_AR120_HEADER_TEXT = "120+ AR $"


def _parse_sheet_name_to_date_label(sheet_name: str) -> tuple[str, int, int]:
    """
    Parse a sheet name like '52626' or '1526' into a short date label
    ('5/26') plus (month, day) for chronological sorting.

    Sheet names are MDYY or MDDYY (year always 2 digits, month always
    1 digit in this dataset since all sheets fall in Jan-Sep). The last
    2 characters are always the year; the remainder splits into month
    (1 digit) + day (1 or 2 digits).
    """
    if not re.fullmatch(r"\d{4,5}", sheet_name):
        raise ValueError(
            f"Sheet name {sheet_name!r} doesn't match expected digit-only "
            f"format (e.g. '52626', '1526')."
        )

    remainder = sheet_name[:-2]  # strip 2-digit year
    month = int(remainder[0])
    day = int(remainder[1:])

    if not (1 <= month <= 12):
        raise ValueError(f"Parsed invalid month {month} from sheet name {sheet_name!r}")
    if not (1 <= day <= 31):
        raise ValueError(f"Parsed invalid day {day} from sheet name {sheet_name!r}")

    return f"{month}/{day}", month, day


def _get_ar91_header(ws) -> str:
    """Read the AR-aging-bucket header label so we can filter by threshold."""
    header_row = list(ws.iter_rows(min_row=1, max_row=1, values_only=True))[0]
    value = header_row[_COL_AR_91_PLUS]
    if value is None:
        raise ValueError(
            f"Expected a header label at column {_COL_AR_91_PLUS} (AR aging "
            f"bucket), found None. Sheet layout may have changed."
        )
    return str(value).strip()


def _extract_portfolio_aggregates_for_sheet(ws) -> dict[str, float]:
    """
    Pull portfolio-wide aggregates for one sheet.

    Uses the spreadsheet's own pre-computed row-32 totals where available
    (sqft occ, AR%, AR91+, total AR) since those are the source of truth.
    Computes the average $/sqft ourselves since no pre-computed total
    exists for it -- safe to average since column order doesn't affect
    a simple mean.
    """
    totals_row = list(ws.iter_rows(min_row=_TOTALS_ROW, max_row=_TOTALS_ROW, values_only=True))[0]

    sqft_occ_fraction = totals_row[_COL_SQFT_OCC]
    ar_pct_fraction = totals_row[_COL_AR_PCT]
    ar_91_total = totals_row[_COL_AR_91_PLUS]
    total_ar = totals_row[_COL_TOTAL_AR]

    for label, value in [
        ("sqft_occ", sqft_occ_fraction), ("ar_pct", ar_pct_fraction),
        ("ar_91", ar_91_total), ("total_ar", total_ar),
    ]:
        if value is None or not isinstance(value, (int, float)):
            raise ValueError(
                f"Expected numeric value for {label} in totals row "
                f"{_TOTALS_ROW}, got {value!r}."
            )

    dpsf_values = []
    for row in ws.iter_rows(min_row=_DATA_ROW_FIRST, max_row=_DATA_ROW_LAST, values_only=True):
        dpsf = row[_COL_DPSF]
        if isinstance(dpsf, (int, float)):
            dpsf_values.append(dpsf)

    if len(dpsf_values) != _EXPECTED_DATA_ROW_COUNT:
        raise ValueError(
            f"Expected {_EXPECTED_DATA_ROW_COUNT} numeric $/sqft values in "
            f"rows {_DATA_ROW_FIRST}-{_DATA_ROW_LAST}, found {len(dpsf_values)}. "
            f"Sheet layout may have changed."
        )

    return {
        "port_sq": round(sqft_occ_fraction * 100, 2),
        "port_dp": round(sum(dpsf_values) / len(dpsf_values), 4),
        "port_total_ar": round(total_ar, 2),
        "port_ar91": round(ar_91_total, 2),
        "port_arpc": round(ar_pct_fraction * 100, 2),
    }


def extract_historical_portfolio_trend(xlsx_path: str) -> dict[str, list]:
    """
    Extract portfolio-level historical trend arrays from every sheet in
    the workbook that uses the "91+ AR $" aging threshold (the same
    threshold used by the current FacilityComparison PDF), sorted
    chronologically.

    Returns:
        {
            "HDATES": ["3/9", "3/16", ..., "5/26"],
            "PORT_SQ": [...],
            "PORT_DP": [...],
            "PORT_TOTAL_AR": [...],
            "PORT_AR91": [...],
            "PORT_ARPC": [...],
        }
    All arrays are the same length and in the same chronological order.

    Sheets using the older "120+ AR $" threshold are excluded entirely
    (not just from PORT_AR91) to keep all parallel arrays referring to
    the same consistent set of weeks.
    """
    wb = openpyxl.load_workbook(xlsx_path, data_only=True)

    included: list[tuple[int, int, str, dict[str, float]]] = []  # (month, day, label, aggregates)
    excluded_count = 0

    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        ar_header = _get_ar91_header(ws)

        if ar_header == _AR120_HEADER_TEXT:
            excluded_count += 1
            continue
        if ar_header != _AR91_HEADER_TEXT:
            raise ValueError(
                f"Sheet {sheet_name!r} has unexpected AR header {ar_header!r} "
                f"(expected {_AR91_HEADER_TEXT!r} or {_AR120_HEADER_TEXT!r}). "
                f"Sheet layout may have changed."
            )

        label, month, day = _parse_sheet_name_to_date_label(sheet_name)
        aggregates = _extract_portfolio_aggregates_for_sheet(ws)
        included.append((month, day, label, aggregates))

    if excluded_count:
        logger.warning(
            "Excluded %d sheet(s) using the old '%s' AR threshold -- "
            "historical trend starts from the first '%s' sheet to avoid "
            "mixing incompatible AR aging definitions.",
            excluded_count, _AR120_HEADER_TEXT, _AR91_HEADER_TEXT,
        )
    if not included:
        raise ValueError(
            f"No sheets found using the '{_AR91_HEADER_TEXT}' threshold -- "
            f"cannot build a historical trend."
        )

    included.sort(key=lambda item: (item[0], item[1]))

    result = {
        "HDATES": [item[2] for item in included],
        "PORT_SQ": [item[3]["port_sq"] for item in included],
        "PORT_DP": [item[3]["port_dp"] for item in included],
        "PORT_TOTAL_AR": [item[3]["port_total_ar"] for item in included],
        "PORT_AR91": [item[3]["port_ar91"] for item in included],
        "PORT_ARPC": [item[3]["port_arpc"] for item in included],
    }

    logger.info(
        "Historical trend: %d weeks, %s to %s",
        len(included), result["HDATES"][0], result["HDATES"][-1],
    )
    return result
