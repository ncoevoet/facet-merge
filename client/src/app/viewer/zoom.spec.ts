import { describe, expect, it } from 'vitest';
import { detailScale, fitFactor, maximumScale, moveTo, wheelFactor, WHOLE, zoomTo } from './zoom';

const box = { width: 1000, height: 800 };
const panorama = { width: 8000, height: 2000 }; // drawn 1000 x 250 when all of it is shown

describe('zoom', () => {
  it('fits the longer side, and waits until the picture has a size', () => {
    expect(fitFactor(panorama, box)).toBe(0.125);
    expect(fitFactor({ width: 0, height: 0 }, box)).toBe(0);
  });

  it('shows each pixel of a large picture, and enlarges a small one twice', () => {
    expect(detailScale(panorama, box, 1)).toBe(8);
    expect(detailScale(panorama, box, 2)).toBe(4);
    expect(detailScale({ width: 500, height: 400 }, box, 1)).toBe(2);
    expect(maximumScale(panorama, box, 1)).toBe(32);
  });

  it('keeps the place under the pointer', () => {
    const at = { x: 200, y: 50 };
    const before = zoomTo(WHOLE, 8, { x: 0, y: 0 }, panorama, box, 1);
    const after = zoomTo(before, 12, at, panorama, box, 1);
    expect((at.x - after.x) / after.scale).toBeCloseTo((at.x - before.x) / before.scale);
    expect((at.y - after.y) / after.scale).toBeCloseTo((at.y - before.y) / before.scale);
  });

  it('stays between the whole picture and the largest scale', () => {
    expect(zoomTo(WHOLE, 0.1, { x: 0, y: 0 }, panorama, box, 1).scale).toBe(1);
    expect(zoomTo(WHOLE, 1000, { x: 0, y: 0 }, panorama, box, 1).scale).toBe(32);
  });

  it('stops at the edge, and keeps a side that is smaller than the window in the middle', () => {
    expect(moveTo({ scale: 2, x: 9999, y: 9999 }, panorama, box)).toEqual({ scale: 2, x: 500, y: 0 });
    expect(moveTo({ scale: 8, x: -9999, y: -9999 }, panorama, box)).toEqual({ scale: 8, x: -3500, y: -600 });
  });

  it('zooms in when the wheel turns away, and further for a pinch', () => {
    const turn = (deltaY: number, deltaMode = 0, ctrlKey = false) => wheelFactor({ deltaY, deltaMode, ctrlKey });
    expect(turn(-100)).toBeGreaterThan(1);
    expect(turn(100)).toBeCloseTo(1 / turn(-100));
    expect(turn(-3, 1)).toBeCloseTo(turn(-99));
    expect(turn(-10, 0, true)).toBeGreaterThan(turn(-10));
  });
});
