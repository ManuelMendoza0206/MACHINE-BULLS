/**
 * Client-side vision / upload tuning for the wardrobe flow.
 *
 * Source of truth for the values referenced by `openspec/specs/frontend/wardrobe-flow/spec.md`
 * §1 (SLA) and §2.3.1 (upload concurrency). Nothing here talks to the network — these are the
 * knobs for the in-browser blur heuristic and the client-side upload queue.
 */
export const VISION_CONFIG = {
  /**
   * Maximum garment uploads processed at once. Serialized to 1 so rembg + FashionCLIP
   * never pile up concurrently on the CPU-bound backend container.
   */
  maxConcurrentUploads: 1,

  /**
   * Maximum pixel dimension (width or height) for client-side pre-upload resizing.
   */
  maxUploadDimension: 1280,

  /**
   * JPEG compression quality applied when downscaling oversized uploads.
   */
  uploadJpegQuality: 0.85,

  /**
   * Laplacian-variance threshold below which an image is flagged blurry. Tunable — this is an
   * informational gate shown to the user, it never blocks the upload (spec §2.2, §3.1). The
   * initial value is a starting point for tuning against real photos in Sprint 3.
   */
  blurThreshold: 120,

  /**
   * Largest image the blur check will attempt to decode, in bytes (spec §1: "hasta 8MB").
   * Larger files skip the check rather than risk a long main-thread stall.
   */
  maxImageSizeBytes: 8 * 1024 * 1024,
} as const;

export type VisionConfig = typeof VISION_CONFIG;
