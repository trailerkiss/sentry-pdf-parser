"""
Constants shared across all Sentry PDF extraction modules.

The 26 canonical store names below are the ground truth for matching
facility names extracted from PDF text. storEDGE PDFs occasionally wrap
long facility names across multiple lines, so we never trust raw text
positioning alone -- we always anchor on these known names.
"""

from __future__ import annotations

import re

# Canonical store names, in the order they appear in FacilityComparison
# page 1 (ACTIVITY table). This list must contain exactly 26 entries --
# the validation layer in each extractor checks this invariant.
CANONICAL_STORE_NAMES: list[str] = [
    "A Perfect Storage",
    "A-AAA Storage - Houston Storage",
    "Adamo Storage",
    "BoxVault Self Storage",
    "Champion Self Storage - Palatka",
    "Champion Self Storage - Ruskin",
    "Federal Highway Self Storage",
    "Mission Bay Self Storage",
    "My Keep Self Storage - Grayson",
    "Northwest Orlando Storage",
    "Sentry Self Storage - Coral Springs",
    "Sentry Self Storage - Deerfield Beach",
    "Sentry Self Storage - Hollywood",
    "Sentry Self Storage - Lake Worth Beach",
    "Sentry Self Storage - Miami",
    "Sentry Self Storage - North Boca Raton",
    "West Boca Self Storage",
    "Your Extra Storage Cedar Bluff",
    "Your Extra Storage Halls",
    "Your Extra Storage Powell",
    "Your Storage Place - Houston - Gulf Fwy",
    "Your Storage Place - Houston - Northwest Freeway",
    "Your Storage Place - Houston - Westheimer",
    "Your Storage Place - North San Antonio - San Pedro",
    "Your Storage Place - San Antonio - Fredericksburg Rd.",
    "Your Storage Place - San Antonio - Perrin Beitel Rd.",
]

EXPECTED_STORE_COUNT = len(CANONICAL_STORE_NAMES)
assert EXPECTED_STORE_COUNT == 26, (
    f"CANONICAL_STORE_NAMES must contain exactly 26 entries, "
    f"found {EXPECTED_STORE_COUNT}. Did someone edit this list?"
)

# A "data line" in storEDGE PDFs (extracted with `pdftotext -layout`) is a
# physical text line that ends with N whitespace-separated numeric tokens.
# Numbers may be:
#   - plain integers:        7, -23, 0
#   - thousands-separated:   4,743
#   - currency:               $51,247.50  or  ($2,500.00)  (negative in parens)
#   - percentages:           85.16%
# This single regex piece matches any one of those token shapes.
_NUMERIC_TOKEN = r"\(?\$?-?[\d,]+(?:\.\d+)?%?\)?"

# Public, whitespace-bounded version for position-based token scanning
# (used when a line contains two side-by-side tables, e.g. ManagementSummary's
# RENTAL ACTIVITY / TOP LEAD SOURCES layout -- see extract_leads.py).
NUMERIC_TOKEN_PATTERN = re.compile(rf"(?<!\S){_NUMERIC_TOKEN}(?!\S)")


def build_trailing_numeric_pattern(n: int) -> re.Pattern[str]:
    """
    Build a regex that matches a line ending in exactly `n` numeric tokens.

    Used to find the data row associated with a facility, regardless of
    whether the facility name or group/address text wrapped onto adjacent
    lines (see text_utils.py for how wrapping is handled).
    """
    if n < 1:
        raise ValueError(f"n must be >= 1, got {n}")
    tokens = r"\s+".join([_NUMERIC_TOKEN] * n)
    return re.compile(rf"({tokens})\s*$")


def normalize_store_name(raw: str) -> str:
    """
    Collapse whitespace and strip a raw extracted name string.

    Does NOT attempt to fix line-wrapping -- that's handled upstream by
    matching against CANONICAL_STORE_NAMES directly. This just tidies
    spacing artifacts from layout-preserving text extraction.
    """
    return re.sub(r"\s+", " ", raw).strip()


def parse_money(token: str) -> float:
    """
    Parse a currency-formatted token into a float.

    Handles: "$51,247.50", "($2,500.00)" (parens = negative), "0.00", "-23"
    """
    token = token.strip()
    is_negative = token.startswith("(") and token.endswith(")")
    cleaned = token.strip("()$").replace(",", "")
    if not cleaned:
        raise ValueError(f"Cannot parse money value from empty token: {token!r}")
    value = float(cleaned)
    return -value if is_negative else value


def parse_percent(token: str) -> float:
    """Parse a percentage token like '85.16%' into a float (85.16)."""
    token = token.strip().rstrip("%")
    if not token:
        raise ValueError(f"Cannot parse percent value from empty token")
    return float(token.replace(",", ""))


def parse_int(token: str) -> int:
    """Parse an integer token, handling thousands separators and negatives."""
    token = token.strip()
    is_negative = token.startswith("(") and token.endswith(")")
    cleaned = token.strip("()").replace(",", "")
    if not cleaned:
        raise ValueError(f"Cannot parse int value from empty token: {token!r}")
    value = int(float(cleaned))  # float() first in case of stray ".0"
    return -value if is_negative else value
