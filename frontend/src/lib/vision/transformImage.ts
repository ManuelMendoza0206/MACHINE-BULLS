/**
 * Client-side lossless-angle image rotation helper using Canvas 2D.
 * Modern browsers honor EXIF Orientation when decoding via `createImageBitmap` or `<img>`,
 * so re-drawing onto a fresh canvas produces an upright raster file with normalized pixels.
 */

export type QuarterTurn = 0 | 90 | 180 | 270;

const SUPPORTED_EXPORT_TYPES = new Set(['image/jpeg', 'image/png', 'image/webp']);

/** Normalizes any multiple of 90 degrees (including negative turns) into `0 | 90 | 180 | 270`. */
export function normalizeRotation(degrees: number): QuarterTurn {
  const normalized = (((Math.round(degrees / 90) * 90) % 360) + 360) % 360;
  if (normalized === 90 || normalized === 180 || normalized === 270) {
    return normalized;
  }
  return 0;
}

interface DecodedSource {
  source: CanvasImageSource;
  width: number;
  height: number;
  cleanup: () => void;
}

async function decodeImageSource(file: File): Promise<DecodedSource> {
  if (typeof createImageBitmap === 'function') {
    const bitmap = await createImageBitmap(file);
    return {
      source: bitmap,
      width: bitmap.width,
      height: bitmap.height,
      cleanup: () => bitmap.close(),
    };
  }

  if (typeof navigator !== 'undefined' && /jsdom/i.test(navigator.userAgent)) {
    throw new Error('La decodificación de imágenes vía DOM no está disponible en jsdom.');
  }

  const url = URL.createObjectURL(file);
  try {
    const img = await new Promise<HTMLImageElement>((resolve, reject) => {
      const element = new Image();
      const timer = setTimeout(() => {
        reject(new Error('Tiempo de espera agotado al decodificar la imagen.'));
      }, 3000);
      element.onload = () => {
        clearTimeout(timer);
        resolve(element);
      };
      element.onerror = () => {
        clearTimeout(timer);
        reject(new Error('No se pudo decodificar la imagen para rotarla.'));
      };
      element.src = url;
    });
    return {
      source: img,
      width: img.naturalWidth || img.width,
      height: img.naturalHeight || img.height,
      cleanup: () => URL.revokeObjectURL(url),
    };
  } catch (err) {
    URL.revokeObjectURL(url);
    throw err;
  }
}

/**
 * Rotates an image `File` by `deltaDegrees` (in 90-degree increments) and returns a new `File`.
 */
export async function rotateImageFile(file: File, deltaDegrees: number): Promise<File> {
  const degrees = normalizeRotation(deltaDegrees);
  if (degrees === 0) {
    return file;
  }

  const decoded = await decodeImageSource(file);
  try {
    const swapAxes = degrees === 90 || degrees === 270;
    const canvas = document.createElement('canvas');
    canvas.width = swapAxes ? decoded.height : decoded.width;
    canvas.height = swapAxes ? decoded.width : decoded.height;

    const ctx = canvas.getContext('2d');
    if (!ctx) {
      throw new Error('No se pudo inicializar el lienzo para rotar la imagen.');
    }

    ctx.translate(canvas.width / 2, canvas.height / 2);
    ctx.rotate((degrees * Math.PI) / 180);
    ctx.drawImage(decoded.source, -decoded.width / 2, -decoded.height / 2);

    const outputType = SUPPORTED_EXPORT_TYPES.has(file.type) ? file.type : 'image/jpeg';
    const blob = await new Promise<Blob>((resolve, reject) => {
      canvas.toBlob(
        result => {
          if (result) {
            resolve(result);
          } else {
            reject(new Error('No se pudo exportar la imagen rotada.'));
          }
        },
        outputType,
        0.92
      );
    });

    return new File([blob], file.name, {
      type: outputType,
      lastModified: Date.now(),
    });
  } finally {
    decoded.cleanup();
  }
}

/**
 * Downscales and re-encodes an image `File` client-side before upload to prevent multi-megabyte
 * camera shots from overloading backend CPU/RAM. Falls back to the original file in non-browser
 * environments or when decoding is unsupported.
 */
export async function optimizeImageForUpload(
  file: File,
  maxDimension = 1280,
  quality = 0.85
): Promise<File> {
  if (
    typeof document === 'undefined' ||
    typeof HTMLCanvasElement === 'undefined' ||
    !file.type.startsWith('image/') ||
    file.size < 10_000
  ) {
    return file;
  }

  let decoded: DecodedSource;
  try {
    decoded = await decodeImageSource(file);
  } catch {
    return file;
  }

  try {
    const maxSide = Math.max(decoded.width, decoded.height);
    if (maxSide <= 0) {
      return file;
    }
    if (maxSide <= maxDimension && file.size <= 500_000) {
      return file;
    }

    const scale = maxSide > maxDimension ? maxDimension / maxSide : 1;
    const targetW = Math.max(1, Math.round(decoded.width * scale));
    const targetH = Math.max(1, Math.round(decoded.height * scale));

    const canvas = document.createElement('canvas');
    canvas.width = targetW;
    canvas.height = targetH;
    const ctx = canvas.getContext('2d');
    if (!ctx) {
      return file;
    }

    ctx.drawImage(decoded.source, 0, 0, targetW, targetH);

    const outputType = 'image/jpeg';
    const blob = await new Promise<Blob | null>(resolve => {
      canvas.toBlob(result => resolve(result), outputType, quality);
    });

    if (!blob) {
      return file;
    }
    if (scale === 1 && blob.size >= file.size) {
      return file;
    }

    const nextName = file.name.replace(/\.[^.]+$/, '') + '.jpg';
    return new File([blob], nextName, {
      type: outputType,
      lastModified: Date.now(),
    });
  } finally {
    decoded.cleanup();
  }
}
