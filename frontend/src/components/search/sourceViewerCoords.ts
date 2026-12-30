export interface PdfBBox {
  l: number;
  t: number;
  r: number;
  b: number;
  coord_origin?: string;
}

/** Map PDF user-space bbox to viewport CSS pixels via pdf.js (origin top-left). */
export type OverlayRect = { left: number; top: number; width: number; height: number };

/**
 * Draw stored Docling bboxes directly. Honors coord_origin:
 * - BOTTOMLEFT (Docling default): pass [l,b,r,t] into convertToViewportRectangle
 * - TOPLEFT: pass [l,t,r,b] (y already top-origin)
 */
export function bboxToOverlayRect(
  bbox: PdfBBox,
  viewport: { convertToViewportRectangle: (pdfRect: number[]) => number[] }
): OverlayRect {
  const origin = (bbox.coord_origin || 'BOTTOMLEFT').toUpperCase();
  const pdfRect =
    origin === 'TOPLEFT'
      ? [bbox.l, bbox.t, bbox.r, bbox.b]
      : [bbox.l, bbox.b, bbox.r, bbox.t];
  const [vx1, vy1, vx2, vy2] = viewport.convertToViewportRectangle(pdfRect);
  const left = Math.min(vx1, vx2);
  const top = Math.min(vy1, vy2);
  const width = Math.abs(vx2 - vx1);
  const height = Math.abs(vy2 - vy1);
  return { left, top, width, height };
}
