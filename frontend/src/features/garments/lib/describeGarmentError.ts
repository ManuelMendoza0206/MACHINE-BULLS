import { ApiError, NetworkError, ValidationError } from '@/lib/errors';
import { mapStatusToUserMessage } from '@/lib/api/mapStatusToUserMessage';

/** Turns any `StyleMeError` (or unknown) into a short, user-facing message. */
export function describeGarmentError(error: unknown): string {
  if (error instanceof ApiError) {
    return mapStatusToUserMessage(error.status, error.responseBody);
  }
  if (error instanceof NetworkError) {
    return error.message.toLowerCase().includes('timeout')
      ? 'La foto tardó demasiado en procesarse. Intenta de nuevo.'
      : 'No pudimos conectar con el servidor. Revisa tu conexión.';
  }
  if (error instanceof ValidationError) {
    return 'La respuesta del servidor no tuvo el formato esperado.';
  }
  if (error instanceof Error) {
    return error.name === 'NetworkError'
      ? 'No pudimos conectar con el servidor. Revisa tu conexión.'
      : 'Ocurrió un error inesperado al procesar la prenda.';
  }
  return 'Ocurrió un error inesperado.';
}
