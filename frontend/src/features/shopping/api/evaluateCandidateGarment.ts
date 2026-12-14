import { apiRequest } from '@/lib/api/client';
import { VISION_CONFIG } from '@/config/vision';
import { optimizeImageForUpload } from '@/lib/vision/transformImage';
import {
  SmartShoppingEvaluateResponseSchema,
  type SmartShoppingEvaluateResponse,
} from '@/schemas/api/shopping';

export async function evaluateCandidateGarment(
  file: File,
  signal?: AbortSignal
): Promise<SmartShoppingEvaluateResponse> {
  const optimized = await optimizeImageForUpload(
    file,
    VISION_CONFIG.maxUploadDimension,
    VISION_CONFIG.uploadJpegQuality
  );
  const formData = new FormData();
  formData.append('file', optimized);
  return apiRequest(
    {
      path: '/api/v1/shopping/evaluate',
      method: 'POST',
      body: formData,
      timeoutMs: 60_000,
      signal,
    },
    SmartShoppingEvaluateResponseSchema
  );
}
