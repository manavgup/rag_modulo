"""Regression for respecting the Docling feature flag during processor initialization."""

from multiprocessing.managers import SyncManager
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pymupdf
import pytest

from core.config import Settings, get_settings
from rag_solution.data_ingestion import docling_processor, document_processor
from rag_solution.data_ingestion.document_processor import DocumentProcessor
from rag_solution.data_ingestion.pdf_processor import PdfProcessor
from rag_solution.data_ingestion.txt_processor import TxtProcessor
from rag_solution.data_ingestion.word_processor import WordProcessor

pytestmark = pytest.mark.unit


@pytest.fixture
def manager() -> SyncManager:
    """Supply the shared image-hash list without requiring an IPC socket in unit tests."""
    instance = Mock(spec=SyncManager)
    instance.list.return_value = []
    return instance


@pytest.fixture
def disabled_settings() -> Settings:
    """Use the real configuration with the offline-compatible feature flag off."""
    return get_settings().model_copy(update={"enable_docling": False, "chunking_strategy": "sentence"})


@pytest.fixture
def unavailable_docling(monkeypatch: pytest.MonkeyPatch) -> Mock:
    """Fail if the disabled optional processor tries to initialize unavailable assets."""
    constructor = Mock(side_effect=ValueError("Cannot initialize DoclingProcessor: tokenizer unavailable offline"))
    monkeypatch.setattr(document_processor, "DoclingProcessor", constructor)
    return constructor


def test_disabled_docling_not_constructed(
    manager: SyncManager, disabled_settings: Settings, unavailable_docling: Mock
) -> None:
    processor = DocumentProcessor(manager, disabled_settings)

    unavailable_docling.assert_not_called()
    assert isinstance(processor.processors[".pdf"], PdfProcessor)
    assert isinstance(processor.processors[".docx"], WordProcessor)
    assert isinstance(processor.processors[".txt"], TxtProcessor)
    assert processor.processors[".pdf"] is processor.legacy_processors[".pdf"]
    assert ".html" not in processor.processors


@pytest.mark.asyncio
async def test_disabled_docling_extracts_real_text(
    tmp_path: Path, manager: SyncManager, disabled_settings: Settings, unavailable_docling: Mock
) -> None:
    path = tmp_path / "ordinary.txt"
    path.write_text("Synthetic text extraction works without an optional tokenizer.", encoding="utf-8")
    doc_id = str(uuid4())

    processor = DocumentProcessor(manager, disabled_settings)
    docs = [doc async for doc in processor.process_document(str(path), doc_id)]

    unavailable_docling.assert_not_called()
    assert docs and all(doc.document_id == doc_id for doc in docs)
    assert any("Synthetic text extraction works" in chunk.text for doc in docs for chunk in doc.chunks)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("year", "revenue", "buses"),
    [(2023, "39.8", 12), (2024, "47.2", 18)],
)
async def test_disabled_docling_extracts_real_two_page_pdf(
    year: int,
    revenue: str,
    buses: int,
    tmp_path: Path,
    manager: SyncManager,
    disabled_settings: Settings,
    unavailable_docling: Mock,
) -> None:
    path = tmp_path / f"atlas-transit-{year}.pdf"
    title = f"Atlas Transit {year} Annual Report"
    # Synthetic text PDFs with the two known source spans from the Atlas demo.
    with pymupdf.open() as pdf:
        pdf.set_metadata({"title": title})
        pdf.new_page().insert_text((50, 50), f"Atlas Transit reported fiscal {year} revenue of CAD {revenue} million.")
        pdf.new_page().insert_text((50, 50), f"Atlas Transit purchased {buses} electric buses during fiscal {year}.")
        pdf.save(path)
    doc_id = str(uuid4())

    processor = DocumentProcessor(manager, disabled_settings)
    docs = [doc async for doc in processor.process_document(str(path), doc_id)]
    chunks = [chunk for doc in docs for chunk in doc.chunks]

    unavailable_docling.assert_not_called()
    assert docs and all(doc.document_id == doc_id for doc in docs)
    assert all(doc.metadata is not None and doc.metadata.title == title for doc in docs)
    assert {chunk.metadata.page_number for chunk in chunks} == {1, 2}
    assert any(f"CAD {revenue} million" in chunk.text and chunk.metadata.page_number == 1 for chunk in chunks)
    assert any(f"{buses} electric buses" in chunk.text and chunk.metadata.page_number == 2 for chunk in chunks)
    assert all(not chunk.embeddings for chunk in chunks)  # Extraction only, no provider or index claim.


def test_enabled_docling_is_constructed_and_selected(
    manager: SyncManager, disabled_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = disabled_settings.model_copy(update={"enable_docling": True})
    selected = Mock()
    constructor = Mock(return_value=selected)
    monkeypatch.setattr(document_processor, "DoclingProcessor", constructor)

    processor = DocumentProcessor(manager, settings)

    constructor.assert_called_once_with(settings)
    assert processor.processors[".pdf"] is selected
    assert processor.processors[".docx"] is selected
    assert processor.processors[".html"] is selected
    assert isinstance(processor.legacy_processors[".pdf"], PdfProcessor)
    assert isinstance(processor.legacy_processors[".docx"], WordProcessor)


def test_enabled_docling_missing_tokenizer_still_fails_clearly(
    manager: SyncManager, disabled_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = disabled_settings.model_copy(update={"enable_docling": True})
    # Exercise the actual Docling constructor. Only external model loading is replaced.
    monkeypatch.setattr(docling_processor, "DocumentConverter", Mock())
    load_tokenizer = Mock(side_effect=OSError("tokenizer cache unavailable"))
    monkeypatch.setattr(docling_processor.AutoTokenizer, "from_pretrained", load_tokenizer)

    with pytest.raises(ValueError, match=r"Cannot initialize DoclingProcessor: tokenizer .* not available"):
        DocumentProcessor(manager, settings)

    load_tokenizer.assert_called_once_with(settings.chunking_tokenizer_model, revision="main")
