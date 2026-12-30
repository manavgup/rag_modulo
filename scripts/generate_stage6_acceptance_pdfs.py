#!/usr/bin/env python3
"""Generate Stage 6 acceptance PDF fixtures (55-page report + appendix)."""

from __future__ import annotations

from pathlib import Path

from fpdf import FPDF

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "tests" / "test_data"


def write_annual_report(path: Path, pages: int = 55) -> None:
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    for page in range(1, pages + 1):
        pdf.add_page()
        pdf.set_font("Helvetica", size=14)
        pdf.cell(0, 10, f"Stage 6 Synthetic Annual Report - Page {page} of {pages}", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", size=11)
        if page == 3:
            pdf.multi_cell(
                0,
                6,
                "STAGE6_ALPHA_MARKER Operational overview: manufacturing throughput, supply chain "
                "resilience, and regional distribution anchors this section for acceptance testing.",
            )
        elif page == 45:
            pdf.multi_cell(
                0,
                6,
                "STAGE6_BRAVO_MARKER Revenue recognition: deferred contract liabilities, segment "
                "margins, and year-over-year growth drivers are summarized on this deep page.",
            )
        else:
            pdf.multi_cell(
                0,
                6,
                f"Filler narrative for page {page}. "
                f"Unique token STAGE6_PAGE_{page:03d} supports retrieval isolation across a long PDF.",
            )
    path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(path))


def write_appendix(path: Path) -> None:
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", size=14)
    pdf.cell(0, 10, "Stage 6 Appendix B - Risk Factors", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", size=11)
    pdf.multi_cell(
        0,
        6,
        "STAGE6_CHARLIE_MARKER Regulatory risk disclosure: cross-border compliance, pending "
        "audits, and litigation reserves described for viewer cross-document acceptance.",
    )
    pdf.add_page()
    pdf.multi_cell(0, 6, "Additional appendix context for ingestion chunk boundaries.")
    pdf.output(str(path))


def main() -> None:
    write_annual_report(OUT_DIR / "stage6_annual_report_55p.pdf")
    write_appendix(OUT_DIR / "stage6_appendix_b.pdf")
    print("Wrote", OUT_DIR / "stage6_annual_report_55p.pdf")
    print("Wrote", OUT_DIR / "stage6_appendix_b.pdf")


if __name__ == "__main__":
    main()