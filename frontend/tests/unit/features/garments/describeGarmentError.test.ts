import { describe, expect, it } from 'vitest';
import { ApiError, NetworkError, ValidationError } from '@/lib/errors';
import { describeGarmentError } from '@/features/garments/lib/describeGarmentError';

describe('describeGarmentError', () => {
  it('distingue NetworkError de timeout incluso con clase minificada', () => {
    const err = new NetworkError('Request timeout after 60000ms');
    expect(err.name).toBe('NetworkError');
    expect(describeGarmentError(err)).toMatch(/tardó demasiado/i);
  });

  it('mapea NetworkError de red sin timeout a error de conexión', () => {
    const err = new NetworkError('Failed to fetch');
    expect(describeGarmentError(err)).toMatch(/revisa tu conexión/i);
  });

  it('mapea ValidationError al mensaje de formato inesperado', () => {
    const err = new ValidationError('Response validation failed', []);
    expect(describeGarmentError(err)).toMatch(/formato esperado/i);
  });

  it('mapea ApiError mediante mapStatusToUserMessage', () => {
    const err = new ApiError('fail', 422, { detail: 'Imagen demasiado grande.' });
    expect(describeGarmentError(err)).toBe('Imagen demasiado grande.');
  });
});
