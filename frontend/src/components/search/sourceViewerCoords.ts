export interface PdfBBox {
  l: number;
  t: number;
  r: number;
  b: number;
  coord_origin?: string;
}

/** Map Docling BOTTOMLEFT bbox to CSS pixels for pdf.js viewport (origin top-left). */
export function bboxToOverlayRect(
  bbox: PdfBBox,
  pageHeightPts: number,
  scale: number
): { left: number; top: number; width: number; height: number } {
  const left = bbox.l * scale;
  const width = (bbox.r - bbox.l) * scale;
  const top = (pageHeightPts - bbox.t) * scale;
  const height = (bbox.t - bbox.b) * scale;
  return { left, top, width, height };
}