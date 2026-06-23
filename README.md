# Sentry PDF Parser

Extracts data from two weekly storEDGE PDF reports (a Facility Comparison
report and a Management Summary report) plus a historical leaderboard
spreadsheet, and renders a self-storage company's leaderboard dashboard as a
single static HTML file. Extraction is **pure Python** — there are no LLM
calls. PDF text is pulled with `pdftotext -layout` (from poppler-utils) and
parsed with custom regex/column logic; the historical `.xlsx` is read with
`openpyxl`. Every extraction pass cross-checks its per-store totals against the
PDF's own TOTALS row and fails loudly on a mismatch.

## System Dependencies

> **Important:** `pip install -r requirements.txt` alone is **NOT** enough to
> run this project.

This project shells out to **`pdftotext`**, which is a compiled binary from
**poppler-utils**. It is installed through your operating system's package
manager, **not** through pip — there is no PyPI equivalent. If poppler-utils is
missing, the project fails at runtime with a confusing
`FileNotFoundError: [Errno 2] No such file or directory: 'pdftotext'`
(an `OSError`, not an `ImportError`), because nothing in `requirements.txt`
declares this dependency.

Install it before anything else:

```bash
sudo apt install -y poppler-utils      # Debian/Ubuntu
# brew install poppler                 # macOS (Homebrew)
```

Verify it is on your `PATH`:

```bash
which pdftotext        # e.g. /usr/bin/pdftotext
```

## Setup

```bash
# 1. System dependency (see above) — required, not optional
sudo apt install -y poppler-utils

# 2. Python environment
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

`requirements.txt` contains only `openpyxl` (used to read the historical
`.xlsx`). All PDF handling is done via the `pdftotext` system binary.

## Usage

Run from the `src/` directory, passing the two PDFs, the historical
spreadsheet, and the HTML template, plus the week-ending date and output path:

```bash
cd src
python3 main.py \
  ../test_pdfs/facility_comparison.pdf \
  ../test_pdfs/management_summary.pdf \
  ../test_pdfs/leaderboard_history.xlsx \
  ../test_pdfs/template.html \
  --week-ending 2026-05-23 \
  --output ../output/leaderboard.html \
  --verbose
```

With `--verbose`, each extraction pass logs a cross-check line, e.g.:

```
ACTIVITY cross-check passed: move_ins=120, net_rents=20 match PDF TOTALS
OCCUPANCY cross-check passed: unrent=301 matches PDF TOTALS
ECONOMICS cross-check passed: rent=$2235543.59, ar91=$16250.62 match PDF TOTALS
```

If any cross-check fails, the run aborts — that signals the PDF layout has
changed and the parsing logic needs review.

## Known Limitations

- **Per-store historical baselines are empty placeholders.** In
  `build_payload.py`, the META fields `STORES_YEAR_START`, `STORES_MID`, and
  `STORES_PREV_UR` are intentionally left as empty objects (`{}`). There is no
  safe per-store historical baseline available in the current source data to
  populate them, so any dashboard feature relying on year-start / mid-period /
  previous-unrentable per-store comparisons is currently inert.
- **`PORT.closingRatio` may be computing incorrectly.** The portfolio-level
  closing ratio is currently `move_ins / leads_opened * 100`
  (`build_payload.py`), which evaluates to an implausible ~100%. The formula
  (likely the wrong denominator — total leads vs. leads opened) should be
  revisited before the closing-ratio figure is trusted.
