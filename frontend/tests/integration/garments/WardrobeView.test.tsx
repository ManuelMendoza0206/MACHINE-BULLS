import { describe, it, expect, beforeEach, afterEach } from 'vitest';
import { http, HttpResponse } from 'msw';
import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { server } from '../../fixtures/msw/server';
import { renderWithProviders } from '../../utils/renderWithProviders';
import { WardrobeView } from '@/features/garments/components/WardrobeView';
import { usePhotoConsentStore } from '@/stores/photoConsentStore';

const originalEnv = process.env['NEXT_PUBLIC_API_BASE_URL'];

beforeEach(() => {
  process.env['NEXT_PUBLIC_API_BASE_URL'] = 'https://api.example.com';
  usePhotoConsentStore.setState({ consentGiven: false });
});

afterEach(() => {
  if (originalEnv === undefined) {
    delete process.env['NEXT_PUBLIC_API_BASE_URL'];
  } else {
    process.env['NEXT_PUBLIC_API_BASE_URL'] = originalEnv;
  }
});

describe('WardrobeView', () => {
  it('starts on the upload section, gated by photo consent', () => {
    renderWithProviders(<WardrobeView />);
    expect(screen.getByRole('button', { name: /acepto/i })).toBeInTheDocument();
    expect(screen.queryByText(/arrastr[aá] tus prendas/i)).not.toBeInTheDocument();
  });

  it('switching to the capsule catalog bypasses the photo consent gate', async () => {
    renderWithProviders(<WardrobeView />);
    await userEvent.click(screen.getByRole('button', { name: /catálogo cápsula/i }));

    expect(await screen.findByText('shirt')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /acepto/i })).not.toBeInTheDocument();
  });

  it('the dropzone appears once consent is granted', async () => {
    renderWithProviders(<WardrobeView />);
    await userEvent.click(screen.getByRole('button', { name: /acepto/i }));
    expect(screen.getByText(/arrastr[aá] tus prendas/i)).toBeInTheDocument();
  });

  it('switching to Mi armario shows owned garments and supports deleting one', async () => {
    renderWithProviders(<WardrobeView />);
    await userEvent.click(screen.getByRole('button', { name: /mi armario/i }));

    expect(await screen.findByText('shirt')).toBeInTheDocument();
    expect(screen.getByText('pants')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /eliminar shirt/i }));
    expect(await screen.findByText(/quitar prenda del armario/i)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /^quitar$/i }));
  });

  it('hides status toggle for adopted capsule items (is_editable=false) while keeping delete', async () => {
    server.use(
      http.get('*/api/v1/garments', () =>
        HttpResponse.json({
          garments: [
            {
              id: 'd1a1a1a1-1111-4111-8111-111111111111',
              processed_image_url: 'https://cdn.example.com/capsule.png',
              category: 'jacket',
              dominant_aesthetic: 'minimalist',
              position: 'outerwear',
              status: 'AVAILABLE',
              is_editable: false,
            },
          ],
        })
      )
    );

    renderWithProviders(<WardrobeView />);
    await userEvent.click(screen.getByRole('button', { name: /mi armario/i }));

    expect(await screen.findByText('jacket')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /lavar|limpia/i })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /eliminar jacket/i })).toBeInTheDocument();
  });
});
