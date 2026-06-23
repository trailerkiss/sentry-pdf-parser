#!/usr/bin/env python3
"""
End-to-end pipeline: extract data from the two storEDGE PDFs plus the
historical leaderboard Excel, merge into the data_schema.json shape,
and render the final HTML dashboard.

Usage:
    python3 main.py FACILITY_PDF MGMT_PDF HISTORY_XLSX TEMPLATE_HTML \\
        --week-ending 2026-05-23 --output output/leaderboard.html
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, datetime

from build_payload import build_full_payload
from extract_activity import extract_activity
from extract_economics import extract_economics
from extract_historical import extract_historical_portfolio_trend
from extract_leads import extract_leads
from extract_occupancy import extract_occupancy
from render_html import render_html

logger = logging.getLogger(__name__)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build the Sentry Self Storage weekly leaderboard HTML from PDFs."
    )
    parser.add_argument("facility_pdf", help="Path to FacilityComparison PDF")
    parser.add_argument("mgmt_pdf", help="Path to ManagementSummary PDF")
    parser.add_argument("history_xlsx", help="Path to Company_Leaderboard Excel file")
    parser.add_argument("template_html", help="Path to template.html")
    parser.add_argument(
        "--week-ending", required=True,
        help="Week-ending date in YYYY-MM-DD format, e.g. 2026-05-23",
    )
    parser.add_argument(
        "--output", default="output/leaderboard.html",
        help="Output HTML path (default: output/leaderboard.html)",
    )
    parser.add_argument("--verbose", action="store_true", help="Debug-level logging")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    try:
        week_ending = datetime.strptime(args.week_ending, "%Y-%m-%d").date()
    except ValueError as exc:
        logger.error("Invalid --week-ending value %r: %s", args.week_ending, exc)
        return 1

    try:
        logger.info("Extracting ACTIVITY data from %s", args.facility_pdf)
        activity = extract_activity(args.facility_pdf)

        logger.info("Extracting OCCUPANCY data from %s", args.facility_pdf)
        occupancy = extract_occupancy(args.facility_pdf)

        logger.info("Extracting ECONOMICS data from %s", args.facility_pdf)
        occ_sqft_by_store = {name: data["occ_sqft"] for name, data in occupancy.items()}
        economics = extract_economics(args.facility_pdf, occ_sqft_by_store)

        logger.info("Extracting LEADS data from %s", args.mgmt_pdf)
        leads = extract_leads(args.mgmt_pdf)

        logger.info("Extracting historical trend from %s", args.history_xlsx)
        historical = extract_historical_portfolio_trend(args.history_xlsx)

        logger.info("Building full payload")
        payload = build_full_payload(
            activity=activity, occupancy=occupancy, economics=economics,
            leads=leads, historical=historical, week_ending=week_ending,
        )

        logger.info("Rendering HTML from %s", args.template_html)
        html = render_html(args.template_html, payload)

        import os
        os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(html)

        logger.info("Done -- output written to %s (%d bytes)", args.output, len(html))
        return 0

    except Exception as exc:
        logger.error("Fatal error: %s", exc, exc_info=args.verbose)
        return 1


if __name__ == "__main__":
    sys.exit(main())
