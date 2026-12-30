import { bboxToOverlayRect } from '../sourceViewerCoords';

describe('bboxToOverlayRect', () => {
  it('maps PDF user-space box through viewport conversion', () => {
    const viewport = {
      convertToViewportRectangle: (pdfRect: number[]) => {
        const [l, b, r, t] = pdfRect;
        return [l, 792 - t, r, 792 - b];
      },
    };
    const rect = bboxToOverlayRect({ l: 72, t: 700, r: 200, b: 680 }, viewport);
    expect(rect.left).toBe(72);
    expect(rect.width).toBe(128);
    expect(rect.top).toBe(92);
    expect(rect.height).toBe(20);
  });
});