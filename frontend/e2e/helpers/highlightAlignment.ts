export function rectsOverlapEnough(
  expected: { left: number; top: number; width: number; height: number },
  actual: { left: number; top: number; width: number; height: number },
  tolerancePx = 6
): boolean {
  const expR = expected.left + expected.width;
  const expB = expected.top + expected.height;
  const actR = actual.left + actual.width;
  const actB = actual.top + actual.height;
  const overlapW = Math.max(0, Math.min(expR, actR) - Math.max(expected.left, actual.left));
  const overlapH = Math.max(0, Math.min(expB, actB) - Math.max(expected.top, actual.top));
  const overlapArea = overlapW * overlapH;
  const expArea = expected.width * expected.height;
  const actArea = actual.width * actual.height;
  const minArea = Math.min(expArea, actArea);
  if (minArea <= 0) {
    return false;
  }
  const edgeOk =
    Math.abs(expected.left - actual.left) <= tolerancePx &&
    Math.abs(expected.top - actual.top) <= tolerancePx &&
    Math.abs(expR - actR) <= tolerancePx &&
    Math.abs(expB - actB) <= tolerancePx;
  return edgeOk || overlapArea / minArea >= 0.82;
}