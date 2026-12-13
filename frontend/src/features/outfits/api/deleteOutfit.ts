import { z } from 'zod';
import { apiRequest } from '@/lib/api/client';

const DeleteOutfitResponseSchema = z.object({
  deleted: z.boolean(),
  id: z.string(),
});

export type DeleteOutfitResponse = z.infer<typeof DeleteOutfitResponseSchema>;

export function deleteOutfit(outfitId: string): Promise<DeleteOutfitResponse> {
  return apiRequest(
    {
      path: `/api/v1/outfits/${encodeURIComponent(outfitId)}`,
      method: 'DELETE',
      timeoutMs: 10_000,
    },
    DeleteOutfitResponseSchema
  );
}
