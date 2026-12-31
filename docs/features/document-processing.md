# Document processing

## Flow

```mermaid
flowchart TB
  U[Upload] --> API["POST /api/collections/{id}/documents"]
  API --> FS[Store on disk]
  FS --> P[Parse / Docling]
  P --> C[Chunk]
  C --> E[Embed]
  E --> M[(Milvus)]
```

![Ingestion](../assets/diagrams/ingestion-flow.png)

## Upload

```http
POST /api/collections/{collection_id}/documents
```

Create a collection and upload in one step:

```http
POST /api/collections/with-files
```

## Formats

Docling is used when `ENABLE_DOCLING=true` for PDF and other complex formats. Chunk locations can include page numbers and bounding boxes for the source viewer.

## Status

A collection must be ready before search. Ingestion can record per-stage timings on the document.
