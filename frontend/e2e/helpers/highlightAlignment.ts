/** Strict IoU-style overlap: intersection over union must meet the threshold. */
export function rectsOverlapEnough(
  expected: { left: number; top: number; width: number; height: number },
  actual: { left: number; top: number; width: number; height: number },
  _tolerancePx = 0,
  minIoU = 0.7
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
  const union = expArea + actArea - overlapArea;
  if (union <= 0) {
    return false;
  }
  return overlapArea / union >= minIoU;
}
