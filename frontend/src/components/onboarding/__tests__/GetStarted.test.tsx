import { beforeEach, describe, expect, it } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { GetStarted, buildSteps } from '../GetStarted';
import { DashboardOverviewResponse } from '../../../types';

const health = (provider: string, over: Record<string, unknown> = {}) => ({
  provider,
  display_name: provider,
  role: 'analytics',
  is_connected: false,
  status: 'disconnected',
  data_available: false,
  ...over,
});

function dashboard(over: Partial<DashboardOverviewResponse> = {}): DashboardOverviewResponse {
  return {
    is_demo: false,
    integrations: [health('shopify', { role: 'commerce' }), health('ga4'), health('mixpanel')],
    data_coverage: { available_sources: [] },
    top_recommendations: [],
    ...over,
  } as unknown as DashboardOverviewResponse;
}

const renderGuide = (data: DashboardOverviewResponse) =>
  render(
    <MemoryRouter>
      <GetStarted data={data} />
    </MemoryRouter>,
  );

describe('GetStarted', () => {
  beforeEach(() => localStorage.clear());

  it('points a brand-new merchant at connecting Shopify first', () => {
    renderGuide(dashboard());
    expect(screen.getByText(/0 of 4 done/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Connect Shopify/ })).toHaveAttribute('href', '/integrations');
  });

  it('marks steps done from real state and moves to the next one', () => {
    const data = dashboard({
      integrations: [
        health('shopify', { is_connected: true, data_available: true }),
        health('mixpanel', { is_connected: true }),
      ] as never,
    });
    expect(buildSteps(data).map((step) => step.done)).toEqual([true, true, true, false]);
    renderGuide(data);
    expect(screen.getByText(/3 of 4 done/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /See what we found/ })).toHaveAttribute('href', '/leaks');
  });

  it('counts the storefront pixel as visitor data', () => {
    const data = dashboard({ data_coverage: { available_sources: ['pixel'] } as never });
    expect(buildSteps(data)[2]?.done).toBe(true);
  });

  it('counts an analytics source that already has data, even if its connection status is not "connected"', () => {
    const data = dashboard({ data_coverage: { available_sources: ['shopify', 'posthog'] } as never });
    expect(buildSteps(data)[2]?.done).toBe(true);
  });

  it('is hidden for the demo, once finished, and after being dismissed', () => {
    const { unmount } = renderGuide(dashboard({ is_demo: true }));
    expect(screen.queryByRole('region', { name: 'Getting started' })).toBeNull();
    unmount();

    const done = dashboard({
      integrations: [health('shopify', { is_connected: true, data_available: true }), health('ga4', { is_connected: true })] as never,
      top_recommendations: [{ id: '1' }] as never,
    });
    const second = renderGuide(done);
    expect(screen.queryByRole('region', { name: 'Getting started' })).toBeNull();
    second.unmount();

    renderGuide(dashboard());
    fireEvent.click(screen.getByRole('button', { name: 'Hide getting started' }));
    expect(screen.queryByRole('region', { name: 'Getting started' })).toBeNull();
    expect(localStorage.getItem('funnelleak_getting_started_dismissed')).toBe('1');
  });
});
