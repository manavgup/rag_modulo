import { bboxToOverlayRect } from '../sourceViewerCoords';

/** Mimic pdf.js PageViewport.convertToViewportRectangle for an unrotated page. */
function makePdfJsViewport(pageHeight: number, scale = 1) {
  return {
    viewBox: [0, 0, 612, pageHeight],
    height: pageHeight * scale,
    scale,
    convertToViewportRectangle: (pdfRect: number[]) => {
      const [l, b, r, t] = pdfRect;
      return [l * scale, (pageHeight - t) * scale, r * scale, (pageHeight - b) * scale];
    },
  };
}

describe('bboxToOverlayRect', () => {
  it('maps BOTTOMLEFT PDF user-space box through viewport conversion', () => {
    const viewport = makePdfJsViewport(792, 1);
    const rect = bboxToOverlayRect({ l: 72, t: 700, r: 200, b: 680 }, viewport);
    expect(rect.left).toBe(72);
    expect(rect.width).toBe(128);
    expect(rect.top).toBe(92);
    expect(rect.height).toBe(20);
  });

  it('maps TOPLEFT bboxes using page height (INV-21)', () => {
    const viewport = makePdfJsViewport(792, 1);
    const rect = bboxToOverlayRect(
      { l: 72, t: 50, r: 540, b: 70, coord_origin: 'TOPLEFT' },
      viewport
    );
    expect(rect.left).toBe(72);
    expect(rect.top).toBe(50);
    expect(rect.width).toBe(468);
    expect(rect.height).toBe(20);
  });

  it('does not mirror TOPLEFT to the opposite end of the page', () => {
    const viewport = makePdfJsViewport(792, 1);
    const topLeft = bboxToOverlayRect(
      { l: 72, t: 50, r: 540, b: 70, coord_origin: 'TOPLEFT' },
      viewport
    );
    const bottomLeft = bboxToOverlayRect(
      { l: 72, t: 50, r: 540, b: 70, coord_origin: 'BOTTOMLEFT' },
      viewport
    );
    expect(topLeft.top).not.toBe(bottomLeft.top);
    expect(topLeft.top).toBe(50);
    expect(bottomLeft.top).toBe(722);
  });
});
