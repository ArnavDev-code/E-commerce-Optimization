import { render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { PixelTrackingCard } from '../PixelTrackingCard';
import { StoreAppsCard } from '../StoreAppsCard';

afterEach(() => vi.unstubAllGlobals());

// Goes through the real API client, so a doubled "/api" prefix fails here.
describe('store card request paths', () => {
  it('requests each endpoint under a single /api prefix', async () => {
    const fetchMock = vi.fn(async (url: string) => ({
      ok: true,
      status: 200,
      json: async () =>
        url.endsWith('/integrations/apps')
          ? { apps: [] }
          : { shop_domain: 's.myshopify.com', publicly_reachable: true, events_last_24h: 0, snippet: 'x' },
    }));
    vi.stubGlobal('fetch', fetchMock);

    render(
      <>
        <PixelTrackingCard />
        <StoreAppsCard />
      </>
    );
    await screen.findByText(/0 events received/);

    expect(fetchMock.mock.calls.map((call) => call[0]).sort()).toEqual(['/api/integrations/apps', '/api/pixel/config']);
  });
});
