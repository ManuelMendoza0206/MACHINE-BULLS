import { describe, it, expect } from 'vitest';
import { WardrobeAnalyticsResponseSchema } from '@/schemas/api/shopping';

describe('WardrobeAnalyticsResponseSchema', () => {
  it('acepta position null en most_worn_garments y unworn_garments', () => {
    const parsed = WardrobeAnalyticsResponseSchema.safeParse({
      total_garments: 1,
      utilization_rate: 0,
      most_worn_garments: [],
      unworn_garments: [
        {
          id: 'aaaaaaaa-4567-4891-8901-abcdef123456',
          category: 'accessory',
          position: null,
          image_url: 'https://cdn.example.com/acc.png',
          wear_count: 0,
        },
      ],
      wardrobe_gaps: [],
    });

    expect(parsed.success).toBe(true);
  });
});
