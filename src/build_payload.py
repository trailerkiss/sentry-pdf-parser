"""
Merge ACTIVITY, OCCUPANCY, ECONOMICS, and LEADS extraction results into
the exact payload shape defined in data_schema.json.
"""

from __future__ import annotations

import logging
from datetime import date

from constants import CANONICAL_STORE_NAMES

logger = logging.getLogger(__name__)


def build_store_records(
    activity: dict[str, dict],
    occupancy: dict[str, dict],
    economics: dict[str, dict],
    leads: dict[str, int],
) -> dict[str, dict]:
    """
    Build the STORES dict matching data_schema.json's StoreRecord shape
    for every canonical store, merging all four extraction sources.

    Raises ValueError if any store is missing from any source -- a
    partial merge would silently produce an incomplete or misleading
    leaderboard.
    """
    stores: dict[str, dict] = {}

    for name in CANONICAL_STORE_NAMES:
        for source_name, source in [
            ("activity", activity), ("occupancy", occupancy),
            ("economics", economics), ("leads", leads),
        ]:
            if name not in source:
                raise ValueError(f"{name!r} missing from {source_name} extraction results")

        a = activity[name]
        o = occupancy[name]
        e = economics[name]
        store_leads = leads[name]

        closing_ratio = (
            round(a["move_ins"] / store_leads * 100, 1) if store_leads > 0 else None
        )

        stores[name] = {
            "sqftOcc": o["sqft_pct_occ"],
            "unitOcc": o["unit_pct_occ"],
            "econOcc": e["econ_occ"],
            "rent": e["rent"],
            "totalSqFt": o["total_sqft"],
            "occSqFt": o["occ_sqft"],
            "dpsf": e["dpsf"],
            "ann": round(e["dpsf"] * 12, 2),
            "unrent": o["unrent"],
            "moveIns": a["move_ins"],
            "moveOuts": a["move_outs"],
            "netRentals": a["net_rents"],
            "totalUnits": o["total_units"],
            "occupiedUnits": o["occupied_units"],
            "vacantUnits": o["vacant_units"],
            "arPct": e["ar_pct"],
            "ar91": e["ar91"],
            "totalAR": e["total_ar"],
            "leads": store_leads,
            "leadsOpened": a["leads_opened"],
            "closingRatio": closing_ratio,
        }

    return stores


def build_portfolio_summary(stores: dict[str, dict]) -> dict:
    """
    Build the PORT object (current-week portfolio aggregate KPIs) from
    the merged per-store records. All values are derived by summing or
    averaging across stores -- order-independent, so safe regardless of
    how the per-store dict happens to be ordered.
    """
    n = len(stores)
    if n == 0:
        raise ValueError("Cannot build portfolio summary from empty stores dict")

    move_ins = sum(s["moveIns"] for s in stores.values())
    move_outs = sum(s["moveOuts"] for s in stores.values())
    leads_opened = sum(s["leadsOpened"] for s in stores.values())
    unrent = sum(s["unrent"] for s in stores.values())
    avg_dpsf = round(sum(s["dpsf"] for s in stores.values()) / n, 4)

    return {
        "sqftOcc": round(sum(s["sqftOcc"] for s in stores.values()) / n, 2),
        "econOcc": round(sum(s["econOcc"] for s in stores.values()) / n, 2),
        "moveIns": move_ins,
        "moveOuts": move_outs,
        "net": move_ins - move_outs,
        "leadsOpened": leads_opened,
        "closingRatio": round(move_ins / leads_opened * 100, 1) if leads_opened else 0.0,
        "unrent": unrent,
        "unrentPrev": unrent,  # no prior-week baseline available yet -- see note below
        "avgDpsf": avg_dpsf,
        "avgAnn": round(avg_dpsf * 12, 2),
        "topMoveInSource": "N/A",  # requires per-source lead breakdown, not extracted
        "topMoveInCount": 0,
    }


def build_meta(
    week_ending: date,
    snapshot_count: int,
    year_start_label: str,
) -> dict:
    """
    Build the META object. `unrentPrev`/topMoveInSource/STORES_PREV_UR
    and similar prior-week comparisons are intentionally left as
    placeholders (0 / "N/A" / {}) until this script has run enough
    consecutive weeks to build its own clean snapshot history --
    see extract_historical.py module docstring for why the legacy
    Excel cannot safely supply per-store prior-week baselines.
    """
    return {
        "weekEnding": week_ending.strftime("%B %-d, %Y"),
        "weekEndingShort": week_ending.strftime("%B %-d %Y"),
        "periodLabel": week_ending.strftime("%B %-d, %Y"),
        "mtdMonth": week_ending.strftime("%B"),
        "prevWeekLabel": "N/A",
        "snapshotCount": snapshot_count,
        "propertyCount": len(CANONICAL_STORE_NAMES),
        "yearStartLabel": year_start_label,
        "gapFillLabel": None,
        "arTrackStart": year_start_label,
        "midAnchorIndex": 0,
    }


def build_full_payload(
    activity: dict[str, dict],
    occupancy: dict[str, dict],
    economics: dict[str, dict],
    leads: dict[str, int],
    historical: dict[str, list],
    week_ending: date,
) -> dict:
    """
    Assemble the complete data_schema.json-shaped payload for this week,
    with this week's portfolio aggregate appended to the historical
    trend arrays.
    """
    stores = build_store_records(activity, occupancy, economics, leads)
    port = build_portfolio_summary(stores)

    hdates = [*historical["HDATES"], week_ending.strftime("%-m/%-d")]
    port_sq = [*historical["PORT_SQ"], port["sqftOcc"]]
    port_dp = [*historical["PORT_DP"], port["avgDpsf"]]
    port_total_ar = [*historical["PORT_TOTAL_AR"], round(sum(s["totalAR"] for s in stores.values()), 2)]
    port_ar91 = [*historical["PORT_AR91"], round(sum(s["ar91"] for s in stores.values()), 2)]
    port_arpc = [*historical["PORT_ARPC"], round(sum(s["arPct"] for s in stores.values()) / len(stores), 2)]

    meta = build_meta(
        week_ending=week_ending,
        snapshot_count=len(hdates),
        year_start_label=hdates[0],
    )

    payload = {
        "META": meta,
        "HDATES": hdates,
        "PORT_SQ": port_sq,
        "PORT_DP": port_dp,
        "PORT_TOTAL_AR": port_total_ar,
        "PORT_AR91": port_ar91,
        "PORT_ARPC": port_arpc,
        "PORT": port,
        "PORT_LEADS": {},  # per-source breakdown not extracted -- see leads docstring
        "STORES_YEAR_START": {},  # intentionally empty -- see build_meta docstring
        "STORES_MID": {},
        "STORES_PREV_UR": {},
        "STORES": stores,
    }

    logger.info(
        "Built payload: %d stores, %d historical weeks (ending %s)",
        len(stores), len(hdates), meta["weekEnding"],
    )
    return payload
