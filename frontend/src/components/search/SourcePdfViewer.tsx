import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Close } from '@carbon/icons-react';
import * as pdfjs from 'pdfjs-dist';
import apiClient from '../../services/apiClient';
import { bboxToOverlayRect, PdfBBox } from './sourceViewerCoords';
import './SearchInterface.scss';

pdfjs.GlobalWorkerOptions.workerSrc = `${process.env.PUBLIC_URL || ''}/pdf.worker.min.mjs`;

export interface ChunkLocation {
  page_no: number;
  char_start?: number;
  char_end?: number;
  bbox?: PdfBBox;
}

interface SourcePdfViewerProps {
  collectionId: string;
  documentId: string;
  pageNumber?: number;
  pageNumbers?: number[];
  locations?: ChunkLocation[];
  documentLabel?: string;
  embedded?: boolean;
  onClose: () => void;
}

const SourcePdfViewer: React.FC<SourcePdfViewerProps> = ({
  collectionId,
  documentId,
  pageNumber = 1,
  pageNumbers = [],
  locations = [],
  documentLabel,
  embedded = true,
  onClose,
}) => {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const [error, setError] = useState<string | null>(null);
  const [overlayRects, setOverlayRects] = useState<
    Array<{ left: number; top: number; width: number; height: number }>
  >([]);
  const [renderReady, setRenderReady] = useState(false);
  // SM-06: tab clicks override the source page; prop changes clear the override.
  const [pageOverride, setPageOverride] = useState<number | null>(null);
  const scale = 1.25;

  const highlightPages = useMemo(() => {
    const fromLocs = locations.filter((loc) => loc.bbox).map((loc) => loc.page_no);
    const fromMeta = pageNumbers.length ? pageNumbers : [];
    const merged = Array.from(new Set([...fromMeta, ...fromLocs])).sort((a, b) => a - b);
    return merged.length ? merged : [pageNumber];
  }, [locations, pageNumbers, pageNumber]);

  // Derive the page from the selected source; tabs only override within the same source.
  const activePage = pageOverride ?? pageNumber;

  useEffect(() => {
    setPageOverride(null);
  }, [documentId, pageNumber]);

  useEffect(() => {
    let cancelled = false;
    let renderTask: { cancel: () => void; promise: Promise<unknown> } | null = null;
    let pdfDoc: { destroy: () => Promise<unknown> } | null = null;

    const render = async () => {
      setError(null);
      setRenderReady(false);
      setOverlayRects([]);
      try {
        const blob = await apiClient.fetchDocumentContent(collectionId, documentId, activePage);
        const data = await blob.arrayBuffer();
        if (cancelled) return;
        const pdf = await pdfjs.getDocument({ data }).promise;
        pdfDoc = pdf;
        if (cancelled) {
          await pdf.destroy();
          return;
        }
        const pageIndex = Math.min(Math.max(activePage, 1), pdf.numPages);
        const page = await pdf.getPage(pageIndex);
        const viewport = page.getViewport({ scale });
        const canvas = canvasRef.current;
        if (!canvas || cancelled) return;
        const ctx = canvas.getContext('2d');
        if (!ctx) return;
        canvas.height = viewport.height;
        canvas.width = viewport.width;
        renderTask = page.render({ canvasContext: ctx, viewport });
        await renderTask.promise;

        // Draw each stored Docling bbox directly (no text-layer expansion heuristic).
        const pageLocs = locations.filter((loc) => loc.page_no === pageIndex && loc.bbox);
        const rects = pageLocs.map((loc) => bboxToOverlayRect(loc.bbox as PdfBBox, viewport));
        if (!cancelled) {
          setOverlayRects(rects);
          setRenderReady(true);
          // Scroll the first highlight into view inside the canvas wrap.
          requestAnimationFrame(() => {
            const wrap = wrapRef.current;
            const first = rects[0];
            if (!wrap || !first) return;
            wrap.scrollTo({
              top: Math.max(0, first.top - 24),
              left: Math.max(0, first.left - 24),
              behavior: 'smooth',
            });
          });
        }
      } catch (e: unknown) {
        if (!cancelled) {
          setOverlayRects([]);
          setError(e instanceof Error ? e.message : 'Failed to load document');
          setRenderReady(false);
        }
      }
    };
    render();
    return () => {
      cancelled = true;
      try {
        renderTask?.cancel();
      } catch {
        // PDF.js may throw if the task already finished; ignore.
      }
      void pdfDoc?.destroy();
    };
  }, [collectionId, documentId, activePage, locations, scale]);

  const rootClass = embedded ? 'source-pdf-viewer-embedded' : 'source-pdf-viewer-backdrop';
  const panel = (
    <div className={`source-pdf-viewer-panel${embedded ? ' source-pdf-viewer-panel--embedded' : ''}`}>
      <div className="source-pdf-viewer-header">
        <span className="source-pdf-viewer-title" data-testid="source-pdf-viewer-title">
          {documentLabel || 'Source'} — Page {activePage}
        </span>
        <button type="button" className="source-pdf-viewer-close" onClick={onClose} aria-label="Close viewer">
          <Close size={20} />
        </button>
      </div>
      {highlightPages.length > 1 && (
        <div className="source-pdf-viewer-page-tabs" data-testid="source-pdf-page-tabs">
          {highlightPages.map((p) => (
            <button
              key={p}
              type="button"
              className={p === activePage ? 'is-active' : ''}
              onClick={() => setPageOverride(p)}
            >
              Page {p}
            </button>
          ))}
        </div>
      )}
      {error && <p className="source-pdf-viewer-error">{error}</p>}
      <div
        className="source-pdf-viewer-canvas-wrap"
        data-testid="source-pdf-viewer-canvas-wrap"
        ref={wrapRef}
      >
        <div className="source-pdf-viewer-page-surface" data-testid="source-pdf-viewer-page-surface">
          <canvas ref={canvasRef} className="source-pdf-viewer-canvas" data-testid="source-pdf-viewer-canvas" />
          {overlayRects.map((rect, i) => (
            <div
              key={i}
              className="source-pdf-highlight"
              data-testid="source-pdf-highlight"
              style={{
                left: rect.left,
                top: rect.top,
                width: rect.width,
                height: rect.height,
              }}
            />
          ))}
        </div>
        {renderReady && (
          <span data-testid="source-pdf-viewer-ready" data-page={activePage} aria-hidden className="sr-only">
            ready
          </span>
        )}
      </div>
    </div>
  );

  if (embedded) {
    return (
      <div className={rootClass} role="region" aria-label="Source document viewer" data-testid="source-pdf-viewer">
        {panel}
      </div>
    );
  }

  return (
    <div className={rootClass} role="dialog" aria-modal="true" data-testid="source-pdf-viewer">
      {panel}
    </div>
  );
};

export default SourcePdfViewer;
