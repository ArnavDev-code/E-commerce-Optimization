import { fireEvent, render, screen } from '@testing-library/react';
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

describe('one-click tracking', () => {
  it('posts to /api/pixel/install and confirms', async () => {
    const calls: Array<[string, string | undefined]> = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init?: RequestInit) => {
        calls.push([url, init?.method]);
        return {
          ok: true,
          status: 200,
          json: async () =>
            url.endsWith('/pixel/install')
              ? { status: 'installed' }
              : { shop_domain: 's.myshopify.com', publicly_reachable: true, can_install: true,
                  missing_scopes: [], events_last_24h: 0, snippet: 'x' },
        };
      })
    );
    render(<PixelTrackingCard />);
    await screen.findByText(/0 events received/);
    fireEvent.click(screen.getByRole('button', { name: 'Turn on tracking' }));
    await screen.findByText(/Tracking is on/);
    expect(calls).toContainEqual(['/api/pixel/install', 'POST']);
  });

  it('disables the button and explains when permissions are missing', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => ({
        ok: true,
        status: 200,
        json: async () => ({ shop_domain: 's.myshopify.com', publicly_reachable: true, can_install: false,
          missing_scopes: ['write_pixels'], events_last_24h: 0, snippet: 'x' }),
      }))
    );
    render(<PixelTrackingCard />);
    await screen.findByText(/extra Shopify permissions/);
    expect((screen.getByRole('button', { name: 'Turn on tracking' }) as HTMLButtonElement).disabled).toBe(true);
  });
});
