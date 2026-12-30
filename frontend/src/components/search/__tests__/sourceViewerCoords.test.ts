import { bboxToOverlayRect } from '../sourceViewerCoords';

describe('bboxToOverlayRect', () => {
  it('maps Docling BOTTOMLEFT box to top-left overlay coordinates', () => {
    const pageHeight = 792;
    const scale = 1;
    const rect = bboxToOverlayRect({ l: 72, t: 700, r: 200, b: 680 }, pageHeight, scale);
    expect(rect.left).toBe(72);
    expect(rect.width).toBe(128);
    expect(rect.top).toBe(92);
    expect(rect.height).toBe(20);
  });
});