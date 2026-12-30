export interface PdfBBox {
  l: number;
  t: number;
  r: number;
  b: number;
  coord_origin?: string;
}

/** Map PDF user-space bbox to viewport CSS pixels via pdf.js (origin top-left). */
export type OverlayRect = { left: number; top: number; width: number; height: number };

export function bboxToOverlayRect(
  bbox: PdfBBox,
  viewport: { convertToViewportRectangle: (pdfRect: number[]) => number[] }
): OverlayRect {
  const [vx1, vy1, vx2, vy2] = viewport.convertToViewportRectangle([bbox.l, bbox.b, bbox.r, bbox.t]);
  const left = Math.min(vx1, vx2);
  const top = Math.min(vy1, vy2);
  const width = Math.abs(vx2 - vx1);
  const height = Math.abs(vy2 - vy1);
  return { left, top, width, height };
}

function unionRect(a: OverlayRect, b: OverlayRect): OverlayRect {
  const right = Math.max(a.left + a.width, b.left + b.width);
  const bottom = Math.max(a.top + a.height, b.top + b.height);
  return {
    left: Math.min(a.left, b.left),
    top: Math.min(a.top, b.top),
    width: right - Math.min(a.left, b.left),
    height: bottom - Math.min(a.top, b.top),
  };
}

function intersects(a: OverlayRect, b: OverlayRect): boolean {
  return (
    a.left < b.left + b.width &&
    a.left + a.width > b.left &&
    a.top < b.top + b.height &&
    a.top + a.height > b.top
  );
}

/** Grow provenance bbox highlights to include pdf.js text lines that intersect the seed box. */
export async function expandHighlightsWithTextLayer(
  page: {
    getTextContent: () => Promise<{ items: unknown[] }>;
  },
  viewport: {
    transform: number[];
    convertToViewportRectangle: (pdfRect: number[]) => number[];
  },
  seedRects: OverlayRect[]
): Promise<OverlayRect[]> {
  if (!seedRects.length) {
    return seedRects;
  }
  const text = await page.getTextContent();
  let expanded = seedRects.length === 1 ? { ...seedRects[0] } : seedRects.reduce(unionRect);
  for (let pass = 0; pass < 4; pass++) {
    let grew = false;
    for (const raw of text.items) {
    if (!raw || typeof raw !== 'object' || !('str' in raw) || typeof (raw as { str: string }).str !== 'string') {
      continue;
    }
    const item = raw as { str: string; transform: number[]; width: number; height?: number };
    if (!item.str.trim()) {
      continue;
    }
    const itemHeight = item.height ?? 11;
    const itemWidth = item.width ?? 0;
    const baseX = item.transform[4];
    const baseY = item.transform[5];
    const [vx1, vy1, vx2, vy2] = viewport.convertToViewportRectangle([
      baseX,
      baseY - itemHeight,
      baseX + itemWidth,
      baseY,
    ]);
    const itemRect: OverlayRect = {
      left: Math.min(vx1, vx2),
      top: Math.min(vy1, vy2),
      width: Math.abs(vx2 - vx1),
      height: Math.abs(vy2 - vy1),
    };
    const horizontalOverlap =
      Math.min(expanded.left + expanded.width, itemRect.left + itemRect.width) >
      Math.max(expanded.left, itemRect.left);
    if (itemRect.top + itemRect.height < expanded.top - 4 && !intersects(expanded, itemRect)) {
      continue;
    }
    const gapBelow = itemRect.top - (expanded.top + expanded.height);
    if (
      intersects(expanded, itemRect) ||
      (horizontalOverlap && gapBelow >= -3 && gapBelow <= 36)
    ) {
      const next = unionRect(expanded, itemRect);
      if (
        next.left !== expanded.left ||
        next.top !== expanded.top ||
        next.width !== expanded.width ||
        next.height !== expanded.height
      ) {
        grew = true;
        expanded = next;
      }
    }
    }
    if (!grew) {
      break;
    }
  }
  return [expanded];
}