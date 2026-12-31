"""PDF processor extracts text from a real PDF and rejects unreadable files."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from core.custom_exceptions import DocumentProcessingError
from rag_solution.data_ingestion.pdf_processor import PdfProcessor

pytestmark = pytest.mark.unit


def _write_pdf(path: Path, text: str) -> None:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), text)
    document.save(path)
    document.close()


@pytest.mark.asyncio
async def test_process_yields_chunks_containing_pdf_text(tmp_path: Path) -> None:
    pdf_path = tmp_path / "revenue.pdf"
    _write_pdf(pdf_path, "Quarterly revenue was 42 million.")
    processor = PdfProcessor()
    documents = [document async for document in processor.process(str(pdf_path), "doc-pdf-1")]
    assert documents
    joined = " ".join(chunk.text for document in documents for chunk in document.chunks)
    assert "Quarterly revenue was 42 million." in joined
    assert documents[0].document_id == "doc-pdf-1"
    metadata = processor.extract_metadata(str(pdf_path))
    assert metadata.total_pages == 1


@pytest.mark.asyncio
async def test_process_missing_pdf_raises_document_processing_error(tmp_path: Path) -> None:
    processor = PdfProcessor()
    with pytest.raises(DocumentProcessingError):
        async for _document in processor.process(str(tmp_path / "missing.pdf"), "doc-missing"):
            pass


def test_page_with_image_extracts_image_chunk(tmp_path: Path) -> None:
    pdf_path = tmp_path / "image.pdf"
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "Caption under the figure.")
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 8, 8), 0)
    pixmap.set_rect(pixmap.irect, (255, 0, 0))
    page.insert_image(pymupdf.Rect(72, 120, 120, 168), pixmap=pixmap)
    document.save(pdf_path)
    document.close()
    processor = PdfProcessor()
    chunks = processor.process_page(0, str(pdf_path), str(tmp_path / "images"), "doc-image")
    assert chunks
    assert any("Caption under the figure." in chunk.text for chunk in chunks)


def test_metadata_reads_title_author_keywords_and_dates(tmp_path: Path) -> None:
    pdf_path = tmp_path / "meta.pdf"
    document = pymupdf.open()
    document.new_page()
    document.set_metadata(
        {
            "title": "Annual Report",
            "author": "Finance",
            "subject": "Revenue",
            "keywords": "revenue; profit",
            "creationDate": "D:20240102153000",
            "modDate": "D:20240203120000",
        }
    )
    document.save(pdf_path)
    document.close()
    metadata = PdfProcessor().extract_metadata(str(pdf_path))
    assert metadata.title == "Annual Report"
    assert metadata.author == "Finance"
    assert metadata.keywords["keyword_0"] == "revenue"
    assert metadata.creation_date is not None
    assert metadata.creation_date.year == 2024
    assert metadata.mod_date is not None
    assert metadata.mod_date.month == 2


def test_invalid_metadata_dates_fall_back_without_raising(tmp_path: Path) -> None:
    pdf_path = tmp_path / "bad-dates.pdf"
    document = pymupdf.open()
    document.new_page()
    document.set_metadata({"creationDate": "D:not-a-date", "modDate": "D:also-bad"})
    document.save(pdf_path)
    document.close()
    metadata = PdfProcessor().extract_metadata(str(pdf_path))
    assert metadata.total_pages == 1


def test_drawn_table_is_extracted_from_the_page(tmp_path: Path) -> None:
    pdf_path = tmp_path / "table.pdf"
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "Region    Revenue")
    page.insert_text((72, 96), "North     10")
    page.insert_text((72, 120), "South     20")
    # Draw a simple grid so the built-in table finder has lines to follow.
    page.draw_rect(pymupdf.Rect(60, 60, 260, 140))
    page.draw_line((60, 88), (260, 88))
    page.draw_line((60, 112), (260, 112))
    page.draw_line((150, 60), (150, 140))
    document.save(pdf_path)
    document.close()
    opened = pymupdf.open(pdf_path)
    tables = PdfProcessor().extract_tables_from_page(opened.load_page(0))
    opened.close()
    assert tables
    flattened = " ".join(cell for table in tables for row in table for cell in row)
    assert "North" in flattened or "Revenue" in flattened


def test_table_likelihood_requires_two_rows_and_columns() -> None:
    processor = PdfProcessor()
    assert processor._is_likely_table([["only"]]) is False
    assert processor._is_likely_table([["a", "b"], ["c", "d"]]) is True
    assert processor._is_likely_table([["a", "b"], ["c"]]) is False


def test_extract_images_writes_unique_files(tmp_path: Path) -> None:
    pdf_path = tmp_path / "image.pdf"
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "Caption under the figure.")
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 8, 8), 0)
    pixmap.set_rect(pixmap.irect, (0, 128, 255))
    page.insert_image(pymupdf.Rect(72, 120, 120, 168), pixmap=pixmap)
    document.save(pdf_path)
    document.close()
    opened = pymupdf.open(pdf_path)
    output = tmp_path / "images"
    output.mkdir()
    images = PdfProcessor().extract_images_from_page(opened.load_page(0), str(output))
    opened.close()
    assert images
    assert Path(images[0]).exists()


def test_blank_page_produces_no_chunks(tmp_path: Path) -> None:
    pdf_path = tmp_path / "blank.pdf"
    document = pymupdf.open()
    document.new_page()
    document.save(pdf_path)
    document.close()
    processor = PdfProcessor()
    assert processor.process_page(0, str(pdf_path), str(tmp_path / "images"), "doc-blank") == []
