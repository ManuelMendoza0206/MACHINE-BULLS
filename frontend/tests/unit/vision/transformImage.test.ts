import { describe, it, expect } from 'vitest';
import { normalizeRotation, rotateImageFile } from '@/lib/vision/transformImage';

describe('normalizeRotation', () => {
  it.each([
    [0, 0],
    [90, 90],
    [-90, 270],
    [180, 180],
    [270, 270],
    [360, 0],
    [-180, 180],
    [450, 90],
  ])('normalizes %i degrees to %i', (input, expected) => {
    expect(normalizeRotation(input)).toBe(expected);
  });
});

describe('rotateImageFile', () => {
  it('returns the original File instance when delta normalizes to 0', async () => {
    const file = new File([new Uint8Array([1, 2, 3])], 'garment.jpg', { type: 'image/jpeg' });
    await expect(rotateImageFile(file, 0)).resolves.toBe(file);
    await expect(rotateImageFile(file, 360)).resolves.toBe(file);
  });
});
