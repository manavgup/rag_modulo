export interface PdfBBox {
  l: number;
  t: number;
  r: number;
  b: number;
  coord_origin?: string;
}

/** Map PDF user-space bbox to viewport CSS pixels via pdf.js (origin top-left). */
export type OverlayRect = { left: number; top: number; width: number; height: number };

export type PdfViewportLike = {
  convertToViewportRectangle: (pdfRect: number[]) => number[];
  /** Unscaled PDF page height in user-space units (preferred). */
  viewBox?: number[];
  /** Scaled CSS height; used with scale to recover PDF page height. */
  height?: number;
  scale?: number;
};

function pdfPageHeight(viewport: PdfViewportLike): number {
  if (viewport.viewBox && viewport.viewBox.length >= 4) {
    return viewport.viewBox[3] - viewport.viewBox[1];
  }
  if (viewport.height != null && viewport.scale != null && viewport.scale !== 0) {
    return viewport.height / viewport.scale;
  }
  if (viewport.height != null) {
    return viewport.height;
  }
  throw new Error('viewport page height required for TOPLEFT bboxes');
}

/**
 * Draw stored Docling bboxes directly. Honors coord_origin:
 * - BOTTOMLEFT (Docling default): pass [l,b,r,t] into convertToViewportRectangle
 * - TOPLEFT: convert y to bottom-left user space using page height, then convert
 */
export function bboxToOverlayRect(bbox: PdfBBox, viewport: PdfViewportLike): OverlayRect {
  const origin = (bbox.coord_origin || 'BOTTOMLEFT').toUpperCase();
  let l = bbox.l;
  let r = bbox.r;
  let b = bbox.b;
  let t = bbox.t;
  if (origin === 'TOPLEFT') {
    const pageHeight = pdfPageHeight(viewport);
    // TOPLEFT: t/b are distances from the top of the page (y down).
    // PDF.js convertToViewportRectangle expects BOTTOMLEFT user space (y up).
    const topFromBottom = pageHeight - t;
    const bottomFromBottom = pageHeight - b;
    b = Math.min(topFromBottom, bottomFromBottom);
    t = Math.max(topFromBottom, bottomFromBottom);
  }
  const pdfRect = [l, b, r, t];
  const [vx1, vy1, vx2, vy2] = viewport.convertToViewportRectangle(pdfRect);
  const left = Math.min(vx1, vx2);
  const top = Math.min(vy1, vy2);
  const width = Math.abs(vx2 - vx1);
  const height = Math.abs(vy2 - vy1);
  return { left, top, width, height };
}
