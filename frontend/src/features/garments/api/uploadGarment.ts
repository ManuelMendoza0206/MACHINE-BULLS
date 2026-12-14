import { apiRequest } from '@/lib/api/client';
import { VISION_CONFIG } from '@/config/vision';
import { optimizeImageForUpload } from '@/lib/vision/transformImage';
import { GarmentUploadResponseSchema, type GarmentUploadResponse } from '@/schemas/api/garments';

export async function uploadGarment(
  file: File,
  signal?: AbortSignal
): Promise<GarmentUploadResponse> {
  const optimized = await optimizeImageForUpload(
    file,
    VISION_CONFIG.maxUploadDimension,
    VISION_CONFIG.uploadJpegQuality
  );
  const formData = new FormData();
  formData.append('file', optimized);
  return apiRequest(
    {
      path: '/api/v1/garments/upload',
      method: 'POST',
      body: formData,
      timeoutMs: 90_000,
      signal,
    },
    GarmentUploadResponseSchema
  );
}
