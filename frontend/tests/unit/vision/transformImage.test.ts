import { describe, it, expect, vi } from 'vitest';
import {
  normalizeRotation,
  optimizeImageForUpload,
  rotateImageFile,
} from '@/lib/vision/transformImage';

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

describe('optimizeImageForUpload', () => {
  it('returns non-image files untouched', async () => {
    const file = new File(['hello'], 'notes.txt', { type: 'text/plain' });
    await expect(optimizeImageForUpload(file)).resolves.toBe(file);
  });

  it('falls back safely to the original File when image decoding fails in jsdom', async () => {
    const file = new File([new Uint8Array(20_000)], 'shirt.jpg', { type: 'image/jpeg' });
    await expect(optimizeImageForUpload(file)).resolves.toBe(file);
  });

  it('downscales oversized images when createImageBitmap and canvas are available', async () => {
    const closeSpy = vi.fn();
    const originalCreateBitmap = globalThis.createImageBitmap;
    const originalGetContext = HTMLCanvasElement.prototype.getContext;
    const originalToBlob = HTMLCanvasElement.prototype.toBlob;

    globalThis.createImageBitmap = vi.fn(
      async () =>
        ({
          width: 4000,
          height: 2000,
          close: closeSpy,
        }) as unknown as ImageBitmap
    );
    const drawImageSpy = vi.fn();
    HTMLCanvasElement.prototype.getContext = vi.fn(
      () => ({ drawImage: drawImageSpy }) as unknown as CanvasRenderingContext2D
    ) as unknown as typeof HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.toBlob = vi.fn(cb => {
      cb(new Blob(['compressed'], { type: 'image/jpeg' }));
    });

    try {
      const bigFile = new File([new Uint8Array(600_000)], 'photo.png', { type: 'image/png' });
      const result = await optimizeImageForUpload(bigFile, 1280, 0.85);
      expect(result.type).toBe('image/jpeg');
      expect(result.name).toBe('photo.jpg');
      expect(drawImageSpy).toHaveBeenCalledWith(expect.anything(), 0, 0, 1280, 640);
      expect(closeSpy).toHaveBeenCalledTimes(1);
    } finally {
      globalThis.createImageBitmap = originalCreateBitmap;
      HTMLCanvasElement.prototype.getContext = originalGetContext;
      HTMLCanvasElement.prototype.toBlob = originalToBlob;
    }
  });
});
